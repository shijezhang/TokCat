import SwiftUI

struct StatCell: View {
    let label: String
    let value: String
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .font(.system(size: 9))
                .foregroundStyle(.secondary)
            Text(value)
                .font(.system(size: 11, weight: .semibold))
                .monospacedDigit()
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct DeltaBadge: View {
    let previous: UsageSummary?
    let current: Int
    var body: some View {
        Text(TokFormat.delta(previous: previous, current: current))
            .font(.system(size: 9.5, weight: .medium))
            .foregroundStyle(.secondary)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(Capsule().fill(Color.primary.opacity(0.055)))
            .overlay(Capsule().stroke(Color.primary.opacity(0.06), lineWidth: 0.5))
    }
}

struct MiniBarChart: View {
    let buckets: [Bucket]
    var color: Color = TokTheme.blue
    var chartHeight: CGFloat = 50

    var body: some View {
        VStack(spacing: 4) {
            Canvas { context, size in
                let values = buckets.map { max(0, $0.totalTokens) }
                guard !values.isEmpty else { return }
                let maxValue = max(values.max() ?? 1, 1)
                let count = values.count
                let gap = min(4, max(2, size.width / CGFloat(max(count, 1)) * 0.22))
                let barWidth = max(2, (size.width - gap * CGFloat(count - 1)) / CGFloat(count))
                let totalWidth = barWidth * CGFloat(count) + gap * CGFloat(count - 1)
                let startX = (size.width - totalWidth) / 2

                var baseline = Path()
                baseline.move(to: CGPoint(x: 0, y: size.height - 0.5))
                baseline.addLine(to: CGPoint(x: size.width, y: size.height - 0.5))
                context.stroke(baseline, with: .color(Color.primary.opacity(0.08)), lineWidth: 1)

                for (index, value) in values.enumerated() {
                    guard value > 0 else { continue }
                    let ratio = Double(value) / Double(maxValue)
                    let height = max(2, CGFloat(ratio) * (size.height - 4))
                    let rect = CGRect(
                        x: startX + CGFloat(index) * (barWidth + gap),
                        y: size.height - height,
                        width: barWidth,
                        height: height
                    )
                    let path = Path(roundedRect: rect, cornerRadius: min(3, barWidth / 2))
                    context.fill(
                        path,
                        with: .linearGradient(
                            Gradient(colors: [color.opacity(0.55), color]),
                            startPoint: CGPoint(x: rect.midX, y: rect.minY),
                            endPoint: CGPoint(x: rect.midX, y: rect.maxY)
                        )
                    )
                }
            }
            .frame(height: chartHeight)

            HStack {
                Text(buckets.first?.label ?? "")
                    .font(.system(size: 9))
                    .foregroundStyle(.tertiary)
                Spacer()
                Text(buckets.last?.label ?? "")
                    .font(.system(size: 9))
                    .foregroundStyle(.tertiary)
            }
        }
    }
}

struct MiniHeatmap: View {
    let heatmap: Heatmap?
    var cellSize: CGFloat = 15
    var gap: CGFloat = 2
    var showLegend: Bool = true
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        if let heatmap, heatmap.weeks > 0, let start = TokFormat.date(heatmap.gridStart) {
            let thresholds = heatThresholds(heatmap.days.values.map { $0.totalTokens })
            VStack(spacing: 6) {
                HStack(spacing: gap) {
                    ForEach(0..<heatmap.weeks, id: \.self) { week in
                        VStack(spacing: gap) {
                            ForEach(0..<7, id: \.self) { day in
                                let date = TokFormat.addDays(start, week * 7 + day)
                                let key = TokFormat.dayKey(date)
                                let info = heatmap.days[key]
                                let total = info?.totalTokens ?? 0
                                let level = TokFormat.heatLevel(value: total, thresholds: thresholds)
                                let isFuture = date > Date()
                                RoundedRectangle(cornerRadius: 2, style: .continuous)
                                    .fill(TokTheme.heat(level: level, scheme: colorScheme))
                                    .frame(width: cellSize, height: cellSize)
                                    .overlay {
                                        if key == heatmap.today {
                                            RoundedRectangle(cornerRadius: 2)
                                                .stroke(TokTheme.blue, lineWidth: 1)
                                        }
                                    }
                                    .opacity(isFuture ? 0.18 : 1)
                                    .help(
                                        info == nil
                                            ? "\(TokFormat.heatmapDateLabel(key)) · 无用量"
                                            : "\(TokFormat.heatmapDateLabel(key)) · \(TokFormat.compact(total)) Token"
                                    )
                            }
                        }
                    }
                }
                .frame(maxWidth: .infinity)

                if showLegend {
                    HStack(spacing: 4) {
                        Text("少")
                            .font(.system(size: 9))
                            .foregroundStyle(.tertiary)
                        ForEach(1...5, id: \.self) { level in
                            RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                                .fill(TokTheme.heat(level: level, scheme: colorScheme))
                                .frame(width: 8, height: 8)
                        }
                        Text("多")
                            .font(.system(size: 9))
                            .foregroundStyle(.tertiary)
                        Spacer()
                    }
                }
            }
        } else {
            Text("暂无热力图数据")
                .font(.system(size: 10))
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, minHeight: 58)
        }
    }

    private func heatThresholds(_ values: [Int]) -> [Int] {
        let sorted = values.filter { $0 > 0 }.sorted()
        guard let first = sorted.first, let last = sorted.last, first != last else {
            return []
        }
        return [0.2, 0.4, 0.6, 0.8].map {
            sorted[min(sorted.count - 1, Int(Double(sorted.count - 1) * $0))]
        }
    }
}

