import SwiftUI
import AppKit

struct CompactDashboardView: View {
    enum Presentation {
        case popover
        case notch
    }

    @ObservedObject var store: GlanceStore
    @ObservedObject var settings: AppSettings
    let presentation: Presentation
    let onOpenDashboard: () -> Void
    let onOpenSettings: () -> Void
    let onClose: () -> Void
    var previewMode: Bool

    @State private var selectedRange = "today"
    @Namespace private var rangeNamespace

    init(
        store: GlanceStore,
        settings: AppSettings,
        presentation: Presentation,
        previewMode: Bool = false,
        onOpenDashboard: @escaping () -> Void = {},
        onOpenSettings: @escaping () -> Void = {},
        onClose: @escaping () -> Void = {}
    ) {
        self.store = store
        self.settings = settings
        self.presentation = presentation
        self.previewMode = previewMode
        self.onOpenDashboard = onOpenDashboard
        self.onOpenSettings = onOpenSettings
        self.onClose = onClose
    }

    private struct RangeOption: Identifiable {
        let id: String
        let label: String
    }

    private static let rangeOptions = [
        RangeOption(id: "today", label: "今天"),
        RangeOption(id: "week", label: "本周"),
        RangeOption(id: "month", label: "本月"),
    ]

    private var isNotch: Bool { presentation == .notch }
    private var range: RangeGlance? { store.data?.ranges[selectedRange] }
    private var summary: UsageSummary? { range?.summary }

    var body: some View {
        VStack(spacing: 0) {
            header
            if previewMode {
                content
            } else {
                ScrollView(.vertical, showsIndicators: false) {
                    content
                }
            }
            footer
        }
        .frame(width: 400, height: previewMode ? 700 : (isNotch ? 600 : 620))
        .background(background)
        .tint(TokTheme.blue)
    }

