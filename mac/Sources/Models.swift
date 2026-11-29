import Foundation

// MARK: - Glance payload

struct GlanceResponse: Codable {
    let ranges: [String: RangeGlance]
    let days14: Timeseries
    let heatmap: Heatmap
    let lastIndex: Double?
    let now: Double?
}

struct RangeGlance: Codable {
    let range: RangeMeta
    let summary: UsageSummary
    let previous: UsageSummary?
    let sources: [BreakdownRow]
    let models: [BreakdownRow]
}

struct RangeMeta: Codable {
    let key: String
    let label: String
    let granularity: String?
}

struct UsageSummary: Codable {
    let totalTokens: Int
    let inputTokens: Int
    let outputTokens: Int
    let cacheReadTokens: Int
    let cacheWriteTokens: Int
    let sessions: Int
    let events: Int
    let activeDays: Int
    let cacheHitRate: Double
    let cost: Double
    let costCoverage: Double
}

struct Timeseries: Codable {
    let granularity: String
    let buckets: [Bucket]
}

struct Bucket: Codable, Identifiable {
    let key: String
    let label: String
    let fullLabel: String
    let totalTokens: Int
    let cost: Double
    let costCoverage: Double?
    var id: String { key }
}

struct Heatmap: Codable {
    let weeks: Int
    let gridStart: String
    let gridEnd: String
    let today: String
    let days: [String: HeatmapDay]
    let totalTokens: Int
    let activeDays: Int
    let averageActive: Double
    let longestStreak: Int
    let maxDay: HeatmapMaxDay?
}

struct HeatmapDay: Codable {
    let totalTokens: Int
    let inputTokens: Int
    let outputTokens: Int
    let cacheReadTokens: Int
    let cacheWriteTokens: Int
    let sessions: Int
    let events: Int
    let cost: Double
    let costCoverage: Double
}

struct HeatmapMaxDay: Codable {
    let date: String
    let tokens: Int
}

struct BreakdownRow: Codable, Identifiable {
    let key: String
    let label: String
    let totalTokens: Int
    let share: Double
    let shareLabel: String
    let cost: Double
    let color: String?
    var id: String { key }
}

enum GlanceDecoding {
    static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }()
}

// MARK: - Formatting

enum TokFormat {
    static let exactFormatter: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.groupingSeparator = ","
        formatter.maximumFractionDigits = 0
        return formatter
    }()

    static let shortDateFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.dateFormat = "M/d"
        return formatter
    }()

    static let timeFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.dateFormat = "HH:mm"
        return formatter
    }()

    static let isoDayFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter
    }()

    static func exact(_ value: Int) -> String {
        exactFormatter.string(from: NSNumber(value: value)) ?? String(value)
    }

    static func compact(_ value: Double) -> String {
        let absolute = abs(value)
        if absolute >= 1_000_000_000 {
            return trim(value / 1_000_000_000) + "B"
        }
        if absolute >= 1_000_000 {
            return trim(value / 1_000_000) + "M"
        }
        if absolute >= 1_000 {
            return trim(value / 1_000) + "K"
        }
        return String(format: "%.0f", value)
    }

    static func compact(_ value: Int) -> String {
        compact(Double(value))
    }

    private static func trim(_ value: Double) -> String {
        let absolute = abs(value)
        let digits = absolute >= 100 ? 0 : (absolute >= 10 ? 1 : 2)
        var text = String(format: "%.\(digits)f", value)
        while text.contains(".") && (text.hasSuffix("0") || text.hasSuffix(".")) {
            text.removeLast()
        }
        return text
    }

    static func usd(_ value: Double, symbol: String = "$") -> String {
        if value == 0 { return symbol + "0" }
        if abs(value) < 0.01 { return symbol + String(format: "%.4f", value) }
        if abs(value) < 1 { return symbol + String(format: "%.3f", value) }
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.minimumFractionDigits = 2
        formatter.maximumFractionDigits = 2
        let text = formatter.string(from: NSNumber(value: value)) ?? String(format: "%.2f", value)
        return symbol + text
    }

    static func pct(_ value: Double) -> String {
        if value > 0 && value < 0.001 { return "<0.1%" }
        return String(format: "%.1f%%", value * 100)
    }

    static func costLabel(_ summary: UsageSummary?) -> String {
        if let summary = summary {
            let prefix = summary.costCoverage < 0.999 ? "≈" : ""
            return prefix + usd(summary.cost)
        }
        return "—"
    }

    static func delta(previous: UsageSummary?, current: Int) -> String {
        guard let previous else { return "—" }
        let before = previous.totalTokens
        if before == 0 && current == 0 { return "与上一周期持平" }
        if before == 0 { return "本周期新增用量" }
        let ratio = Double(current - before) / Double(before)
        let arrow = ratio >= 0 ? "↑" : "↓"
        let value = abs(ratio) >= 9.995
            ? ">999%"
            : String(format: "%.1f%%", abs(ratio) * 100)
        return "\(arrow) \(value) 较上一周期"
    }

    static func date(_ iso: String) -> Date? {
        isoDayFormatter.date(from: iso)
    }

    static func heatmapDateLabel(_ iso: String) -> String {
        guard let date = date(iso) else { return iso }
        let weekday = Calendar.current.component(.weekday, from: date)
        let names = ["日", "一", "二", "三", "四", "五", "六"]
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.dateFormat = "yyyy年M月d日"
        return formatter.string(from: date) + " 周" + names[(weekday - 1) % 7]
    }

    static func shortDate(_ iso: String) -> String {
        guard let date = date(iso) else { return iso }
        return shortDateFormatter.string(from: date)
    }

    static func time(_ date: Date?) -> String {
        guard let date else { return "" }
        return timeFormatter.string(from: date)
    }

    static func dayKey(_ date: Date) -> String {
        isoDayFormatter.string(from: date)
    }

    static func addDays(_ date: Date, _ days: Int) -> Date {
        Calendar.current.date(byAdding: .day, value: days, to: date) ?? date
    }

    static func heatLevel(value: Int, thresholds: [Int]) -> Int {
        guard value > 0 else { return 0 }
        var level = 1
        for threshold in thresholds where value > threshold {
            level += 1
        }
        return min(5, level)
    }
}
