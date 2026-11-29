import Foundation
import Combine

enum MenuBarMode: String, CaseIterable, Identifiable {
    case todayTokens
    case weekTokens
    case todayCost
    case iconOnly

    var id: String { rawValue }

    var label: String {
        switch self {
        case .todayTokens: return "图标 + 今日 Token"
        case .weekTokens: return "图标 + 本周 Token"
        case .todayCost: return "图标 + 今日费用"
        case .iconOnly: return "仅图标"
        }
    }
}

enum DashboardOpenMode: String, CaseIterable, Identifiable {
    case window
    case browser

    var id: String { rawValue }

    var label: String {
        switch self {
        case .window: return "内置窗口"
        case .browser: return "默认浏览器"
        }
    }
}

@MainActor
final class AppSettings: ObservableObject {
    private enum Keys {
        static let menuBarMode = "tokcat.menuBarMode"
        static let notchEnabled = "tokcat.notchEnabled"
        static let refreshMinutes = "tokcat.refreshMinutes"
        static let dashboardOpenMode = "tokcat.dashboardOpenMode"
        static let projectRoot = "tokcat.projectRoot"
        static let preferredPort = "tokcat.preferredPort"
    }

    @Published var menuBarMode: MenuBarMode {
        didSet { defaults.set(menuBarMode.rawValue, forKey: Keys.menuBarMode) }
    }

    @Published var notchEnabled: Bool {
        didSet { defaults.set(notchEnabled, forKey: Keys.notchEnabled) }
    }

    @Published var refreshMinutes: Int {
        didSet { defaults.set(refreshMinutes, forKey: Keys.refreshMinutes) }
    }

    @Published var dashboardOpenMode: DashboardOpenMode {
        didSet { defaults.set(dashboardOpenMode.rawValue, forKey: Keys.dashboardOpenMode) }
    }

    @Published var projectRoot: String {
        didSet { defaults.set(projectRoot, forKey: Keys.projectRoot) }
    }

    @Published var preferredPort: Int {
        didSet { defaults.set(preferredPort, forKey: Keys.preferredPort) }
    }

    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let bakedRoot = Bundle.main.object(forInfoDictionaryKey: "TokCatProjectRoot") as? String
        let fallbackRoot = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Workspace/Claude Code/TokCat")
            .path
        let storedMode = defaults.string(forKey: Keys.menuBarMode)
        let storedOpen = defaults.string(forKey: Keys.dashboardOpenMode)
        let storedRoot = defaults.string(forKey: Keys.projectRoot)
        let storedPort = defaults.integer(forKey: Keys.preferredPort)
        let storedRefresh = defaults.integer(forKey: Keys.refreshMinutes)

        menuBarMode = MenuBarMode(rawValue: storedMode ?? "") ?? .todayTokens
        notchEnabled = defaults.object(forKey: Keys.notchEnabled) as? Bool ?? true
        refreshMinutes = storedRefresh > 0 ? storedRefresh : 5
        dashboardOpenMode = DashboardOpenMode(rawValue: storedOpen ?? "") ?? .window
        projectRoot = (storedRoot?.isEmpty == false ? storedRoot : nil) ?? bakedRoot ?? fallbackRoot
        preferredPort = storedPort > 0 ? storedPort : 8787
    }

    var refreshInterval: TimeInterval {
        TimeInterval(max(1, refreshMinutes) * 60)
    }
}
