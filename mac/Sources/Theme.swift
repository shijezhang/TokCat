import SwiftUI

enum TokTheme {
    static let blue = Color(red: 0.145, green: 0.490, blue: 0.878)
    static let blueLight = Color(red: 0.729, green: 0.835, blue: 0.973)
    static let orange = Color(red: 0.957, green: 0.447, blue: 0.188)
    static let aqua = Color(red: 0.000, green: 0.722, blue: 0.580)
    static let yellow = Color(red: 0.949, green: 0.651, blue: 0.000)
    static let magenta = Color(red: 0.933, green: 0.498, blue: 0.675)
    static let red = Color(red: 0.925, green: 0.275, blue: 0.278)

    static func source(_ key: String) -> Color {
        switch key {
        case "claude_code": return blue
        case "codex": return orange
        case "deepseek_harness": return aqua
        case "gemini_cli": return yellow
        case "copilot_cli": return magenta
        default: return red
        }
    }

    static func source(slot: String?) -> Color {
        switch slot {
        case "series-1": return blue
        case "series-2": return orange
        case "series-3": return aqua
        case "series-4": return yellow
        case "series-5": return magenta
        case "series-6": return Color(red: 0.0, green: 0.541, blue: 0.090)
        case "series-7": return Color(red: 0.416, green: 0.298, blue: 0.886)
        case "series-8": return red
        default: return blue
        }
    }

    static func heat(level: Int, scheme: ColorScheme) -> Color {
        let dark = scheme == .dark
        switch level {
        case 0:
            return dark ? Color.white.opacity(0.06) : Color.black.opacity(0.055)
        case 1:
            return dark ? Color(red: 0.090, green: 0.341, blue: 0.675) : Color(red: 0.714, green: 0.835, blue: 0.973)
        case 2:
            return dark ? Color(red: 0.137, green: 0.439, blue: 0.804) : Color(red: 0.518, green: 0.725, blue: 0.953)
        case 3:
            return dark ? Color(red: 0.200, green: 0.549, blue: 0.929) : Color(red: 0.318, green: 0.612, blue: 0.929)
        case 4:
            return dark ? Color(red: 0.416, green: 0.671, blue: 0.945) : Color(red: 0.145, green: 0.490, blue: 0.878)
        default:
            return dark ? Color(red: 0.616, green: 0.784, blue: 0.969) : Color(red: 0.106, green: 0.392, blue: 0.745)
        }
    }

    static let heatLevels = 5
}
