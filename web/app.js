(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const TOKEN_SERIES = [
    { key: "input_tokens", label: "输入", css: "--series-1" },
    { key: "output_tokens", label: "输出", css: "--series-2" },
    { key: "cache_read_tokens", label: "缓存读取", css: "--series-3" },
    { key: "cache_write_tokens", label: "缓存写入", css: "--series-4" },
  ];

  const state = {
    meta: null,
    dashboard: null,
    sessionsPage: null,
    prices: null,
    token: "",
    range: "week",
    customFrom: "",
    customTo: "",
    source: "",
    model: "",
    project: "",
    granularity: "",
    sort: "end",
    page: 1,
    pageSize: 20,
    chart: null,
    trendBuckets: [],
    heatmap: null,
    heatmapHoverDate: null,
    heatmapRendered: false,
    sheenRaf: null,
    rangeResizeTimer: null,
    indexRunning: false,
    pollTimer: null,
    pollCount: 0,
    pollSilent: false,
    toastTimer: null,
    priceSaving: false,
  };

  function num(value) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }

  function compact(value) {
    const number = num(value);
    const absolute = Math.abs(number);
    if (absolute >= 1e9) return trimUnit(number / 1e9) + "B";
    if (absolute >= 1e6) return trimUnit(number / 1e6) + "M";
    if (absolute >= 1e3) return trimUnit(number / 1e3) + "K";
    return String(Math.round(number));
  }

  function trimUnit(value) {
    const absolute = Math.abs(value);
    const digits = absolute >= 100 ? 0 : absolute >= 10 ? 1 : 2;
    return value.toFixed(digits).replace(/\.0+$/, "").replace(/(\.\d)0$/, "$1");
  }

  function exact(value) {
    return new Intl.NumberFormat("en-US").format(Math.round(num(value)));
  }

  function pct(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    if (number > 0 && number < 0.001) return "<0.1%";
    return (number * 100).toFixed(1) + "%";
  }

  function moneySymbol() {
    return (state.meta && state.meta.prices && state.meta.prices.symbol) || "$";
  }

  function usd(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    const number = Number(value);
    const symbol = moneySymbol();
    if (number === 0) return symbol + "0";
    if (Math.abs(number) < 0.01) return symbol + number.toFixed(4);
    if (Math.abs(number) < 1) return symbol + number.toFixed(3);
    return (
      symbol +
      number.toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    );
  }

  function costDisplay(cost, coverage, totalTokens) {
    const cover = coverage === undefined || coverage === null ? 1 : Number(coverage);
    if (num(totalTokens) > 0 && cover <= 0.000001) return "—";
    return (cover < 0.999 ? "≈" : "") + usd(cost);
  }

  function cssVar(name, fallback = "") {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  }

  function sourceSwatchStyle(element, slot) {
    element.style.setProperty("--swatch", "var(--" + (slot || "series-1") + ")");
  }

  function formatDateTime(ts, withYear = false) {
    if (ts === null || ts === undefined) return "—";
    const date = new Date(Number(ts) * 1000);
    if (Number.isNaN(date.getTime())) return "—";
    const now = new Date();
    const options = {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    };
    if (withYear || date.getFullYear() !== now.getFullYear()) options.year = "numeric";
    return new Intl.DateTimeFormat("zh-CN", options).format(date);
  }

  function formatDuration(seconds) {
    const value = num(seconds);
    if (value < 60) return Math.round(value) + " 秒";
    const minutes = Math.round(value / 60);
    if (minutes < 60) return minutes + " 分钟";
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    if (hours < 24) return hours + " 小时" + (rest ? " " + rest + " 分" : "");
    const days = Math.floor(hours / 24);
    return days + " 天" + (hours % 24 ? " " + (hours % 24) + " 小时" : "");
  }

  function granularityLabel(granularity) {
    return { hour: "小时", day: "天", week: "周", month: "月" }[granularity] || granularity;
  }

  function sortLabel(sort) {
    return {
      end: "最近活动",
      tokens: "Token 用量",
      cost: "估算费用",
      start: "开始时间",
    }[sort] || sort;
  }

  const MOTION_KEY = "tokcat-motion";
  const TRANSPARENCY_KEY = "tokcat-transparency";

  function motionEnabled() {
    return document.documentElement.dataset.motion !== "off";
  }

  function syncVisualToggles() {
    const motionToggle = $("#toggle-motion");
    const transparencyToggle = $("#toggle-transparency");
    if (motionToggle) {
      motionToggle.checked = document.documentElement.dataset.motion === "off";
    }
    if (transparencyToggle) {
      transparencyToggle.checked = document.documentElement.dataset.transparency === "low";
    }
  }

  function initVisualPrefs() {
    const storedMotion = localStorage.getItem(MOTION_KEY);
    const systemMotion = window.matchMedia
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false;
    const motionOff = storedMotion === "off" || (storedMotion === null && systemMotion);
    document.documentElement.dataset.motion = motionOff ? "off" : "on";

    const storedTransparency = localStorage.getItem(TRANSPARENCY_KEY);
    const systemTransparency = window.matchMedia
      ? window.matchMedia("(prefers-reduced-transparency: reduce)").matches
      : false;
    const lowTransparency =
      storedTransparency === "low" || (storedTransparency === null && systemTransparency);
    document.documentElement.dataset.transparency = lowTransparency ? "low" : "normal";
    syncVisualToggles();

    if (window.matchMedia) {
      const motionMedia = window.matchMedia("(prefers-reduced-motion: reduce)");
      if (motionMedia.addEventListener) {
        motionMedia.addEventListener("change", (event) => {
          if (localStorage.getItem(MOTION_KEY) === null) {
            document.documentElement.dataset.motion = event.matches ? "off" : "on";
            syncVisualToggles();
            if (state.dashboard && typeof window.Chart !== "undefined") {
              renderTrend(state.dashboard, true);
            }
          }
        });
      }
      const transparencyMedia = window.matchMedia("(prefers-reduced-transparency: reduce)");
      if (transparencyMedia.addEventListener) {
        transparencyMedia.addEventListener("change", (event) => {
          if (localStorage.getItem(TRANSPARENCY_KEY) === null) {
            document.documentElement.dataset.transparency = event.matches ? "low" : "normal";
            syncVisualToggles();
          }
        });
      }
    }
  }

  function setMotionReduced(reduced) {
    document.documentElement.dataset.motion = reduced ? "off" : "on";
    localStorage.setItem(MOTION_KEY, reduced ? "off" : "on");
    syncVisualToggles();
    if (state.dashboard && typeof window.Chart !== "undefined") {
      renderTrend(state.dashboard, true);
    }
  }

  function setLowTransparency(low) {
    document.documentElement.dataset.transparency = low ? "low" : "normal";
    localStorage.setItem(TRANSPARENCY_KEY, low ? "low" : "normal");
    syncVisualToggles();
  }

  function setAnimatedNumber(element, value, formatter, duration = 650) {
    const target = Number(value);
    const safeTarget = Number.isFinite(target) ? target : 0;
    const from = Number(element.dataset.numberValue || 0);
    element.dataset.numberValue = String(safeTarget);
    if (!motionEnabled() || from === safeTarget) {
      element.textContent = formatter(safeTarget);
      return;
    }
    if (element._numberFrame) cancelAnimationFrame(element._numberFrame);
    const start = performance.now();
    const easeOut = (progress) => 1 - Math.pow(1 - progress, 3);
    const step = (now) => {
      const progress = Math.min(1, (now - start) / duration);
      const current = from + (safeTarget - from) * easeOut(progress);
      element.textContent = formatter(current);
      if (progress < 1) {
        element._numberFrame = requestAnimationFrame(step);
      } else {
        element._numberFrame = null;
      }
    };
    element._numberFrame = requestAnimationFrame(step);
  }

  function updateRangeIndicator() {
    const pills = $("#range-pills");
    if (!pills) return;
    const indicator = pills.querySelector(".range-indicator");
    const active = pills.querySelector("button.active");
    if (!indicator || !active) return;
    indicator.style.width = active.offsetWidth + "px";
    indicator.style.transform = "translateX(" + active.offsetLeft + "px)";
  }

  function handleSheen(event) {
    if (!motionEnabled() || event.pointerType === "touch") return;
    const card = event.target.closest && event.target.closest(".glass-sheen");
    if (!card || state.sheenRaf) return;
    const clientX = event.clientX;
    const clientY = event.clientY;
    state.sheenRaf = requestAnimationFrame(() => {
      state.sheenRaf = null;
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--mx", clientX - rect.left + "px");
      card.style.setProperty("--my", clientY - rect.top + "px");
    });
  }

  function createEl(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function clear(element) {
    while (element.firstChild) element.removeChild(element.firstChild);
  }

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    if (options.method && options.method !== "GET") {
      headers.set("X-TokCat-Token", state.token || "");
    }
    const response = await fetch(path, { ...options, headers });
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      throw new Error((data && data.error) || "请求失败（HTTP " + response.status + "）");
    }
    return data;
  }

  function queryParams(extra = {}) {
    const params = new URLSearchParams();
    params.set("range", state.range);
    if (state.range === "custom") {
      if (state.customFrom) params.set("from", state.customFrom);
      if (state.customTo) params.set("to", state.customTo);
    }
    if (state.source) params.set("source", state.source);
    if (state.model) params.set("model", state.model);
    if (state.project) params.set("project", state.project);
    if (state.granularity) params.set("granularity", state.granularity);
    Object.entries(extra).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") params.set(key, value);
    });
    return params.toString();
  }

  function showToast(message, isError = false) {
    const toast = $("#toast");
    toast.textContent = message;
    toast.classList.toggle("error", Boolean(isError));
    toast.classList.remove("hidden");
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      toast.classList.add("hidden");
    }, isError ? 5200 : 2800);
  }

  function setBusy(busy, message = "") {
    $("#dashboard").classList.toggle("is-loading", Boolean(busy));
    $("#loading-bar").classList.toggle("hidden", !busy);
    const status = $("#status-line");
    if (message) {
      status.textContent = message;
      status.classList.toggle("hidden", !busy);
    } else if (!busy) {
      status.classList.add("hidden");
      status.textContent = "";
    }
  }

  async function loadMeta() {
    const meta = await api("/api/meta");
    state.meta = meta;
    state.token = meta.csrf_token || state.token;
    state.indexRunning = Boolean(meta.index_status && meta.index_status.running);
    renderMeta();
    return meta;
  }

  function renderMeta() {
    if (!state.meta) return;
    const meta = state.meta;
    $("#version-label").textContent = meta.version || "";
    $("#about-version").textContent = meta.version || "";
    $("#db-size").textContent = meta.counts ? "数据库 " + formatBytes(meta.counts.db_size) : "";
    if (meta.timezone) {
      const offset = meta.timezone.offset_minutes;
      const sign = offset >= 0 ? "+" : "-";
      const hours = Math.floor(Math.abs(offset) / 60);
      const minutes = Math.abs(offset) % 60;
      $("#timezone-label").textContent =
        "时区 " + (meta.timezone.name || "") + " UTC" + sign + hours + (minutes ? ":" + String(minutes).padStart(2, "0") : "");
    }
    renderLastIndex();
    populateFilters();
  }

  function formatBytes(bytes) {
    const value = num(bytes);
    if (value >= 1024 * 1024) return (value / (1024 * 1024)).toFixed(1) + " MB";
    if (value >= 1024) return (value / 1024).toFixed(0) + " KB";
    return value + " B";
  }

  function renderLastIndex() {
    if (!state.meta) return;
    const meta = state.meta;
    const element = $("#last-index");
    const status = meta.index_status || {};
    const running = Boolean(status.running || state.indexRunning);
    $("#refresh-btn").classList.toggle("is-spinning", running);
    if (running) {
      element.textContent = "正在扫描更新…";
      element.title = status.message || "";
      return;
    }
    if (meta.last_index) {
      const stats = meta.last_index_stats || {};
      element.textContent = "更新于 " + formatDateTime(meta.last_index);
      element.title = [
        "本次扫描 " + (stats.scanned ?? 0) + " 个文件",
        "跳过 " + (stats.skipped ?? 0) + " 个未变化文件",
        "共 " + exact(meta.counts ? meta.counts.events : 0) + " 条用量记录",
      ].join(" · ");
    } else {
      element.textContent = "尚未建立索引";
      element.title = "";
    }
  }

  function populateFilters() {
    if (!state.meta) return;
    const sourceSelect = $("#source-filter");
    const previousSource = state.source;
    clear(sourceSelect);
    sourceSelect.add(new Option("全部平台", ""));
    (state.meta.sources || []).forEach((source) => {
      if (!source.enabled) return;
      const option = new Option(source.label, source.key);
      option.title = (source.paths || []).join("\n");
      sourceSelect.add(option);
    });
    if (previousSource && !Array.from(sourceSelect.options).some((option) => option.value === previousSource)) {
      state.source = "";
      sourceSelect.value = "";
    } else {
      sourceSelect.value = state.source;
    }

    const modelSelect = $("#model-filter");
    const previousModel = state.model;
    clear(modelSelect);
    modelSelect.add(new Option("全部模型", ""));
    (state.meta.models || []).forEach((row) => {
      const option = new Option(row.model, row.model);
      option.title = exact(row.tokens) + " Token · " + exact(row.events) + " 条记录";
      modelSelect.add(option);
    });
    if (previousModel && !Array.from(modelSelect.options).some((option) => option.value === previousModel)) {
      state.model = "";
      modelSelect.value = "";
    } else {
      modelSelect.value = state.model;
    }

    const projectSelect = $("#project-filter");
    const previousProject = state.project;
    const projects = state.meta.projects || [];
    const nameCount = new Map();
    projects.forEach((row) => {
      const name = row.project_name || row.project_path || "未识别项目";
      nameCount.set(name, (nameCount.get(name) || 0) + 1);
    });
    clear(projectSelect);
    projectSelect.add(new Option("全部项目", ""));
    projects.forEach((row) => {
      const name = row.project_name || row.project_path || "未识别项目";
      const label = nameCount.get(name) > 1 && row.project_path ? name + " · " + shortPath(row.project_path) : name;
      const option = new Option(label, row.project_path || name);
      option.title = row.project_path || name;
      projectSelect.add(option);
    });
    if (previousProject && !Array.from(projectSelect.options).some((option) => option.value === previousProject)) {
      state.project = "";
      projectSelect.value = "";
    } else {
      projectSelect.value = state.project;
    }
  }

  function shortPath(path) {
    const parts = String(path || "").split(/[\\/]/).filter(Boolean);
    return parts.slice(-2).join("/");
  }

  async function loadDashboard() {
    if (!state.meta) return;
    setBusy(true, "正在汇总用量…");
    try {
      const data = await api("/api/dashboard?" + queryParams());
      state.dashboard = data;
      renderDashboard(data);
    } catch (error) {
      showToast(error.message, true);
    } finally {
      setBusy(false);
    }
  }

  async function loadSessions() {
    if (!state.meta) return;
    try {
      const data = await api(
        "/api/sessions?" +
          queryParams({
            page: state.page,
            page_size: state.pageSize,
            sort: state.sort,
          })
      );
      state.sessionsPage = data;
      renderSessions(data);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function reloadData() {
    state.page = 1;
    await Promise.all([loadDashboard(), loadSessions()]);
  }

  function renderDashboard(data) {
    const globalEmpty = !state.meta || !state.meta.counts || state.meta.counts.events === 0;
    $("#empty-state").classList.toggle("hidden", !globalEmpty);
    $("#dashboard").classList.toggle("hidden", globalEmpty);
    if (globalEmpty) return;

    renderSummary(data.summary, data.range);
    renderSparkline(data.timeseries.buckets);
    renderTrend(data);
    renderTrendTable(data.timeseries.buckets);
    renderSourceShare(data.breakdown.sources || []);
    renderTokenComposition(data.summary);
    renderRank($("#model-list"), data.breakdown.models || [], "model");
    renderRank($("#project-list"), data.breakdown.projects || [], "project");
    renderOverview(data.summary, data.range);
    renderHeatmap(data.heatmap);
    $("#trend-subtitle").textContent =
      (data.range.label || "") +
      " · 按" +
      granularityLabel(data.timeseries.granularity) +
      " · " +
      (data.timeseries.buckets || []).length +
      " 个时间点 · 点击图例切换";
    $("#trend-empty").classList.toggle(
      "hidden",
      (data.timeseries.buckets || []).some((bucket) => num(bucket.total_tokens) > 0)
    );
  }

  function renderSummary(summary, range) {
    const total = summary.total_tokens || 0;
    setAnimatedNumber($("#kpi-total"), total, compact);
    $("#kpi-total").title = exact(total) + " Token";
    $("#kpi-total-delta").replaceChildren();
    const delta = buildDelta(summary.previous, total, range);
    $("#kpi-total-delta").append(...delta.nodes);
    $("#kpi-total-delta").className = "kpi-delta " + delta.direction;
    $("#kpi-total-delta").title = delta.title;

    setAnimatedNumber($("#kpi-input"), summary.input_tokens, compact);
    $("#kpi-input").title = exact(summary.input_tokens) + " Token";
    $("#kpi-input-sub").textContent = total ? "占总用量 " + pct(summary.input_tokens / total) : "未缓存输入";

    setAnimatedNumber($("#kpi-output"), summary.output_tokens, compact);
    $("#kpi-output").title = exact(summary.output_tokens) + " Token";
    $("#kpi-output-sub").textContent = total ? "占总用量 " + pct(summary.output_tokens / total) : "含推理输出";

    setAnimatedNumber($("#kpi-cache-read"), summary.cache_read_tokens, compact);
    $("#kpi-cache-read").title = exact(summary.cache_read_tokens) + " Token";
    $("#kpi-cache-read-sub").textContent = "缓存命中率 " + pct(summary.cache_hit_rate);

    const coverage = summary.cost_coverage === undefined ? 1 : summary.cost_coverage;
    if (total > 0 && coverage <= 0.000001) {
      $("#kpi-cost").textContent = "—";
      $("#kpi-cost").dataset.numberValue = "0";
    } else {
      setAnimatedNumber($("#kpi-cost"), summary.cost, (value) => costDisplay(value, coverage, total));
    }
    $("#kpi-cost").title =
      "按当前价格表估算" + (coverage < 0.999 ? "，价格覆盖 " + pct(coverage) : "");
    const unknown = summary.unknown_models || [];
    $("#kpi-cost-sub").textContent =
      coverage < 0.999
        ? "价格覆盖 " + pct(coverage) + (unknown.length ? " · " + unknown.length + " 个模型未配价" : "")
        : "按当前价格表估算";
  }

  function buildDelta(previous, current, range) {
    const wrap = (direction, text, title) => ({
      direction,
      title,
      nodes: [createEl("span", "delta-arrow", direction === "up" ? "↑" : direction === "down" ? "↓" : "·"), document.createTextNode(" " + text)],
    });
    if (!previous) {
      return wrap("flat", "—", "全部时间范围没有可比的上一周期");
    }
    const before = num(previous.total_tokens);
    const now = num(current);
    if (before === 0 && now === 0) return wrap("flat", "与上一周期持平", "上一周期同样没有用量");
    if (before === 0) return wrap("up", "本周期新增用量", "上一周期没有用量");
    const ratio = (now - before) / before;
    const direction = ratio > 0 ? "up" : ratio < 0 ? "down" : "flat";
    const text = Math.abs(ratio) >= 9.995 ? ">999%" : pct(Math.abs(ratio));
    return wrap(
      direction,
      text + " 较上一周期",
      "上一周期 " + exact(before) + " Token；" + (range ? range.label : "")
    );
  }

  function renderSparkline(buckets) {
    const wrap = $("#sparkline");
    clear(wrap);
    const values = buckets.map((bucket) => num(bucket.total_tokens));
    if (!values.length) return;
    const width = 120;
    const height = 36;
    const padding = 2;
    const max = Math.max(...values, 1);
    const usable = width - padding * 2;
    const step = values.length > 1 ? usable / (values.length - 1) : usable;
    const points = values.map((value, index) => {
      const x = padding + index * step;
      const y = height - padding - (value / max) * (height - padding * 2);
      return [x, y];
    });
    const line = points
      .map((point, index) => (index === 0 ? "M" : "L") + point[0].toFixed(2) + " " + point[1].toFixed(2))
      .join(" ");
    const area =
      "M" +
      points[0][0].toFixed(2) +
      " " +
      (height - padding).toFixed(2) +
      " " +
      points.map((point) => "L" + point[0].toFixed(2) + " " + point[1].toFixed(2)).join(" ") +
      " L" +
      points[points.length - 1][0].toFixed(2) +
      " " +
      (height - padding).toFixed(2) +
      " Z";
    const last = points[points.length - 1];
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("aria-hidden", "true");
    const areaPath = document.createElementNS("http://www.w3.org/2000/svg", "path");
    areaPath.setAttribute("d", area);
    areaPath.setAttribute("class", "spark-area");
    const linePath = document.createElementNS("http://www.w3.org/2000/svg", "path");
    linePath.setAttribute("d", line);
    linePath.setAttribute("pathLength", "1");
    linePath.setAttribute("class", "spark-line");
    const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    dot.setAttribute("cx", last[0].toFixed(2));
    dot.setAttribute("cy", last[1].toFixed(2));
    dot.setAttribute("r", "3");
    dot.setAttribute("class", "spark-dot");
    svg.append(areaPath, linePath, dot);
    wrap.appendChild(svg);
  }

  function renderTrend(data, forceRecreate = false) {
    const buckets = data.timeseries.buckets || [];
    state.trendBuckets = buckets;
    if (typeof window.Chart === "undefined") {
      if (state.chart) {
        state.chart.destroy();
        state.chart = null;
      }
      renderTokenLegend();
      $("#trend-empty").textContent = "图表库未加载，请查看下方的数据表";
      $("#trend-empty").classList.remove("hidden");
      return;
    }
    if (!buckets.length) {
      if (state.chart) {
        state.chart.destroy();
        state.chart = null;
      }
      renderTokenLegend();
      return;
    }
    const labels = buckets.map((bucket) => bucket.label);
    const colors = TOKEN_SERIES.map((series) => cssVar(series.css));
    const surface = cssVar("--surface", "#ffffff");
    const ink = cssVar("--ink", "#191919");
    const ink2 = cssVar("--ink-2", "#666666");
    const grid = cssVar("--grid", "#e7e7e7");
    const datasets = TOKEN_SERIES.map((series, index) => ({
      label: series.label,
      data: buckets.map((bucket) => num(bucket[series.key])),
      backgroundColor: colors[index],
      borderColor: surface,
      borderWidth: 1.5,
      borderSkipped: false,
      borderRadius: 3,
      maxBarThickness: 24,
      barPercentage: 0.72,
      categoryPercentage: 0.8,
      stack: "tokens",
    }));
    const canUpdate =
      state.chart &&
      !forceRecreate &&
      state.chart.data.labels.length === labels.length &&
      state.chart.data.labels.every((label, index) => label === labels[index]);
    if (canUpdate) {
      state.chart.data.datasets.forEach((dataset, index) => {
        dataset.data = datasets[index].data;
        dataset.backgroundColor = datasets[index].backgroundColor;
        dataset.borderColor = surface;
      });
      state.chart.options.animation = motionEnabled()
        ? { duration: 550, easing: "easeOutQuart" }
        : false;
      state.chart.update();
      return;
    }
    if (state.chart) {
      state.chart.destroy();
      state.chart = null;
    }
    renderTokenLegend();
    const canvas = $("#trend-chart");
    const ctx = canvas.getContext("2d");
    state.chart = new window.Chart(ctx, {
      type: "bar",
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: motionEnabled() ? { duration: 650, easing: "easeOutQuart" } : false,
        interaction: { mode: "index", intersect: false },
        layout: { padding: { top: 4, right: 2, bottom: 0, left: 0 } },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: surface,
            titleColor: ink,
            bodyColor: ink2,
            borderColor: grid,
            borderWidth: 1,
            padding: 10,
            cornerRadius: 8,
            boxWidth: 10,
            boxHeight: 2,
            boxPadding: 4,
            callbacks: {
              title: (items) => {
                const current = state.trendBuckets;
                const bucket = current[items[0] && items[0].dataIndex];
                return bucket ? bucket.full_label : "";
              },
              label: (item) => compact(item.parsed.y) + "  " + item.dataset.label,
              afterBody: (items) => {
                const current = state.trendBuckets;
                const bucket = current[items[0] && items[0].dataIndex];
                if (!bucket) return "";
                const coverage =
                  num(bucket.cost_coverage) < 0.999 ? "（价格覆盖 " + pct(bucket.cost_coverage) + "）" : "";
                return [
                  "总计 " + compact(bucket.total_tokens) + " Token" + coverage,
                  "估算 " + usd(bucket.cost),
                ];
              },
            },
          },
        },
        scales: {
          x: {
            stacked: true,
            grid: { display: false },
            border: { display: false },
            ticks: {
              color: ink2,
              font: { size: 11 },
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: 10,
            },
          },
          y: {
            stacked: true,
            beginAtZero: true,
            grid: { color: grid, drawTicks: false, lineWidth: 1 },
            border: { display: false },
            ticks: {
              color: ink2,
              font: { size: 11 },
              padding: 6,
              maxTicksLimit: 5,
              callback: (value) => compact(value),
            },
          },
        },
      },
    });
  }

  function renderTokenLegend() {
    const legend = $("#token-legend");
    clear(legend);
    TOKEN_SERIES.forEach((series) => {
      const button = createEl("button", "legend-item");
      button.type = "button";
      button.title = "显示 / 隐藏 " + series.label;
      const swatch = createEl("span", "legend-swatch");
      swatch.style.setProperty("--swatch", "var(" + series.css + ")");
      button.append(swatch, document.createTextNode(series.label));
      button.addEventListener("click", () => {
        if (!state.chart) return;
        const index = TOKEN_SERIES.findIndex((item) => item.label === series.label);
        const visible = state.chart.isDatasetVisible(index);
        state.chart.setDatasetVisibility(index, !visible);
        state.chart.update();
        button.classList.toggle("is-off", visible);
      });
      legend.appendChild(button);
    });
  }

  function renderTrendTable(buckets) {
    const tbody = $("#trend-table tbody");
    clear(tbody);
    if (!buckets.length) {
      const row = createEl("tr");
      const cell = createEl("td", "muted", "暂无数据");
      cell.colSpan = 7;
      row.appendChild(cell);
      tbody.appendChild(row);
      return;
    }
    buckets.forEach((bucket) => {
      const row = createEl("tr");
      const label = createEl("td", "", bucket.full_label);
      row.appendChild(label);
      [
        ["input_tokens", bucket.input_tokens],
        ["cache_read_tokens", bucket.cache_read_tokens],
        ["cache_write_tokens", bucket.cache_write_tokens],
        ["output_tokens", bucket.output_tokens],
      ].forEach(([, value]) => {
        const cell = createEl("td", "num", compact(value));
        cell.title = exact(value);
        row.appendChild(cell);
      });
      const total = createEl("td", "num", compact(bucket.total_tokens));
      total.title = exact(bucket.total_tokens);
      row.appendChild(total);
      const cost = createEl(
        "td",
        "num",
        costDisplay(bucket.cost, bucket.cost_coverage, bucket.total_tokens)
      );
      cost.title = "价格覆盖 " + pct(bucket.cost_coverage);
      row.appendChild(cost);
      tbody.appendChild(row);
    });
  }

  function renderSourceShare(rows) {
    const share = $("#source-share");
    const list = $("#source-list");
    const cacheList = $("#source-cache-list");
    const cacheSection = $(".source-cache");
    const compositionSection = $(".composition");
    clear(share);
    clear(list);
    clear(cacheList);
    const visible = (rows || []).filter((row) => num(row.total_tokens) > 0);
    if (cacheSection) cacheSection.classList.toggle("hidden", !visible.length);
    if (compositionSection) compositionSection.classList.toggle("hidden", !visible.length);
    if (!visible.length) {
      share.appendChild(createEl("div", "rank-empty", "暂无数据"));
      return;
    }
    const bar = createEl("div", "share-bar");
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", "平台用量占比");
    visible.forEach((row) => {
      const segment = createEl("div", "share-segment");
      const slot = row.color || "series-1";
      segment.style.background = "var(--" + slot + ")";
      segment.style.width = Math.max(0, num(row.share) * 100) + "%";
      if (slot === "series-4") segment.classList.add("on-light");
      segment.title =
        row.label + "：" + exact(row.total_tokens) + " Token（" + row.share_label + "）";
      if (num(row.share) >= 0.12) segment.textContent = row.share_label;
      bar.appendChild(segment);
    });
    share.appendChild(bar);

    visible.forEach((row) => {
      const item = createEl("div", "source-row");
      const swatch = createEl("span", "source-swatch");
      sourceSwatchStyle(swatch, row.color);
      const name = createEl("span", "source-name", row.label);
      name.title = row.label;
      const tokens = createEl("span", "source-tokens", compact(row.total_tokens));
      tokens.title = exact(row.total_tokens) + " Token";
      const shareLabel = createEl("span", "source-share", row.share_label);
      item.append(swatch, name, tokens, shareLabel);
      list.appendChild(item);
    });

    visible.forEach((row) => {
      const denominator =
        num(row.input_tokens) + num(row.cache_read_tokens) + num(row.cache_write_tokens);
      const hit = denominator ? num(row.cache_read_tokens) / denominator : 0;
      const item = createEl("div", "cache-row");
      const label = createEl("span", "cache-label", row.label);
      label.title = row.label;
      const value = createEl("span", "cache-value", pct(hit));
      const track = createEl("div", "cache-track");
      const fill = createEl("div", "cache-fill");
      fill.style.width = Math.max(0, Math.min(1, hit)) * 100 + "%";
      track.appendChild(fill);
      item.append(label, value, track);
      cacheList.appendChild(item);
    });
  }

  function renderTokenComposition(summary) {
    const bar = $("#token-composition-bar");
    const list = $("#token-composition-list");
    clear(bar);
    clear(list);
    const items = [
      { key: "input_tokens", label: "输入", slot: "series-1" },
      { key: "output_tokens", label: "输出", slot: "series-2" },
      { key: "cache_read_tokens", label: "缓存读取", slot: "series-3" },
      { key: "cache_write_tokens", label: "缓存写入", slot: "series-4" },
    ];
    const total = items.reduce((sum, item) => sum + num(summary[item.key]), 0);
    $("#composition-caption").textContent = total ? compact(total) + " Token" : "无数据";
    items.forEach((item) => {
      const value = num(summary[item.key]);
      const ratio = total ? value / total : 0;
      if (value > 0) {
        const segment = createEl("div", "thin-segment");
        segment.style.background = "var(--" + item.slot + ")";
        segment.style.width = Math.max(0, ratio * 100) + "%";
        segment.title = item.label + "：" + exact(value) + " Token（" + pct(ratio) + "）";
        bar.appendChild(segment);
      }
      const row = createEl("div", "composition-row");
      const swatch = createEl("span", "source-swatch");
      swatch.style.setProperty("--swatch", "var(--" + item.slot + ")");
      const name = createEl("span", "comp-name", item.label);
      const amount = createEl("span", "comp-value", compact(value) + " · " + pct(ratio));
      row.append(swatch, name, amount);
      list.appendChild(row);
    });
  }

  function parseLocalDate(key) {
    const parts = String(key || "").split("-").map(Number);
    if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) return null;
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  function localDateKey(value) {
    const date = value instanceof Date ? value : new Date(value);
    if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
    return (
      date.getFullYear() +
      "-" +
      String(date.getMonth() + 1).padStart(2, "0") +
      "-" +
      String(date.getDate()).padStart(2, "0")
    );
  }

  function addDays(value, days) {
    return new Date(value.getFullYear(), value.getMonth(), value.getDate() + days);
  }

  function formatHeatmapDate(key) {
    const date = parseLocalDate(key);
    if (!date) return String(key || "");
    const weekdays = "日一二三四五六";
    return (
      date.getFullYear() +
      "年" +
      (date.getMonth() + 1) +
      "月" +
      date.getDate() +
      "日 周" +
      weekdays[date.getDay()]
    );
  }

  function shortHeatmapDate(key) {
    const date = parseLocalDate(key);
    if (!date) return "";
    return date.getMonth() + 1 + "/" + date.getDate();
  }

  function buildHeatLevel(values) {
    const sorted = values.filter((value) => value > 0).sort((a, b) => a - b);
    if (!sorted.length) return () => 0;
    if (sorted[0] === sorted[sorted.length - 1]) {
      return (value) => (value > 0 ? 3 : 0);
    }
    const thresholds = [0.2, 0.4, 0.6, 0.8].map(
      (q) => sorted[Math.min(sorted.length - 1, Math.floor(q * (sorted.length - 1)))]
    );
    return (value) => {
      if (!(value > 0)) return 0;
      let level = 1;
      thresholds.forEach((threshold) => {
        if (value > threshold) level += 1;
      });
      return Math.min(5, level);
    };
  }

  function renderHeatmap(data) {
    hideHeatmapTooltip();
    state.heatmap = data || null;
    const cells = $("#heatmap-cells");
    const months = $("#heatmap-months");
    const weekdays = $("#heatmap-weekdays");
    const stats = $("#heatmap-stats");
    const legend = $("#heatmap-legend");
    clear(cells);
    clear(months);
    clear(weekdays);
    clear(stats);
    clear(legend);
    if (!data || !data.grid_start || !data.grid_end) {
      $("#heatmap-subtitle").textContent = "最近 52 周 · 按日总 Token";
      $("#heatmap-note").textContent = "暂无数据。";
      clear($("#heatmap-table-body"));
      return;
    }
    const gridStart = parseLocalDate(data.grid_start);
    const gridEnd = parseLocalDate(data.grid_end);
    const todayKey = data.today || localDateKey(new Date());
    const weeks = Number(data.weeks) || 52;
    const days = data.days || {};
    const levelFor = buildHeatLevel(
      Object.values(days).map((day) => num(day.total_tokens))
    );
    const scroll = $(".heatmap-scroll");
    const previousScroll = scroll ? scroll.scrollLeft : 0;

    months.style.gridTemplateColumns = "repeat(" + weeks + ", var(--heatmap-cell))";
    let lastMonth = -1;
    for (let week = 0; week < weeks; week += 1) {
      const monday = addDays(gridStart, week * 7);
      const month = monday.getMonth();
      if (month !== lastMonth) {
        const label = createEl("div", "heatmap-month", month + 1 + "月");
        label.style.gridColumnStart = String(week + 1);
        months.appendChild(label);
        lastMonth = month;
      }
    }

    ["一", "", "三", "", "五", "", "日"].forEach((text) => {
      weekdays.appendChild(createEl("div", "heatmap-weekday", text));
    });

    const totalDays = Math.round((gridEnd - gridStart) / 86400000) + 1;
    for (let index = 0; index < totalDays; index += 1) {
      const date = addDays(gridStart, index);
      const key = localDateKey(date);
      const info = days[key];
      const total = info ? num(info.total_tokens) : 0;
      const cell = createEl("div", "heatmap-cell level-" + levelFor(total));
      if (key > todayKey) {
        cell.classList.add("is-future");
        cell.title = "未来日期";
      } else {
        if (key === todayKey) cell.classList.add("is-today");
        cell.title =
          formatHeatmapDate(key) +
          (total ? " · " + compact(total) + " Token" : " · 无用量");
      }
      cell.dataset.date = key;
      cells.appendChild(cell);
    }

    renderHeatmapStats(data);
    $("#heatmap-subtitle").textContent =
      "最近 " + weeks + " 周 · 按日总 Token · 固定窗口";
    $("#heatmap-note").textContent =
      "固定窗口，不受时间范围影响；数据表仅列出有用量的日期。";
    renderHeatmapLegend();
    renderHeatmapTable(data);

    requestAnimationFrame(() => {
      if (!scroll) return;
      if (!state.heatmapRendered) {
        if (scroll.scrollWidth > 0) {
          scroll.scrollLeft = scroll.scrollWidth;
          state.heatmapRendered = true;
        }
      } else {
        scroll.scrollLeft = Math.min(previousScroll, scroll.scrollWidth);
      }
    });
  }

  function renderHeatmapStats(data) {
    const container = $("#heatmap-stats");
    clear(container);
    const weeks = Number(data.weeks) || 52;
    const maxDay = data.max_day;
    const tiles = [
      {
        label: "总 Token",
        value: compact(data.total_tokens),
        sub: "活跃日均 " + compact(data.average_active),
        title: exact(data.total_tokens) + " Token",
      },
      {
        label: "活跃天数",
        value: exact(data.active_days) + " 天",
        sub: "最近 " + weeks + " 周",
        title: exact(data.active_days) + " 个有用量的日期",
      },
      {
        label: "单日最高",
        value: maxDay ? compact(maxDay.tokens) : "—",
        sub: maxDay ? shortHeatmapDate(maxDay.date) : "暂无",
        title: maxDay ? formatHeatmapDate(maxDay.date) + " · " + exact(maxDay.tokens) + " Token" : "暂无数据",
      },
      {
        label: "最长连续",
        value: (data.longest_streak || 0) + " 天",
        sub: "连续活跃",
        title: "最长连续活跃 " + (data.longest_streak || 0) + " 天",
      },
    ];
    tiles.forEach((tile) => {
      const item = createEl("div", "heatmap-stat");
      item.title = tile.title;
      item.appendChild(createEl("div", "heatmap-stat-label", tile.label));
      item.appendChild(createEl("div", "heatmap-stat-value", tile.value));
      item.appendChild(createEl("div", "heatmap-stat-sub", tile.sub));
      container.appendChild(item);
    });
  }

  function renderHeatmapLegend() {
    const legend = $("#heatmap-legend");
    clear(legend);
    legend.title = "颜色越深表示当天总 Token 越多";
    const emptySwatch = createEl("span", "heatmap-swatch level-0");
    emptySwatch.title = "无用量";
    legend.append(emptySwatch, createEl("span", "heatmap-legend-label", "无"));
    legend.appendChild(createEl("span", "heatmap-legend-label", "少"));
    for (let level = 1; level <= 5; level += 1) {
      const swatch = createEl("span", "heatmap-swatch level-" + level);
      swatch.title = "用量强度 " + level + " / 5";
      legend.appendChild(swatch);
    }
    legend.appendChild(createEl("span", "heatmap-legend-label", "多"));
  }

  function renderHeatmapTable(data) {
    const tbody = $("#heatmap-table-body");
    clear(tbody);
    const keys = Object.keys(data.days || {}).sort().reverse();
    if (!keys.length) {
      const row = createEl("tr");
      const cell = createEl("td", "muted", "最近 52 周暂无用量");
      cell.colSpan = 8;
      row.appendChild(cell);
      tbody.appendChild(row);
      return;
    }
    keys.forEach((key) => {
      const day = data.days[key];
      const row = createEl("tr");
      row.appendChild(createEl("td", "", formatHeatmapDate(key)));
      [
        day.total_tokens,
        day.input_tokens,
        day.output_tokens,
        day.cache_read_tokens,
        day.cache_write_tokens,
      ].forEach((value) => {
        const cell = createEl("td", "num", compact(value));
        cell.title = exact(value);
        row.appendChild(cell);
      });
      row.appendChild(createEl("td", "num", exact(day.sessions)));
      const cost = createEl(
        "td",
        "num",
        costDisplay(day.cost, day.cost_coverage, day.total_tokens)
      );
      cost.title = "价格覆盖 " + pct(day.cost_coverage);
      row.appendChild(cost);
      tbody.appendChild(row);
    });
  }

  function hideHeatmapTooltip() {
    const tooltip = $("#heatmap-tooltip");
    if (tooltip) tooltip.classList.add("hidden");
    state.heatmapHoverDate = null;
  }

  function positionHeatmapTooltip(clientX, clientY) {
    const tooltip = $("#heatmap-tooltip");
    const rect = tooltip.getBoundingClientRect();
    let left = clientX + 14;
    let top = clientY + 14;
    if (left + rect.width > window.innerWidth - 12) {
      left = clientX - rect.width - 14;
    }
    if (top + rect.height > window.innerHeight - 12) {
      top = clientY - rect.height - 14;
    }
    tooltip.style.left = Math.max(12, left) + "px";
    tooltip.style.top = Math.max(12, top) + "px";
  }

  function showHeatmapTooltip(cell, clientX, clientY) {
    if (!state.heatmap || cell.classList.contains("is-future")) return;
    const key = cell.dataset.date;
    if (!key) return;
    const tooltip = $("#heatmap-tooltip");
    if (state.heatmapHoverDate !== key || tooltip.classList.contains("hidden")) {
      const info = (state.heatmap.days || {})[key];
      const total = info ? num(info.total_tokens) : 0;
      clear(tooltip);
      tooltip.appendChild(createEl("div", "heatmap-tooltip-title", formatHeatmapDate(key)));
      tooltip.appendChild(createEl("div", "heatmap-tooltip-total", compact(total) + " Token"));
      tooltip.appendChild(
        createEl(
          "div",
          "heatmap-tooltip-sub",
          info
            ? exact(total) + " Token · " + exact(info.sessions) + " 个会话"
            : "无用量"
        )
      );
      tooltip.appendChild(createEl("div", "heatmap-tooltip-divider"));
      [
        ["输入", "series-1", info ? info.input_tokens : 0],
        ["输出", "series-2", info ? info.output_tokens : 0],
        ["缓存读取", "series-3", info ? info.cache_read_tokens : 0],
        ["缓存写入", "series-4", info ? info.cache_write_tokens : 0],
      ].forEach(([label, slot, value]) => {
        const row = createEl("div", "heatmap-tooltip-row");
        const left = createEl("span");
        const keyDot = createEl("span", "heatmap-tooltip-key");
        keyDot.style.background = "var(--" + slot + ")";
        left.append(keyDot, document.createTextNode(label));
        const strong = createEl("strong", "", compact(value));
        strong.title = exact(value);
        row.append(left, strong);
        tooltip.appendChild(row);
      });
      const meta = createEl(
        "div",
        "heatmap-tooltip-meta",
        info
          ? "请求 " +
              exact(info.events) +
              " · 估算 " +
              costDisplay(info.cost, info.cost_coverage, info.total_tokens)
          : "当天没有用量"
      );
      tooltip.appendChild(meta);
      state.heatmapHoverDate = key;
    }
    tooltip.classList.remove("hidden");
    positionHeatmapTooltip(clientX, clientY);
  }

  function renderRank(container, rows, kind) {
    clear(container);
    const visible = (rows || []).filter((row) => num(row.total_tokens) > 0);
    if (!visible.length) {
      container.appendChild(createEl("div", "rank-empty", "暂无数据"));
      return;
    }
    const max = Math.max(...visible.map((row) => num(row.total_tokens)), 1);
    visible.forEach((row) => {
      const item = createEl("div", "rank-row" + (row.key === "__other__" ? " is-other" : ""));
      item.tabIndex = 0;
      const label = createEl("span", "rank-label", row.label || row.key || "未知");
      label.title = row.project_path || row.key || row.label;
      const value = createEl("span", "rank-value", compact(row.total_tokens));
      const share = createEl("small", "", row.share_label || "");
      value.appendChild(share);
      const track = createEl("div", "rank-track");
      const fill = createEl("div", "rank-fill");
      fill.style.width = Math.max(0.5, (num(row.total_tokens) / max) * 100).toFixed(2) + "%";
      track.appendChild(fill);
      const detail =
        exact(row.total_tokens) +
        " Token · " +
        exact(row.events) +
        " 条记录 · " +
        exact(row.sessions) +
        " 个会话";
      item.title = detail + (kind === "project" && row.project_path ? "\n" + row.project_path : "");
      item.setAttribute("aria-label", (row.label || row.key) + "，" + detail);
      item.append(label, value, track);
      container.appendChild(item);
    });
  }

  function renderOverview(summary, range) {
    const list = $("#overview-list");
    clear(list);
    const total = num(summary.total_tokens);
    const sessions = num(summary.sessions);
    const days = num(summary.active_days);
    const rows = [
      ["会话数", exact(sessions)],
      ["请求 / 事件", exact(summary.events)],
      ["活跃天数", exact(days)],
      ["平均每会话", compact(sessions ? total / sessions : 0) + " Token"],
      ["平均每天", compact(days ? total / days : 0) + " Token"],
    ];
    rows.forEach(([label, value]) => {
      const row = createEl("div", "overview-row");
      row.append(createEl("span", "overview-label", label), createEl("span", "overview-value", value));
      list.appendChild(row);
    });
    const hit = num(summary.cache_hit_rate);
    const hitRow = createEl("div", "overview-row");
    hitRow.append(
      createEl("span", "overview-label", "缓存命中率"),
      createEl("span", "overview-value", pct(hit))
    );
    const hitMeter = createEl("div", "meter");
    const hitFill = createEl("div", "meter-fill");
    hitFill.style.width = Math.max(0, Math.min(1, hit)) * 100 + "%";
    hitFill.style.background = "var(--series-3)";
    hitMeter.appendChild(hitFill);
    hitRow.appendChild(hitMeter);
    list.appendChild(hitRow);
    const coverage = num(summary.cost_coverage === undefined ? 1 : summary.cost_coverage);
    const coverageRow = createEl("div", "overview-row");
    coverageRow.append(
      createEl("span", "overview-label", "价格覆盖"),
      createEl("span", "overview-value", pct(coverage))
    );
    const coverageMeter = createEl("div", "meter");
    const coverageFill = createEl("div", "meter-fill");
    coverageFill.style.width = Math.max(0, Math.min(1, coverage)) * 100 + "%";
    coverageFill.style.background = "var(--series-1)";
    coverageMeter.appendChild(coverageFill);
    coverageRow.appendChild(coverageMeter);
    list.appendChild(coverageRow);
    $("#overview-subtitle").textContent = range ? range.label : "";
  }

  function renderSessions(data) {
    const tbody = $("#sessions-table tbody");
    clear(tbody);
    const rows = data.rows || [];
    if (!rows.length) {
      const row = createEl("tr");
      const cell = createEl("td", "muted", "该筛选条件下没有会话");
      cell.colSpan = 6;
      row.appendChild(cell);
      tbody.appendChild(row);
    } else {
      rows.forEach((session) => {
        const row = createEl("tr");
        row.title = [
          "会话 " + session.session_id,
          formatDateTime(session.start_ts, true) + " → " + formatDateTime(session.end_ts, true),
          exact(session.events) + " 条用量记录 · " + formatDuration(session.duration),
          "输入 " + exact(session.input_tokens) + " / 输出 " + exact(session.output_tokens),
          "缓存读 " + exact(session.cache_read_tokens) + " / 缓存写 " + exact(session.cache_write_tokens),
        ].join("\n");

        const timeCell = createEl("td");
        timeCell.appendChild(createEl("div", "cell-main", formatDateTime(session.end_ts)));
        timeCell.appendChild(
          createEl("div", "cell-sub", formatDuration(session.duration) + " · " + exact(session.events) + " 条")
        );

        const sourceCell = createEl("td");
        const sourceWrap = createEl("span", "source-cell");
        const dot = createEl("span", "source-dot");
        dot.style.setProperty(
          "--swatch",
          "var(--" + sourceColorSlot(session.source) + ")"
        );
        sourceWrap.append(dot, document.createTextNode(session.source_label || session.source));
        sourceCell.appendChild(sourceWrap);

        const projectCell = createEl("td");
        const title = session.title || session.project_name || session.session_id;
        const main = createEl("div", "cell-main", title);
        main.title = title;
        const subText = [
          session.project_name || "未识别项目",
          "#" + (session.short_id || ""),
        ].filter(Boolean).join(" · ");
        projectCell.append(main, createEl("div", "cell-sub", subText));

        const modelCell = createEl("td");
        const chips = createEl("div", "chips");
        (session.models || []).slice(0, 3).forEach((model) => {
          chips.appendChild(createEl("span", "chip", model));
        });
        if ((session.models || []).length > 3) {
          chips.appendChild(createEl("span", "chip", "+" + (session.models.length - 3)));
        }
        if (!chips.childNodes.length) chips.appendChild(createEl("span", "chip", "—"));
        modelCell.appendChild(chips);

        const tokenCell = createEl("td", "num");
        const tokenMain = createEl("div", "", compact(session.total_tokens));
        tokenMain.title = exact(session.total_tokens) + " Token";
        tokenCell.appendChild(tokenMain);

        const costCell = createEl("td", "num");
        const costText = costDisplay(
          session.cost,
          session.cost_coverage,
          session.total_tokens
        );
        const costMain = createEl("div", "money", costText);
        costMain.title = "价格覆盖 " + pct(session.cost_coverage);
        costCell.appendChild(costMain);

        row.append(timeCell, sourceCell, projectCell, modelCell, tokenCell, costCell);
        tbody.appendChild(row);
      });
    }

    $("#sessions-subtitle").textContent =
      (data.range ? data.range.label : "") +
      " · " +
      exact(data.total) +
      " 个会话 · 按" +
      sortLabel(state.sort);
    $("#sessions-count").textContent = "共 " + exact(data.total) + " 个会话";
    const pages = Math.max(1, data.pages || 1);
    $("#page-info").textContent = "第 " + data.page + " / " + pages + " 页";
    $("#prev-page").disabled = data.page <= 1;
    $("#next-page").disabled = data.page >= pages;
  }

  function sourceColorSlot(source) {
    const map = {
      claude_code: "series-1",
      codex: "series-2",
      deepseek_harness: "series-3",
      gemini_cli: "series-4",
      copilot_cli: "series-5",
      unknown: "series-8",
    };
    return map[source] || "series-1";
  }

  async function triggerRefresh(rebuild = false, options = {}) {
    if (state.indexRunning) {
      showToast("已有索引任务在运行，请稍候");
      return;
    }
    if (rebuild && !options.skipConfirm) {
      const okay = window.confirm("重建索引会清空本地解析缓存并重新扫描全部日志，确认继续？");
      if (!okay) return;
    }
    state.pollSilent = Boolean(options.silent);
    try {
      await loadMeta();
      if (state.meta.index_status && state.meta.index_status.running) {
        state.indexRunning = true;
        renderLastIndex();
        startPolling();
        return;
      }
      state.indexRunning = true;
      renderLastIndex();
      setBusy(true, rebuild ? "正在重建索引…" : "正在扫描更新…");
      const response = await api("/api/refresh", {
        method: "POST",
        body: JSON.stringify({ rebuild: Boolean(rebuild) }),
      });
      if (!response.started) {
        showToast("已有索引任务在运行");
      }
      startPolling();
    } catch (error) {
      state.indexRunning = false;
      renderLastIndex();
      setBusy(false);
      showToast(error.message, true);
    }
  }

  function startPolling() {
    stopPolling();
    state.pollCount = 0;
    const poll = async () => {
      state.pollCount += 1;
      try {
        const meta = await loadMeta();
        const status = meta.index_status || {};
        if (status.running) {
          setBusy(true, status.message || "正在扫描更新…");
          $("#settings-refresh").disabled = true;
          $("#settings-rebuild").disabled = true;
          if (state.pollCount < 180) {
            state.pollTimer = setTimeout(poll, 900);
          } else {
            stopPolling();
            state.indexRunning = false;
            state.pollSilent = false;
            renderLastIndex();
            setBusy(false);
            showToast("索引耗时较长，请稍后刷新页面查看", true);
          }
          return;
        }
        stopPolling();
        state.indexRunning = false;
        renderLastIndex();
        const failed = status.phase === "error";
        await Promise.all([loadDashboard(), loadSessions()]);
        setBusy(false);
        $("#settings-refresh").disabled = false;
        $("#settings-rebuild").disabled = false;
        if ($("#settings-dialog").open) {
          renderSourceStatus();
          renderIndexDetail();
        }
        if (failed || !state.pollSilent) {
          showToast(failed ? status.message || "索引失败" : "索引已更新", failed);
        }
        state.pollSilent = false;
      } catch (error) {
        stopPolling();
        state.indexRunning = false;
        state.pollSilent = false;
        renderLastIndex();
        setBusy(false);
        showToast(error.message, true);
      }
    };
    renderLastIndex();
    setBusy(true, "正在扫描更新…");
    state.pollTimer = setTimeout(poll, 500);
  }

  function stopPolling() {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function bindEvents() {
    $("#range-pills").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-range]");
      if (!button) return;
      const range = button.dataset.range;
      state.range = range;
      $$("#range-pills button").forEach((item) => item.classList.toggle("active", item === button));
      requestAnimationFrame(updateRangeIndicator);
      const custom = $("#custom-range");
      custom.classList.toggle("hidden", range !== "custom");
      if (range === "custom") {
        if (!state.customFrom || !state.customTo) {
          const today = new Date();
          const weekAgo = new Date(today.getTime() - 6 * 86400000);
          state.customFrom = toDateInputValue(weekAgo);
          state.customTo = toDateInputValue(today);
          $("#from-date").value = state.customFrom;
          $("#to-date").value = state.customTo;
        }
        $("#from-date").focus();
        return;
      }
      reloadData();
    });

    $("#apply-custom").addEventListener("click", () => {
      const from = $("#from-date").value;
      const to = $("#to-date").value;
      if (!from || !to) {
        showToast("请选择开始和结束日期", true);
        return;
      }
      state.customFrom = from;
      state.customTo = to;
      state.range = "custom";
      reloadData();
    });

    $("#granularity").addEventListener("change", (event) => {
      state.granularity = event.target.value;
      loadDashboard();
    });

    ["source-filter", "model-filter", "project-filter"].forEach((id) => {
      $("#" + id).addEventListener("change", (event) => {
        if (id === "source-filter") state.source = event.target.value;
        if (id === "model-filter") state.model = event.target.value;
        if (id === "project-filter") state.project = event.target.value;
        state.page = 1;
        loadDashboard();
        loadSessions();
      });
    });

    $("#session-sort").addEventListener("change", (event) => {
      state.sort = event.target.value;
      state.page = 1;
      loadSessions();
    });

    $("#prev-page").addEventListener("click", () => {
      if (state.page > 1) {
        state.page -= 1;
        loadSessions();
      }
    });

    $("#next-page").addEventListener("click", () => {
      if (state.sessionsPage && state.page < state.sessionsPage.pages) {
        state.page += 1;
        loadSessions();
      }
    });

    $("#trend-table-toggle").addEventListener("click", (event) => {
      const wrap = $("#trend-table-wrap");
      const hidden = wrap.classList.toggle("hidden");
      event.currentTarget.setAttribute("aria-expanded", String(!hidden));
      event.currentTarget.textContent = hidden ? "数据表" : "收起表";
    });

    $("#heatmap-table-toggle").addEventListener("click", (event) => {
      const wrap = $("#heatmap-table-wrap");
      const hidden = wrap.classList.toggle("hidden");
      event.currentTarget.setAttribute("aria-expanded", String(!hidden));
      event.currentTarget.textContent = hidden ? "数据表" : "收起表";
    });

    const heatmapCells = $("#heatmap-cells");
    heatmapCells.addEventListener("pointerover", (event) => {
      const cell = event.target.closest(".heatmap-cell");
      if (cell) showHeatmapTooltip(cell, event.clientX, event.clientY);
    });
    heatmapCells.addEventListener("pointermove", (event) => {
      const cell = event.target.closest(".heatmap-cell");
      if (cell) showHeatmapTooltip(cell, event.clientX, event.clientY);
    });
    heatmapCells.addEventListener("pointerleave", hideHeatmapTooltip);
    document.addEventListener("scroll", hideHeatmapTooltip, true);
    window.addEventListener("resize", hideHeatmapTooltip);
    window.addEventListener("resize", () => {
      const scroll = $(".heatmap-scroll");
      if (!scroll) return;
      const wasAtEnd =
        scroll.scrollLeft >= scroll.scrollWidth - scroll.clientWidth - 2;
      requestAnimationFrame(() => {
        if (wasAtEnd) scroll.scrollLeft = scroll.scrollWidth;
      });
    });

    $("#refresh-btn").addEventListener("click", () => triggerRefresh(false));
    $("#empty-refresh").addEventListener("click", () => triggerRefresh(false));
    $("#theme-btn").addEventListener("click", toggleTheme);
    $("#settings-btn").addEventListener("click", openSettings);
    $("#settings-refresh").addEventListener("click", () => triggerRefresh(false));
    $("#settings-rebuild").addEventListener("click", () => triggerRefresh(true));
    $("#add-price-rule").addEventListener("click", () => {
      addPriceRow({ match: "", label: "", input: null, output: null, cache_read: null, cache_write: null, cache_write_long: null });
    });
    $("#save-prices").addEventListener("click", savePrices);
    $("#toggle-transparency").addEventListener("change", (event) => {
      setLowTransparency(event.target.checked);
    });
    $("#toggle-motion").addEventListener("change", (event) => {
      setMotionReduced(event.target.checked);
    });
    $("#settings-dialog").addEventListener("click", (event) => {
      if (event.target === $("#settings-dialog")) $("#settings-dialog").close();
    });
    document.addEventListener("pointermove", handleSheen, { passive: true });
    window.addEventListener("resize", () => {
      clearTimeout(state.rangeResizeTimer);
      state.rangeResizeTimer = setTimeout(updateRangeIndicator, 100);
    });
  }

  function toDateInputValue(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    return year + "-" + month + "-" + day;
  }

  async function openSettings() {
    const dialog = $("#settings-dialog");
    try {
      await loadMeta();
      if (!state.prices) {
        state.prices = await api("/api/prices");
      } else {
        state.prices = await api("/api/prices");
      }
      renderSettings();
      if (!dialog.open) dialog.showModal();
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function renderSettings() {
    if (!state.meta) return;
    syncVisualToggles();
    renderSourceStatus();
    renderIndexDetail();
    $("#price-currency").textContent = (state.prices && state.prices.currency) || "USD";
    renderUnknownModels();
    renderPriceRows();
  }

  function renderSourceStatus() {
    const container = $("#source-status");
    clear(container);
    if (!state.meta) return;
    (state.meta.sources || []).forEach((source) => {
      const item = createEl("div", "source-item");
      const head = createEl("div", "source-item-head");
      const title = createEl("span", "source-title");
      const dot = createEl("span", "status-dot");
      if (source.errors) dot.classList.add("error");
      else if (source.events > 0) dot.classList.add("present");
      title.appendChild(dot);
      title.appendChild(document.createTextNode(source.label));
      const status = createEl(
        "span",
        "source-meta",
        source.errors
          ? source.errors + " 个错误"
          : source.events > 0
          ? "已发现数据"
          : source.units > 0
          ? "已发现文件，暂无用量"
          : "未发现会话文件"
      );
      head.append(title, status);
      item.appendChild(head);
      const meta = createEl(
        "div",
        "source-meta",
        exact(source.units) + " 个文件 · " + exact(source.events) + " 条记录 · " + exact(source.sessions) + " 个会话"
      );
      item.appendChild(meta);
      (source.paths || []).forEach((path) => {
        item.appendChild(createEl("div", "source-path", path));
      });
      if (source.discovery_error) {
        item.appendChild(createEl("div", "source-error", "发现失败：" + source.discovery_error));
      }
      (source.unit_errors || []).forEach((error) => {
        item.appendChild(
          createEl("div", "source-error", (error.path ? error.path + "：" : "") + error.error)
        );
      });
      container.appendChild(item);
    });
  }

  function renderIndexDetail() {
    if (!state.meta) return;
    const stats = state.meta.last_index_stats || {};
    const status = state.meta.index_status || {};
    const pieces = [];
    if (status.running) {
      pieces.push("正在扫描：" + (status.message || ""));
    } else if (state.meta.last_index) {
      pieces.push("上次索引 " + formatDateTime(state.meta.last_index, true));
      if (stats.duration) pieces.push("耗时 " + Number(stats.duration).toFixed(2) + " 秒");
      if (stats.scanned !== undefined) pieces.push("本次处理 " + stats.scanned + " 个文件");
      if (stats.skipped) pieces.push("跳过 " + stats.skipped + " 个未变化文件");
      if (stats.errors) pieces.push(stats.errors + " 个错误");
    } else {
      pieces.push("尚未建立索引");
    }
    if (state.meta.counts) {
      pieces.push("数据库 " + formatBytes(state.meta.counts.db_size));
    }
    $("#index-detail").textContent = pieces.join(" · ");
  }

  function renderUnknownModels() {
    const container = $("#unknown-models");
    clear(container);
    const unknown = (state.meta && state.meta.prices && state.meta.prices.unknown_models) || [];
    if (!unknown.length) {
      container.appendChild(createEl("span", "muted", "所有已出现的模型都已配置价格。"));
      return;
    }
    container.appendChild(createEl("span", "muted", "未配置价格的模型："));
    unknown.forEach((model) => {
      const chip = createEl("span", "unknown-chip");
      chip.appendChild(document.createTextNode(model));
      const button = createEl("button", "", "添加价格");
      button.type = "button";
      button.addEventListener("click", () => {
        addPriceRow({
          match: model,
          label: model,
          input: null,
          output: null,
          cache_read: null,
          cache_write: null,
          cache_write_long: null,
        });
      });
      chip.appendChild(button);
      container.appendChild(chip);
    });
  }

  function renderPriceRows() {
    const tbody = $("#price-table-body");
    clear(tbody);
    const rules = (state.prices && state.prices.rules) || [];
    rules.forEach((rule) => addPriceRow(rule, false));
    if (!rules.length) {
      const row = createEl("tr");
      const cell = createEl("td", "muted", "还没有价格规则，点击「添加规则」开始。");
      cell.colSpan = 8;
      row.appendChild(cell);
      tbody.appendChild(row);
    }
  }

  function addPriceRow(rule, focus = true) {
    const tbody = $("#price-table-body");
    if (tbody.firstChild && tbody.firstChild.children.length === 1) {
      // Remove the empty-state row before inserting the first real row.
      const first = tbody.firstChild.firstChild;
      if (first && first.classList.contains("muted")) clear(tbody);
    }
    const row = createEl("tr");
    row._rule = rule || {};
    row.appendChild(priceInputCell("match-input", rule.match || "", "text", "deepseek-flash*"));
    row.appendChild(priceInputCell("label-input", rule.label || "", "text", "显示名称"));
    [
      ["input", "输入"],
      ["output", "输出"],
      ["cache_read", "缓存读"],
      ["cache_write", "缓存写"],
      ["cache_write_long", "长缓存写"],
    ].forEach(([key, placeholder]) => {
      row.appendChild(priceNumberCell(key, rule[key], placeholder));
    });
    const action = createEl("td");
    const remove = createEl("button", "remove-price", "×");
    remove.type = "button";
    remove.title = "删除这条价格规则";
    remove.setAttribute("aria-label", "删除价格规则");
    remove.addEventListener("click", () => {
      row.remove();
      if (!tbody.children.length) renderPriceRows();
    });
    action.appendChild(remove);
    row.appendChild(action);
    tbody.appendChild(row);
    if (focus && !rule.match) {
      const input = row.querySelector(".match-input");
      if (input) input.focus();
    }
  }

  function priceInputCell(className, value, type, placeholder) {
    const cell = createEl("td");
    const input = document.createElement("input");
    input.type = type;
    input.className = className;
    input.value = value === null || value === undefined ? "" : String(value);
    input.placeholder = placeholder || "";
    cell.appendChild(input);
    return cell;
  }

  function priceNumberCell(key, value, placeholder) {
    const cell = createEl("td", "num");
    const input = document.createElement("input");
    input.type = "number";
    input.min = "0";
    input.step = "0.001";
    input.dataset.key = key;
    input.value = value === null || value === undefined ? "" : String(value);
    input.placeholder = placeholder || "—";
    cell.appendChild(input);
    return cell;
  }

  async function savePrices() {
    if (state.priceSaving) return;
    const rows = $$("#price-table-body tr");
    const rules = [];
    try {
      rows.forEach((row) => {
        if (!row.querySelector(".match-input")) return;
        const original = row._rule || {};
        const match = row.querySelector(".match-input").value.trim();
        if (!match) throw new Error("有一条规则没有填写模型匹配");
        const label = row.querySelector(".label-input").value.trim() || match;
        const readNumber = (key) => {
          const input = row.querySelector('input[data-key="' + key + '"]');
          if (!input || input.value.trim() === "") return null;
          const value = Number(input.value);
          if (!Number.isFinite(value) || value < 0) throw new Error("价格必须是非负数字：" + match);
          return value;
        };
        const rule = {
          match,
          label,
          input: readNumber("input"),
          output: readNumber("output"),
          cache_read: readNumber("cache_read"),
          cache_write: readNumber("cache_write"),
          cache_write_long: readNumber("cache_write_long"),
          vendor: original.vendor || "",
          source: original.source || "",
          notes: original.notes || "",
        };
        if (original.long_context) rule.long_context = original.long_context;
        if (original.schedule) rule.schedule = original.schedule;
        rules.push(rule);
      });
      if (!rules.length) throw new Error("至少需要一条价格规则");
      state.priceSaving = true;
      $("#save-prices").disabled = true;
      const response = await api("/api/prices", {
        method: "PUT",
        body: JSON.stringify({
          currency: (state.prices && state.prices.currency) || "USD",
          symbol: (state.prices && state.prices.symbol) || "$",
          rules,
        }),
      });
      state.prices = response.prices;
      await loadMeta();
      renderSettings();
      await Promise.all([loadDashboard(), loadSessions()]);
      showToast("价格已保存，费用估算已更新");
    } catch (error) {
      showToast(error.message, true);
    } finally {
      state.priceSaving = false;
      $("#save-prices").disabled = false;
    }
  }

  function initTheme() {
    const stored = localStorage.getItem("tokcat-theme");
    const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    const initial = stored === "light" || stored === "dark" ? stored : media && media.matches ? "dark" : "light";
    applyTheme(initial);
    if (media && media.addEventListener) {
      media.addEventListener("change", (event) => {
        if (!localStorage.getItem("tokcat-theme")) {
          applyTheme(event.matches ? "dark" : "light");
        }
      });
    }
  }

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    if (state.dashboard && typeof window.Chart !== "undefined") {
      renderTrend(state.dashboard, true);
    }
  }

  function toggleTheme() {
    const current = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
    const next = current === "dark" ? "light" : "dark";
    const apply = () => {
      localStorage.setItem("tokcat-theme", next);
      applyTheme(next);
    };
    if (motionEnabled() && document.startViewTransition) {
      try {
        document.startViewTransition(apply);
        return;
      } catch (error) {
        // Fall through to an immediate switch if the browser rejects the transition.
      }
    }
    apply();
  }

  async function init() {
    initVisualPrefs();
    initTheme();
    bindEvents();
    updateRangeIndicator();
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => updateRangeIndicator());
    }
    setBusy(true, "正在读取本地索引…");
    try {
      await loadMeta();
      await Promise.all([loadDashboard(), loadSessions()]);
      renderSettings();
      setBusy(false);
      if (state.meta && state.meta.auto_refresh_on_open) {
        setTimeout(() => triggerRefresh(false, { skipConfirm: true, silent: true }), 350);
      }
    } catch (error) {
      setBusy(false);
      showToast(error.message, true);
      $("#status-line").textContent = "无法连接 TokCat 服务：" + error.message;
      $("#status-line").classList.remove("hidden");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
