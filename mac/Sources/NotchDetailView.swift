import SwiftUI
import Combine

@MainActor
final class NotchPresentation: ObservableObject {
    @Published var expanded = false
    @Published var cameraWidth: CGFloat = 185
}

struct NotchDetailView: View {
    static let width: CGFloat = 270
    static let compactHeight: CGFloat = 33
    static let expandedHeight: CGFloat = 433
    static let cornerRadius: CGFloat = 16

    @ObservedObject var store: GlanceStore
    @ObservedObject var presentation: NotchPresentation
    let onOpenDashboard: () -> Void
    let onClose: () -> Void
    let onQuit: () -> Void

    @State private var selectedRange = "today"
    @Namespace private var rangeNamespace

    private struct RangeOption: Identifiable {
        let id: String
        let label: String
    }

    private static let rangeOptions = [
        RangeOption(id: "today", label: "今天"),
        RangeOption(id: "week", label: "本周"),
        RangeOption(id: "month", label: "本月"),
    ]

    private var range: RangeGlance? { store.data?.ranges[selectedRange] }
    private var summary: UsageSummary? { range?.summary }
    private var todaySummary: UsageSummary? { store.data?.ranges["today"]?.summary }
    private var weekSummary: UsageSummary? { store.data?.ranges["week"]?.summary }
    private var todayText: String {
        todaySummary.map { TokFormat.compact($0.totalTokens) } ?? "—"
    }
    private var weekText: String {
        weekSummary.map { TokFormat.compact($0.totalTokens) } ?? "—"
    }

    var body: some View {
        VStack(spacing: 0) {
            compactBar
            panelContent
                .frame(width: Self.width, height: Self.expandedHeight - Self.compactHeight)
                .scaleEffect(presentation.expanded ? 1 : 0.94, anchor: .top)
                .opacity(presentation.expanded ? 1 : 0)
                .animation(
                    .spring(response: 0.34, dampingFraction: 0.8),
                    value: presentation.expanded
                )
        }
        .frame(width: Self.width, height: Self.expandedHeight)
        .background(shellBackground)
        .environment(\.colorScheme, .dark)
        .tint(TokTheme.blue)
    }

    private var compactBar: some View {
        HStack(spacing: 0) {
            HStack(spacing: 4) {
                Capsule()
                    .fill(
                        LinearGradient(
                            colors: [TokTheme.blue, TokTheme.aqua],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .frame(width: 2, height: 15)
                miniMetric(label: "今日", value: todayText, alignment: .leading)
            }
            .frame(maxWidth: .infinity, alignment: .trailing)

            Color.clear
                .frame(width: presentation.cameraWidth)

            miniMetric(label: "本周", value: weekText, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, 3)
        .frame(width: Self.width, height: Self.compactHeight)
        .background(Color.black)
        .contentShape(Rectangle())
        .help("悬停查看详细用量")
        .accessibilityElement(children: .combine)
        .accessibilityLabel("TokCat 刘海。今日 \(todayText) Token，本周 \(weekText) Token。悬停查看详细统计。")
    }

    private func miniMetric(
        label: String,
        value: String,
        alignment: HorizontalAlignment
    ) -> some View {
        VStack(alignment: alignment, spacing: 0) {
            Text(label)
                .font(.system(size: 8, weight: .medium))
                .foregroundStyle(Color.white.opacity(0.52))
            Text(value)
                .font(.system(size: 11, weight: .semibold, design: .rounded))
                .monospacedDigit()
                .foregroundStyle(Color.white)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .fixedSize(horizontal: true, vertical: false)
    }

    @ViewBuilder
    private var shellBackground: some View {
        UnevenRoundedRectangle(
            topLeadingRadius: 0,
            bottomLeadingRadius: Self.cornerRadius,
            bottomTrailingRadius: Self.cornerRadius,
            topTrailingRadius: 0,
            style: .continuous
        )
        .fill(Color.black)
    }

    private var panelContent: some View {
        VStack(spacing: 6) {
            header
            rangePicker
            hero
            trendSection
            heatmapSection
            topRow
            Spacer(minLength: 0)
            footer
        }
        .padding(.horizontal, 10)
        .padding(.top, 8)
        .padding(.bottom, 8)
    }

    private var header: some View {
        HStack(spacing: 6) {
            ZStack {
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [TokTheme.blue, TokTheme.blue.opacity(0.72)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                Image(systemName: "cat.fill")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white)
            }
            .frame(width: 24, height: 24)

            Text("TokCat")
                .font(.system(size: 12, weight: .bold))

            Spacer(minLength: 2)

            if store.isLoading {
                ProgressView()
                    .controlSize(.mini)
                    .frame(width: 22, height: 22)
            } else {
                NotchIconButton(systemName: "arrow.clockwise", help: "刷新用量") {
                    Task { await store.refresh(triggerIndex: true) }
                }
            }
            NotchIconButton(systemName: "xmark", help: "收起", action: onClose)
        }
        .frame(height: 26)
    }

    private var rangePicker: some View {
        HStack(spacing: 1) {
            ForEach(Self.rangeOptions) { item in
                let selected = selectedRange == item.id
                Button {
                    withAnimation(.spring(response: 0.26, dampingFraction: 0.86)) {
                        selectedRange = item.id
                    }
                } label: {
                    Text(item.label)
                        .font(.system(size: 9, weight: selected ? .semibold : .regular))
                        .foregroundStyle(selected ? Color.primary : Color.secondary)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 3)
                        .background {
                            if selected {
                                Capsule()
                                    .fill(Color.primary.opacity(0.075))
                                    .matchedGeometryEffect(id: "notchRange", in: rangeNamespace)
                            }
                        }
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(2)
        .background(Capsule().fill(Color.primary.opacity(0.04)))
        .overlay(Capsule().stroke(Color.primary.opacity(0.05), lineWidth: 0.5))
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(summary.map { TokFormat.compact($0.totalTokens) } ?? "—")
                    .font(.system(size: 26, weight: .semibold))
                    .monospacedDigit()
                    .lineLimit(1)
                Text("Token")
                    .font(.system(size: 8.5))
                    .foregroundStyle(.secondary)
                Spacer(minLength: 2)
                if let delta = deltaText {
                    Text(delta)
                        .font(.system(size: 8, weight: .medium))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(Color.primary.opacity(0.055)))
                }
            }

            HStack(spacing: 6) {
                NotchStat(label: "费用", value: TokFormat.costLabel(summary))
                NotchStat(
                    label: "缓存命中",
                    value: summary.map { TokFormat.pct($0.cacheHitRate) } ?? "—"
                )
                NotchStat(
                    label: "会话",
                    value: summary.map { TokFormat.exact($0.sessions) } ?? "—"
                )
            }
        }
        .padding(7)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.primary.opacity(0.03)))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(Color.primary.opacity(0.045), lineWidth: 0.5)
        )
    }