    private var content: some View {
        VStack(spacing: 10) {
            rangePicker
            if let error = store.error {
                errorBanner(error)
            }
            hero
            trendSection
            heatmapSection
            breakdowns
        }
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 10)
    }

    private var header: some View {
        HStack(spacing: 9) {
            ZStack {
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [TokTheme.blue, TokTheme.blue.opacity(0.72)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                Image(systemName: "cat.fill")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(.white)
            }
            .frame(width: 30, height: 30)

            VStack(alignment: .leading, spacing: 0) {
                Text("TokCat")
                    .font(.system(size: 14, weight: .bold))
                Text("本地 AI 编程用量")
                    .font(.system(size: 9.5))
                    .foregroundStyle(.secondary)
            }

            Spacer(minLength: 4)

            if store.isLoading {
                ProgressView()
                    .controlSize(.small)
                    .scaleEffect(0.65)
                    .frame(width: 26, height: 26)
            } else {
                GlassIconButton(systemName: "arrow.clockwise", help: "刷新用量") {
                    Task { await store.refresh(triggerIndex: true) }
                }
            }

            if isNotch {
                GlassIconButton(systemName: "xmark", help: "收起", action: onClose)
            } else {
                GlassIconButton(systemName: "gearshape", help: "设置", action: onOpenSettings)
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 12)
        .padding(.bottom, 7)
    }

    private var rangePicker: some View {
        HStack(spacing: 2) {
            ForEach(Self.rangeOptions) { item in
                let selected = selectedRange == item.id
                Button {
                    withAnimation(.spring(response: 0.28, dampingFraction: 0.86)) {
                        selectedRange = item.id
                    }
                } label: {
                    Text(item.label)
                        .font(.system(size: 10.5, weight: selected ? .semibold : .regular))
                        .foregroundStyle(selected ? Color.primary : Color.secondary)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 5)
                        .background {
                            if selected {
                                Capsule()
                                    .fill(Color.primary.opacity(0.075))
                                    .matchedGeometryEffect(id: "range", in: rangeNamespace)
                            }
                        }
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(3)
        .background(Capsule().fill(Color.primary.opacity(0.045)))
        .overlay(Capsule().stroke(Color.primary.opacity(0.05), lineWidth: 0.5))
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(summary.map { TokFormat.compact($0.totalTokens) } ?? "—")
                    .font(.system(size: 34, weight: .semibold))
                    .monospacedDigit()
                    .lineLimit(1)
                Text("Token")
                    .font(.system(size: 10.5))
                    .foregroundStyle(.secondary)
                Spacer(minLength: 4)
                if let summary {
                    DeltaBadge(previous: range?.previous, current: summary.totalTokens)
                }
            }

            HStack(spacing: 8) {
                StatCell(label: "费用", value: TokFormat.costLabel(summary))
                StatCell(
                    label: "缓存命中",
                    value: summary.map { TokFormat.pct($0.cacheHitRate) } ?? "—"
                )
                StatCell(
                    label: "会话",
                    value: summary.map { TokFormat.exact($0.sessions) } ?? "—"
                )
            }
        }
        .padding(11)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.primary.opacity(0.032)))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Color.primary.opacity(0.05), lineWidth: 0.5)
        )
    }

    private var trendSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("近 14 天")
                    .font(.system(size: 10, weight: .semibold))
                Spacer()
                Text("按日 Token")
                    .font(.system(size: 9))
                    .foregroundStyle(.tertiary)
            }
            MiniBarChart(buckets: store.data?.days14.buckets ?? [])
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.primary.opacity(0.026)))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Color.primary.opacity(0.045), lineWidth: 0.5)
        )
    }

    private var heatmapSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("近 12 周")
                    .font(.system(size: 10, weight: .semibold))
                Spacer()
                Text("按日 Token")
                    .font(.system(size: 9))
                    .foregroundStyle(.tertiary)
            }
            MiniHeatmap(heatmap: store.data?.heatmap)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.primary.opacity(0.026)))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Color.primary.opacity(0.045), lineWidth: 0.5)
        )
    }

    private var breakdowns: some View {
        HStack(alignment: .top, spacing: 14) {
            BreakdownColumn(
                title: "平台",
                rows: range?.sources ?? [],
                color: { row in TokTheme.source(slot: row.color) }
            )
            BreakdownColumn(
                title: "模型",
                rows: range?.models ?? [],
                color: { _ in TokTheme.blue }
            )
        }
        .padding(.horizontal, 2)
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(spacing: 6) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 10))
                .foregroundStyle(TokTheme.orange)
            Text(message)
                .font(.system(size: 9.5))
                .foregroundStyle(.secondary)
                .lineLimit(2)
            Spacer(minLength: 4)
            Button("重试") {
                Task { await store.refresh(triggerIndex: true) }
            }
            .buttonStyle(.plain)
            .font(.system(size: 9.5, weight: .semibold))
            .foregroundStyle(TokTheme.blue)
        }
        .padding(9)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(TokTheme.orange.opacity(0.08)))
    }

    private var footer: some View {
        HStack(spacing: 8) {
            Button {
                onOpenDashboard()
            } label: {
                Label("打开完整仪表盘", systemImage: "arrow.up.right.square")
            }
            .buttonStyle(GlassButtonStyle(prominent: true))

            Spacer(minLength: 4)

            if let updated = store.lastUpdated {
                Text("更新 \(TokFormat.time(updated))")
                    .font(.system(size: 9))
                    .foregroundStyle(.tertiary)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(Color.primary.opacity(0.02))
        .overlay(alignment: .top) {
            Rectangle()
                .fill(Color.primary.opacity(0.05))
                .frame(height: 0.5)
        }
    }

    @ViewBuilder
    private var background: some View {
        if isNotch {
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(.ultraThinMaterial)
                .overlay(
                    RoundedRectangle(cornerRadius: 20, style: .continuous)
                        .stroke(Color.white.opacity(0.13), lineWidth: 0.6)
                )
        } else {
            Color.clear
        }
    }
}
