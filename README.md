# TokCat

TokCat 是一个本地运行的 AI 编程 Token 用量仪表盘。它读取本机 AI Coding 工具留下的会话日志，按天、周、月汇总 Token 用量、缓存命中与参考费用，并用本地 Web 界面呈现。

- 支持 **Claude Code、Codex CLI、DeepSeek Harness、Gemini CLI、GitHub Copilot CLI**
- 统一为 **输入 / 输出 / 缓存读取 / 缓存写入** 四类 Token
- 日 / 周 / 月 / 全部时间，按平台、模型、项目筛选
- **52 周 Token 热力图**：按日总 Token、悬停明细、连续活跃统计和数据表
- SQLite 增量索引，只处理新增或变化的日志
- 费用参考：内置可编辑价格表，支持缓存价、长上下文阶梯价、DeepSeek 峰谷价
- **液态玻璃界面**：环境光、背景模糊、边缘高光、指针高光与克制的动效；支持降低透明度和减少动效
- **macOS 原生 App**：菜单栏常驻 + 可选刘海 HUD，共享同一份 Python 后端和 SQLite 索引
- 全部数据只在本机处理，默认监听 `127.0.0.1`，不发起外部请求

## 快速开始

要求 macOS / Linux，Python 3.9+（macOS 自带的 Python 即可）。**不需要 Node，也不需要联网。**

```bash
cd "TokCat"
python3 tokcat.py
```

启动后会自动打开 <http://127.0.0.1:8787/>。首次启动会扫描本机日志，之后只处理新增或变化的文件。

常用参数：

```bash
python3 tokcat.py --scan          # 只扫描索引，不启动网页
python3 tokcat.py --rebuild       # 清空索引并全量重建
python3 tokcat.py --port 8790     # 换端口
python3 tokcat.py --no-open       # 不自动打开浏览器
python3 tokcat.py --verbose       # 输出详细请求日志和错误堆栈
```

## 外观与动效

界面使用纯 CSS 实现液态玻璃：低饱和环境光与噪点、`backdrop-filter` 背景模糊、饱和度、边缘高光、内阴影和指针跟随高光。不加载外部字体，不引入 React/Tailwind 或构建链。

