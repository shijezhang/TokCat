import AppKit
import SwiftUI

enum PreviewRenderer {
    @MainActor
    static func renderIfRequested() -> Bool {
        let arguments = CommandLine.arguments
        guard let flagIndex = arguments.firstIndex(of: "--render-preview") else {
            return false
        }
        guard arguments.count > flagIndex + 2 else {
            fputs("用法: TokCatMenu --render-preview <glance.json> <out.png> [popover|popover-dark|notch|notch-dark|notch-compact|notch-compact-dark]\n", stderr)
            return true
        }
        let inputPath = arguments[flagIndex + 1]
        let outputPath = arguments[flagIndex + 2]
        let style = arguments.count > flagIndex + 3 ? arguments[flagIndex + 3] : "popover"

        do {
            let raw = try Data(contentsOf: URL(fileURLWithPath: inputPath))
            let glance = try GlanceDecoding.decoder.decode(GlanceResponse.self, from: raw)
            let settings = AppSettings()
            let backend = BackendController()
            let store = GlanceStore(backend: backend, settings: settings)
            store.setPreviewData(glance)
            let isNotch = style.contains("notch")
            let isCompact = style.contains("compact")
            let isDark = style.contains("dark")
            let inner: AnyView
            if isNotch {
                let notchPresentation = NotchPresentation()
                notchPresentation.expanded = !isCompact
                let detail = NotchDetailView(
                    store: store,
                    presentation: notchPresentation,
                    onOpenDashboard: {},
                    onClose: {},
                    onQuit: {}
                )
                .clipShape(
                    UnevenRoundedRectangle(
                        topLeadingRadius: 0,
                        bottomLeadingRadius: NotchDetailView.cornerRadius,
                        bottomTrailingRadius: NotchDetailView.cornerRadius,
                        topTrailingRadius: 0,
                        style: .continuous
                    )
                )
                if isCompact {
                    inner = AnyView(
                        detail
                            .frame(
                                width: NotchDetailView.width,
                                height: NotchDetailView.compactHeight,
                                alignment: .top
                            )
                            .clipped()
                            .clipShape(
                                UnevenRoundedRectangle(
                                    topLeadingRadius: 0,
                                    bottomLeadingRadius: NotchDetailView.cornerRadius,
                                    bottomTrailingRadius: NotchDetailView.cornerRadius,
                                    topTrailingRadius: 0,
                                    style: .continuous
                                )
                            )
                            .shadow(color: Color.black.opacity(isDark ? 0.5 : 0.28), radius: 18, y: 8)
                            .padding(24)
                    )
                } else {
                    inner = AnyView(
                        detail
                            .shadow(color: Color.black.opacity(isDark ? 0.5 : 0.28), radius: 24, y: 12)
                            .padding(24)
                    )
                }
            } else {
                inner = AnyView(
                    CompactDashboardView(
                        store: store,
                        settings: settings,
                        presentation: .popover,
                        previewMode: true
                    )
                    .environment(\.colorScheme, isDark ? .dark : .light)
                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .shadow(color: Color.black.opacity(isDark ? 0.5 : 0.28), radius: 26, y: 12)
                    .padding(24)
                )
            }

            let canvasWidth = isNotch ? NotchDetailView.width + 48 : 448
            let canvasHeight = isNotch
                ? (isCompact ? NotchDetailView.compactHeight : NotchDetailView.expandedHeight) + 48
                : 748
            let canvas = ZStack {
                LinearGradient(
                    colors: isDark
                        ? [Color(red: 0.04, green: 0.05, blue: 0.07), Color(red: 0.12, green: 0.14, blue: 0.18)]
                        : [Color(red: 0.84, green: 0.90, blue: 0.98), Color(red: 0.95, green: 0.97, blue: 0.99)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
                inner
            }
            .frame(width: canvasWidth, height: canvasHeight)

            let renderer = ImageRenderer(content: canvas)
            renderer.scale = 2
            renderer.isOpaque = true
            guard let image = renderer.nsImage,
                  let tiff = image.tiffRepresentation,
                  let representation = NSBitmapImageRep(data: tiff),
                  let png = representation.representation(using: .png, properties: [:]) else {
                fputs("无法生成预览图\n", stderr)
                return true
            }
            try png.write(to: URL(fileURLWithPath: outputPath))
            print("Preview: \(outputPath)")
            return true
        } catch {
            fputs("预览失败: \(error)\n", stderr)
            return true
        }
    }
}
