import AppKit
import WebKit

@MainActor
final class DashboardWindowController: NSObject, NSWindowDelegate, NSToolbarDelegate, WKNavigationDelegate {
    private var window: NSWindow?
    private var webView: WKWebView?
    private var currentURL: URL?

    func show(url: URL) {
        currentURL = url
        if let window, let webView {
            if webView.url == nil || webView.url?.absoluteString != url.absoluteString {
                webView.load(URLRequest(url: url))
            }
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }

        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = self
        webView.translatesAutoresizingMaskIntoConstraints = false

        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "TokCat · 本地 AI 编程用量"
        window.minSize = NSSize(width: 900, height: 600)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.setFrameAutosaveName("TokCatDashboardWindow")
        window.toolbarStyle = .unified

        let toolbar = NSToolbar(identifier: "TokCatDashboardToolbar")
        toolbar.delegate = self
        toolbar.displayMode = .iconOnly
        toolbar.allowsUserCustomization = false
        window.toolbar = toolbar

        let container = NSView()
        container.addSubview(webView)
        NSLayoutConstraint.activate([
            webView.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            webView.topAnchor.constraint(equalTo: container.topAnchor),
            webView.bottomAnchor.constraint(equalTo: container.bottomAnchor),
        ])
        window.contentView = container
        window.center()

        self.window = window
        self.webView = webView
        webView.load(URLRequest(url: url))
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func close() {
        window?.close()
    }

    @objc private func reload() {
        webView?.reload()
    }

    @objc private func openInBrowser() {
        guard let currentURL else { return }
        NSWorkspace.shared.open(currentURL)
    }

    func windowWillClose(_ notification: Notification) {
        // Keep the web view/window alive so reopening is instant.
    }

    func toolbarAllowedItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] {
        [.tokcatReload, .tokcatBrowser, .flexibleSpace]
    }

    func toolbarDefaultItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] {
        [.tokcatReload, .flexibleSpace, .tokcatBrowser]
    }

    func toolbar(
        _ toolbar: NSToolbar,
        itemForItemIdentifier itemIdentifier: NSToolbarItem.Identifier,
        willBeInsertedIntoToolbar flag: Bool
    ) -> NSToolbarItem? {
        switch itemIdentifier {
        case .tokcatReload:
            let item = NSToolbarItem(itemIdentifier: itemIdentifier)
            item.label = "刷新"
            item.paletteLabel = "刷新"
            item.toolTip = "重新加载仪表盘"
            item.image = NSImage(systemSymbolName: "arrow.clockwise", accessibilityDescription: "刷新")
            item.target = self
            item.action = #selector(reload)
            return item
        case .tokcatBrowser:
            let item = NSToolbarItem(itemIdentifier: itemIdentifier)
            item.label = "浏览器"
            item.paletteLabel = "在浏览器打开"
            item.toolTip = "在默认浏览器打开"
            item.image = NSImage(systemSymbolName: "safari", accessibilityDescription: "浏览器")
            item.target = self
            item.action = #selector(openInBrowser)
            return item
        default:
            return nil
        }
    }
}

private extension NSToolbarItem.Identifier {
    static let tokcatReload = NSToolbarItem.Identifier("TokCat.Reload")
    static let tokcatBrowser = NSToolbarItem.Identifier("TokCat.Browser")
}