struct BreakdownColumn: View {
    let title: String
    let rows: [BreakdownRow]
    let color: (BreakdownRow) -> Color

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(title)
                .font(.system(size: 9.5, weight: .semibold))
                .foregroundStyle(.secondary)

            if rows.isEmpty {
                Text("暂无")
                    .font(.system(size: 10))
                    .foregroundStyle(.tertiary)
                    .frame(height: 48, alignment: .top)
            } else {
                ForEach(rows.prefix(3)) { row in
                    VStack(spacing: 4) {
                        HStack(spacing: 4) {
                            Circle()
                                .fill(color(row))
                                .frame(width: 5, height: 5)
                            Text(row.label)
                                .font(.system(size: 9.5))
                                .lineLimit(1)
                                .truncationMode(.middle)
                            Spacer(minLength: 4)
                            Text(TokFormat.compact(row.totalTokens))
                                .font(.system(size: 9.5, weight: .medium))
                                .monospacedDigit()
                                .foregroundStyle(.secondary)
                        }
                        GeometryReader { geometry in
                            ZStack(alignment: .leading) {
                                Capsule()
                                    .fill(Color.primary.opacity(0.06))
                                Capsule()
                                    .fill(color(row))
                                    .frame(
                                        width: max(
                                            2,
                                            geometry.size.width * CGFloat(max(0, min(1, row.share)))
                                        )
                                    )
                            }
                        }
                        .frame(height: 3)
                    }
                }
            }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct GlassIconButton: View {
    let systemName: String
    let help: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: systemName)
                .font(.system(size: 11, weight: .semibold))
                .frame(width: 26, height: 26)
                .background(Circle().fill(Color.primary.opacity(0.055)))
                .overlay(Circle().stroke(Color.primary.opacity(0.06), lineWidth: 0.5))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(.secondary)
        .help(help)
    }
}

struct GlassButtonStyle: ButtonStyle {
    var prominent = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 11.5, weight: .semibold))
            .padding(.horizontal, 13)
            .padding(.vertical, 7)
            .background(
                Capsule().fill(
                    prominent ? TokTheme.blue : Color.primary.opacity(0.065)
                )
            )
            .foregroundStyle(prominent ? Color.white : Color.primary)
            .overlay(
                Capsule().stroke(
                    Color.white.opacity(prominent ? 0.20 : 0.06),
                    lineWidth: 0.5
                )
            )
            .opacity(configuration.isPressed ? 0.82 : 1)
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
    }
}
