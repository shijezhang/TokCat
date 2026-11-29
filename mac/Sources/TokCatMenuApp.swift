import AppKit

@main
struct TokCatMenuApp {
    @MainActor
    static func main() {
        let app = NSApplication.shared
        if PreviewRenderer.renderIfRequested() {
            return
        }
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        app.run()
    }
}