- **设置 → 外观与动效** 可以开启「降低透明度」和「减少动效」。
- 默认跟随系统 `prefers-reduced-motion` / `prefers-reduced-transparency`，用户选择保存在浏览器 localStorage。
- 动效包括卡片悬浮高光、数字滚动、图表平滑过渡、分段控件滑轨、弹窗弹簧、刷新旋转和页面入场；减少动效时全部关闭或降级。
- 低透明度模式会关闭 `backdrop-filter`、减弱环境光，改用实心玻璃面板，适合低配设备或长时间挂着仪表盘。
- 为了兼容 Safari/Firefox 并控制 GPU 占用，本版使用 CSS 玻璃配方，不包含 SVG/WebGL 边缘折射。
- 设计参考了 [nikdelvin/liquid-glass](https://github.com/nikdelvin/liquid-glass)、[rdev/liquid-glass-react](https://github.com/rdev/liquid-glass-react)、[glasscn-ui](https://github.com/itsjavi/glasscn-ui) 和 [web-animation-skills 的玻璃配方](https://github.com/iart-ai/web-animation-skills/blob/main/skills/glassmorphism/references/glass-recipes.md)；本版用纯 CSS + 原生 JS 实现，没有引入这些依赖。

## Token 热力图

- 主界面新增 GitHub 贡献图式的 **最近 52 周每日总 Token** 热力图。
- 颜色按有用量日期的分位强度分 5 档，从浅到深表示 Token 从少到多；空格表示当天没有用量，蓝框标出今天。
- 悬停单元格可查看日期、总量、输入/输出/缓存读/写、会话数、请求数和参考费用；移动端可横向滑动查看最近几周。
- 支持「数据表」视图（只列出有用量的日期），并提供总 Token、活跃天数、单日最高、最长连续活跃统计。
- 热力图是**固定 52 周窗口**，不受上方时间范围影响；平台、模型、项目筛选仍然生效。

## macOS 原生 App（菜单栏 + 刘海 HUD）

原生 App 位于 `mac/`，用 SwiftUI/AppKit 实现，和 Web 仪表盘共用同一份后端、SQLite 和价格表。

```bash
./mac/install.sh
```

脚本会编译并安装到 `~/Applications/TokCat.app`。构建只需要 Command Line Tools（不需要完整 Xcode）；当前用 **macOS 26.5 SDK** 编译，因为 CLT 自带的 Swift 6.3.3 与默认 27.0 SDK 不匹配。App 使用 ad-hoc 签名，不经过 App Store。

- **菜单栏**：猫图标 + 今日 Token（设置里可切换本周 / 今日费用 / 仅图标）；左键玻璃弹窗，右键菜单。
- **弹窗**：今天 / 本周 / 本月；总量、费用、缓存命中、会话；14 天趋势；12 周迷你热力图；Top 3 平台 / 模型；打开完整仪表盘。
- **刘海 HUD**：只在本机带刘海的内置屏出现；收起为约 **270×33** 的纯黑横条，与物理刘海连成一体，左右翼常显「今日 Token / 本周 Token」；**鼠标进入刘海区域即直接纵向展开**为约 **270×433** 的详细统计面板（内容区 270×400，即之前 2/3 版本的尺寸），包含今天 / 本周 / 本月、14 天趋势、12 周热力图和 Top 平台 / 模型，不需要点击，也没有横向二次展开；页脚提供「退出」按钮，点击后收起刘海组件并退出 App；菜单栏图标仍可打开 400×620 的摘要弹窗；外接屏自动回退菜单栏。
- **完整仪表盘**：默认在原生 WKWebView 窗口打开，也可在设置里改为默认浏览器。
- **后端**：App 启动时检测 `127.0.0.1:8787`，复用或拉起 `tokcat.py`；每 5 分钟增量刷新。新增只读 `/api/glance` 给原生端使用。App 手动启动，不添加登录项；退出时停止由 App 启动的服务。
- **URL scheme**：`tokcat://popover`、`tokcat://notch`、`tokcat://dashboard`、`tokcat://settings`、`tokcat://refresh`，可用于快捷指令或脚本。
- **项目路径**：构建时写入 `Info.plist`；项目移动后在 App 设置里修改目录并重连。
- 原生 App 的迷你热力图是最近 12 周；完整 52 周热力图仍在 Web 仪表盘。

## 数据来源

| 平台 | 读取位置 | 主要字段 |
| --- | --- | --- |
| Claude Code | `~/.claude/projects/**/*.jsonl` | `message.usage`、`cost-state`、`ai-title` |
| Codex CLI | `~/.codex/sessions/**/rollout-*.jsonl[.zst]`、`~/.codex/archived_sessions` | `token_usage_record`、`turn_context` |
| DeepSeek Harness | `~/.dsh/sessions/**/session*.jsonl.zstd`、`~/.dsh/storages/session_projcache` | `assistant/message` 的 `usage`、`tokenUsage` 汇总 |
| Gemini CLI | `~/.gemini/tmp/**/chats/session-*.json[l]` | `messages[].tokens` |
| Copilot CLI | `~/.copilot/session-state/**/events.jsonl`、`~/.copilot/chats`、`~/.copilot/session-store.db` | `assistant.usage`、`session.shutdown.modelMetrics`、SQLite 用量表 |

环境变量可以覆盖默认根目录：`CLAUDE_CONFIG_DIR`、`CODEX_HOME`、`DSH_HOME`、`GEMINI_HOME`、`COPILOT_HOME`。也可以复制 `config/tokcat.example.json` 为 `config/tokcat.json` 后修改。

### 口径

- **总 Token** = 未缓存输入 + 输出 + 缓存读取 + 缓存写入。
- 输出包含推理 Token；推理 Token 只作为子集展示，不重复相加。
- Claude Code 的同一条 `message.id` 流式快照会去重，并按各字段最大值合并。
- Codex 按 `thread_id` 区分会话；`input_tokens` 扣除 `cached_input_tokens` 后作为未缓存输入。
- 时间按本机时区；自然周从周一开始。
- **缓存命中率** = 缓存读取 / (未缓存输入 + 缓存读取 + 缓存写入)。

## 费用估算

- 价格单位为每 100 万 Token 的 USD，默认覆盖 Anthropic、OpenAI、DeepSeek 和部分 Gemini 模型。
- **设置 → 模型价格** 可以直接编辑；长上下文阶梯价、DeepSeek 峰谷价等高级规则保存在 `config/prices.json`（首次启动自动生成），编辑简单价格时不会覆盖它们。手动修改该 JSON 后需要重启 TokCat 才会生效。
- 没有配置价格的模型不参与费用计算；KPI 会显示「价格覆盖率」，设置中会列出未配价模型。
- 费用是按公开 API 价格计算的参考值。订阅套餐、企业协议、中转服务的实际扣费可能不同。
- DeepSeek 高峰时段按 2 倍估算（UTC 周一至周五 01:00–04:00、06:00–10:00），暂不处理中国节假日。
- `codex-auto-review` 按 GPT-5.6 Luna 的公开近似单价估算；ChatGPT 登录用户的自动审查可能免费。

## 隐私与安全

- 只读取本地日志，默认只监听 `127.0.0.1`。
- 不上传数据，不调用外部 API；Chart.js 与 zstd 解压组件随项目打包。
- 刷新索引、保存价格等写操作需要本地随机令牌，并校验 `Origin`。
- 删除 `data/tokcat.db` 即可清空索引，原始日志不受影响。

## 项目结构

```text
TokCat/
├── tokcat.py              # 启动入口
├── tokcat/
│   ├── scanners/          # 五个平台日志解析器
│   ├── indexer.py         # 扫描单位、增量索引、失效清理
│   ├── aggregate.py       # 汇总、时间序列、拆分、会话
│   ├── pricing.py         # 价格匹配与费用计算
│   ├── server.py          # HTTP API + 静态文件
│   ├── db.py              # SQLite 表结构
│   └── config.py / util.py
├── web/                   # 仪表盘前端（HTML/CSS/JS + Chart.js）
├── mac/                   # 原生 macOS App（SwiftUI/AppKit）
├── config/                # tokcat.example.json；首次运行生成 prices.json
├── data/                  # tokcat.db（运行时生成）
├── vendor/                # zstandard 解压组件
└── tests/                 # 解析器、计费、索引测试
```

## 开发与测试

```bash
python3 -m unittest discover -s tests -v
```

测试覆盖 Claude Code 流式去重、Codex 缓存拆分与模型映射、DeepSeek zstd 事件与 projcache 回退、Gemini 快照合并、Copilot usage/shutdown 回退、价格匹配、长上下文/峰谷价、聚合与增量索引。

## 已知限制

- **Gemini**：支持 Gemini CLI 的 `chats/session-*` 记录；Google Antigravity 的 protobuf / 数据库会话目前不解析。
- **Copilot CLI**：部分版本不持久化逐请求 usage，只能从 `session.shutdown` 或 `session-store.db` 读取；日志里没有 Token 时会显示 0。
- **DeepSeek Harness**：当前解析 `assistant/message` 与 `compaction/summary` 的 usage 事件；会话文件为空时回退到 projcache 的累计值。
- 各工具的日志格式会随版本变化；解析失败会在「设置 → 数据源」里显示错误，不影响原始日志。
- 全量扫描大日志需要时间；日常使用增量刷新即可。
- `vendor/zstandard` 按当前 Python 3.9（macOS arm64）打包。如果更换 Python 版本，请重新执行 `python3 -m pip install --target vendor zstandard`，否则压缩历史日志会被跳过并在设置里显示错误。

## License

本项目采用 MIT License，详见 [LICENSE](LICENSE)。第三方组件（Chart.js、zstandard）保留各自许可证。
