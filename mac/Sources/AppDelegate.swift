import AppKit
import Combine

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var settings: AppSettings!
    private var backend: BackendController!
    private var store: GlanceStore!
    private var menuBar: MenuBarController!
    private var notch: NotchController!
    private var dashboard: DashboardWindowController!
    private var settingsWindow: SettingsWindowController!
    private var cancellables = Set<AnyCancellable>()

    func applicationDidFinishLaunching(_ notification: Notification) {
        settings = AppSettings()
        backend = BackendController()
        store = GlanceStore(backend: backend, settings: settings)
        dashboard = DashboardWindowController()
        settingsWindow = SettingsWindowController()
        notch = NotchController(store: store)

        menuBar = MenuBarController(settings: settings, store: store)
        menuBar.onOpenDashboard = { [weak self] in
            self?.openDashboard()
        }
        menuBar.onOpenBrowser = { [weak self] in
            self?.openInBrowser()
        }
        menuBar.onOpenSettings = { [weak self] in
            self?.openSettings()
        }
        menuBar.onPopoverWillOpen = { [weak self] in
            self?.notch.collapse()
        }

        notch.onExpand = { [weak self] in
            self?.menuBar.closePopover()
        }
        notch.onOpenDashboard = { [weak self] in
            self?.openDashboard()
        }
        notch.onQuit = { [weak self] in
            self?.quitFromNotch()
        }
        notch.setEnabled(settings.notchEnabled)

        settings.$notchEnabled
            .receive(on: RunLoop.main)
            .sink { [weak self] enabled in
                self?.notch.setEnabled(enabled)
            }
            .store(in: &cancellables)

        Task { @MainActor in
            await backend.start(
                projectRoot: settings.projectRoot,
                preferredPort: settings.preferredPort
            )
            store.start()
            await store.refresh(triggerIndex: true)
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        store?.stop()
        backend?.stop()
        notch?.setEnabled(false)
        dashboard?.close()
        settingsWindow?.close()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool {
        true
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls {
            switch url.host ?? url.path.replacingOccurrences(of: "/", with: "") {
            case "popover":
                menuBar.showPopover()
            case "notch":
                notch.expand()
            case "dashboard":
                openDashboard()
            case "settings":
                openSettings()
            case "refresh":
                Task { await store.refresh(triggerIndex: true) }
            default:
                break
            }
        }
    }

    private func openDashboard() {
        guard let baseURL = backend.baseURL else {
            showDisconnectedAlert()
            return
        }
        notch.collapse()
        menuBar.closePopover()
        switch settings.dashboardOpenMode {
        case .window:
            dashboard.show(url: baseURL)
        case .browser:
            NSWorkspace.shared.open(baseURL)
        }
    }

    private func openInBrowser() {
        guard let baseURL = backend.baseURL else {
            showDisconnectedAlert()
            return
        }
        notch.collapse()
        menuBar.closePopover()
        NSWorkspace.shared.open(baseURL)
    }

    private func openSettings() {
        notch.collapse()
        menuBar.closePopover()
        settingsWindow.show(
            settings: settings,
            backend: backend,
            store: store,
            onRestart: { [weak self] in
                self?.restartBackend()
            },
            onOpenDashboard: { [weak self] in
                self?.openDashboard()
            }
        )
    }

    private func quitFromNotch() {
        notch.setEnabled(false)
        menuBar.closePopover()
        NSApp.terminate(nil)
    }

    private func restartBackend() {
        Task { @MainActor in
            await backend.restart(
                projectRoot: settings.projectRoot,
                preferredPort: settings.preferredPort
            )
            await store.refresh(triggerIndex: true)
        }
    }

    private func showDisconnectedAlert() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "TokCat 服务未连接"
        alert.informativeText = "请检查 TokCat 项目目录，或稍候在设置中重新连接。"
        alert.addButton(withTitle: "打开设置")
        alert.addButton(withTitle: "取消")
        if alert.runModal() == .alertFirstButtonReturn {
            openSettings()
        }
    }
}