    private var deltaText: String? {
        guard let summary, let previous = range?.previous else { return nil }
        var text = TokFormat.delta(previous: previous, current: summary.totalTokens)
        if text == "—" { return nil }
        text = text.replacingOccurrences(of: " 较上一周期", with: "")
        text = text.replacingOccurrences(of: "本周期新增用量", with: "新增")
        return text
    }

    private var trendSection: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text("近 14 天")
                    .font(.system(size: 9, weight: .semibold))
                Spacer()
                Text("按日 Token")
                    .font(.system(size: 8))
                    .foregroundStyle(.tertiary)
            }
            MiniBarChart(buckets: store.data?.days14.buckets ?? [], chartHeight: 30)
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.primary.opacity(0.025)))
    }

    private var heatmapSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("近 12 周")
                    .font(.system(size: 9, weight: .semibold))
                Spacer()
                Text("按日 Token")
                    .font(.system(size: 8))
                    .foregroundStyle(.tertiary)
            }
            MiniHeatmap(
                heatmap: store.data?.heatmap,
                cellSize: 10,
                gap: 2,
                showLegend: true
            )
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.primary.opacity(0.025)))
    }

    private var topRow: some View {
        HStack(spacing: 5) {
            if let source = range?.sources.first {
                HStack(spacing: 3) {
                    Circle()
                        .fill(TokTheme.source(slot: source.color))
                        .frame(width: 4, height: 4)
                    Text(source.label)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 2)
                    Text(TokFormat.compact(source.totalTokens))
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            Rectangle()
                .fill(Color.primary.opacity(0.08))
                .frame(width: 0.5, height: 10)
            if let model = range?.models.first {
                HStack(spacing: 3) {
                    Circle()
                        .fill(TokTheme.blue)
                        .frame(width: 4, height: 4)
                    Text(model.label)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 2)
                    Text(TokFormat.compact(model.totalTokens))
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .font(.system(size: 8.5))
        .frame(height: 14)
    }

    private var footer: some View {
        HStack(spacing: 6) {
            Button(action: onOpenDashboard) {
                Label("打开仪表盘", systemImage: "arrow.up.right.square")
                    .font(.system(size: 9.5, weight: .semibold))
                    .padding(.horizontal, 9)
                    .padding(.vertical, 4)
                    .background(Capsule().fill(TokTheme.blue))
                    .foregroundStyle(.white)
            }
            .buttonStyle(.plain)

            Spacer(minLength: 2)

            if let error = store.error {
                Text("未连接")
                    .font(.system(size: 8))
                    .foregroundStyle(TokTheme.orange)
                    .lineLimit(1)
                    .help(error)
            } else if let updated = store.lastUpdated {
                Text("更新 \(TokFormat.time(updated))")
                    .font(.system(size: 8))
                    .foregroundStyle(.tertiary)
            }

            Button(action: onQuit) {
                Label("退出", systemImage: "power")
                    .font(.system(size: 8.5, weight: .medium))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 4)
                    .background(Capsule().fill(TokTheme.red.opacity(0.12)))
                    .overlay(Capsule().stroke(TokTheme.red.opacity(0.18), lineWidth: 0.5))
                    .foregroundStyle(TokTheme.red.opacity(0.92))
            }
            .buttonStyle(.plain)
            .help("退出 TokCat")
            .accessibilityLabel("退出 TokCat")
        }
    }
}

private struct NotchStat: View {
    let label: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(label)
                .font(.system(size: 7.5))
                .foregroundStyle(.secondary)
            Text(value)
                .font(.system(size: 9.5, weight: .semibold))
                .monospacedDigit()
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct NotchIconButton: View {
    let systemName: String
    let help: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: systemName)
                .font(.system(size: 9.5, weight: .semibold))
                .frame(width: 22, height: 22)
                .background(Circle().fill(Color.primary.opacity(0.055)))
                .overlay(Circle().stroke(Color.primary.opacity(0.06), lineWidth: 0.5))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(.secondary)
        .help(help)
    }
}
