import AppKit
import SwiftUI
import Combine

@MainActor
final class MenuBarController: NSObject {
    var onOpenDashboard: (() -> Void)?
    var onOpenBrowser: (() -> Void)?
    var onOpenSettings: (() -> Void)?
    var onPopoverWillOpen: (() -> Void)?

    private let settings: AppSettings
    private let store: GlanceStore
    private var statusItem: NSStatusItem!
    private var popover: NSPopover!
    private var cancellables = Set<AnyCancellable>()

    init(settings: AppSettings, store: GlanceStore) {
        self.settings = settings
        self.store = store
        super.init()
        setup()
        store.onDataChanged = { [weak self] in
            self?.updateStatusItem()
        }
        settings.$menuBarMode
            .sink { [weak self] _ in
                self?.updateStatusItem()
            }
            .store(in: &cancellables)
        updateStatusItem()
    }

    var isPopoverShown: Bool {
        popover?.isShown ?? false
    }

    func closePopover() {
        if popover?.isShown == true {
            popover.performClose(nil)
        }
    }

    func showPopover() {
        guard let popover, let button = statusItem?.button else { return }
        guard !popover.isShown else { return }
        onPopoverWillOpen?()
        NSApp.activate(ignoringOtherApps: true)
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        Task { await store.refresh() }
    }

    func updateStatusItem() {
        guard let button = statusItem?.button else { return }
        let icon = NSImage(systemSymbolName: "cat.fill", accessibilityDescription: "TokCat")
            ?? NSImage(systemSymbolName: "pawprint.fill", accessibilityDescription: "TokCat")
        icon?.isTemplate = true
        button.image = icon
        button.imagePosition = .imageLeading
        button.imageScaling = .scaleProportionallyDown
        button.font = NSFont.monospacedDigitSystemFont(ofSize: 11, weight: .medium)

        var title = ""
        if let data = store.data {
            switch settings.menuBarMode {
            case .todayTokens:
                title = TokFormat.compact(data.ranges["today"]?.summary.totalTokens ?? 0)
            case .weekTokens:
                title = TokFormat.compact(data.ranges["week"]?.summary.totalTokens ?? 0)
            case .todayCost:
                title = TokFormat.usd(data.ranges["today"]?.summary.cost ?? 0)
            case .iconOnly:
                title = ""
            }
        } else {
            title = settings.menuBarMode == .iconOnly ? "" : "—"
        }

        button.title = title.isEmpty ? "" : " " + title
        let today = store.data?.ranges["today"]?.summary
        let week = store.data?.ranges["week"]?.summary
        button.toolTip = [
            "TokCat · 本地 AI 编程用量",
            today.map { "今日 \(TokFormat.exact($0.totalTokens)) Token" } ?? "今日 —",
            week.map { "本周 \(TokFormat.exact($0.totalTokens)) Token" } ?? "本周 —",
            store.error == nil ? "点击查看详情" : (store.error ?? ""),
        ].joined(separator: "\n")
        statusItem.length = NSStatusItem.variableLength
    }

    private func setup() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.autosaveName = "com.tokcat.statusitem"
        if let button = statusItem.button {
            button.target = self
            button.action = #selector(statusClicked)
            button.sendAction(on: [.leftMouseUp, .rightMouseUp])
            button.toolTip = "TokCat"
        }

        let view = CompactDashboardView(
            store: store,
            settings: settings,
            presentation: .popover,
            onOpenDashboard: { [weak self] in
                self?.onOpenDashboard?()
            },
            onOpenSettings: { [weak self] in
                self?.onOpenSettings?()
            }
        )
        let controller = NSHostingController(rootView: view)
        popover = NSPopover()
        popover.behavior = .transient
        popover.animates = true
        popover.contentSize = NSSize(width: 400, height: 620)
        popover.contentViewController = controller
    }

    @objc private func statusClicked() {
        let event = NSApp.currentEvent
        if event?.type == .rightMouseUp || event?.modifierFlags.contains(.control) == true {
            showContextMenu()
        } else {
            togglePopover()
        }
    }

    private func togglePopover() {
        if popover.isShown {
            popover.performClose(nil)
        } else {
            showPopover()
        }
    }

    private func showContextMenu() {
        guard let button = statusItem.button else { return }
        NSApp.activate(ignoringOtherApps: true)
        buildMenu().popUp(
            positioning: nil,
            at: NSPoint(x: 0, y: button.bounds.height + 4),
            in: button
        )
    }

    private func buildMenu() -> NSMenu {
        let menu = NSMenu()
        let dashboard = NSMenuItem(
            title: "打开 TokCat 仪表盘",
            action: #selector(openDashboardAction),
            keyEquivalent: "o"
        )
        dashboard.target = self
        menu.addItem(dashboard)

        let browser = NSMenuItem(
            title: "在浏览器打开",
            action: #selector(openBrowserAction),
            keyEquivalent: ""
        )
        browser.target = self
        menu.addItem(browser)

        let refresh = NSMenuItem(
            title: "刷新用量",
            action: #selector(refreshAction),
            keyEquivalent: "r"
        )
        refresh.target = self
        menu.addItem(refresh)

        menu.addItem(.separator())

        let notch = NSMenuItem(
            title: "显示刘海 HUD",
            action: #selector(toggleNotchAction),
            keyEquivalent: ""
        )
        notch.target = self
        notch.state = settings.notchEnabled ? .on : .off
        menu.addItem(notch)

        let labelMenu = NSMenu()
        for mode in MenuBarMode.allCases {
            let item = NSMenuItem(
                title: mode.label,
                action: #selector(setMenuBarMode(_:)),
                keyEquivalent: ""
            )
            item.target = self
            item.representedObject = mode.rawValue
            item.state = settings.menuBarMode == mode ? .on : .off
            labelMenu.addItem(item)
        }
        let labelItem = NSMenuItem(title: "菜单栏显示", action: nil, keyEquivalent: "")
        labelItem.submenu = labelMenu
        menu.addItem(labelItem)

        menu.addItem(.separator())

        let settingsItem = NSMenuItem(
            title: "设置…",
            action: #selector(openSettingsAction),
            keyEquivalent: ","
        )
        settingsItem.target = self
        menu.addItem(settingsItem)

        let quit = NSMenuItem(
            title: "退出 TokCat",
            action: #selector(quitAction),
            keyEquivalent: "q"
        )
        quit.target = self
        menu.addItem(quit)

        return menu
    }

    @objc private func openDashboardAction() {
        onOpenDashboard?()
    }

    @objc private func openBrowserAction() {
        onOpenBrowser?()
    }

    @objc private func refreshAction() {
        Task { await store.refresh(triggerIndex: true) }
    }

    @objc private func toggleNotchAction() {
        settings.notchEnabled.toggle()
    }

    @objc private func setMenuBarMode(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String,
              let mode = MenuBarMode(rawValue: raw) else { return }
        settings.menuBarMode = mode
        updateStatusItem()
    }

    @objc private func openSettingsAction() {
        onOpenSettings?()
    }

    @objc private func quitAction() {
        NSApplication.shared.terminate(nil)
    }
}
