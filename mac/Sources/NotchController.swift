import AppKit
import SwiftUI
import QuartzCore

@MainActor
final class NotchController: NSObject {
    var onExpand: (() -> Void)?
    var onOpenDashboard: (() -> Void)?
    var onQuit: (() -> Void)?

    private let store: GlanceStore
    private let presentation = NotchPresentation()
    private var panelWindow: NotchDetailPanel?
    private var geometry: NotchGeometry?
    private var enabled = false
    private var expanded = false
    private var hovering = false
    private var collapseTimer: Timer?

    private struct NotchGeometry {
        let compactRect: NSRect
        let expandedRect: NSRect
        let cameraWidth: CGFloat
    }

    init(store: GlanceStore) {
        self.store = store
        super.init()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(screenParametersChanged),
            name: NSApplication.didChangeScreenParametersNotification,
            object: nil
        )
        setupWindow()
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
        collapseTimer?.invalidate()
    }

    func setEnabled(_ value: Bool) {
        enabled = value
        guard let panelWindow else { return }
        if value {
            rebuild()
        } else {
            collapse(animated: false)
            panelWindow.orderOut(nil)
        }
    }

    func expand() {
        guard enabled, let geometry = geometry ?? findGeometry() else { return }
        guard !expanded else { return }
        self.geometry = geometry
        expanded = true
        cancelCollapse()
        presentation.expanded = true
        onExpand?()

        guard let panelWindow else { return }
        panelWindow.setFrame(geometry.compactRect, display: false)
        panelWindow.orderFrontRegardless()
        NSAnimationContext.runAnimationGroup { context in
            context.duration = 0.34
            context.timingFunction = CAMediaTimingFunction(
                controlPoints: 0.18, 1.28, 0.32, 1.0
            )
            panelWindow.animator().setFrame(geometry.expandedRect, display: true)
        }
    }

    func collapse(animated: Bool = true) {
        guard expanded, let geometry, let panelWindow else { return }
        expanded = false
        cancelCollapse()
        presentation.expanded = false

        if animated {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.26
                context.timingFunction = CAMediaTimingFunction(
                    controlPoints: 0.4, 0.0, 0.2, 1.0
                )
                panelWindow.animator().setFrame(geometry.compactRect, display: true)
            } completionHandler: {
                Task { @MainActor in
                    if !self.expanded {
                        panelWindow.setFrame(geometry.compactRect, display: false)
                    }
                }
            }
        } else {
            panelWindow.setFrame(geometry.compactRect, display: false)
        }
    }

    @objc private func screenParametersChanged() {
        if enabled {
            rebuild()
        } else {
            geometry = nil
            expanded = false
            presentation.expanded = false
            panelWindow?.orderOut(nil)
        }
    }

    private func setupWindow() {
        let panel = NotchDetailPanel(
            contentRect: .zero,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        panel.isFloatingPanel = true
        panel.level = .statusBar
        panel.collectionBehavior = [
            .canJoinAllSpaces,
            .fullScreenAuxiliary,
            .stationary,
            .ignoresCycle,
        ]
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = false
        panel.hidesOnDeactivate = false
        panel.isMovable = false
        panel.isMovableByWindowBackground = false
        panel.animationBehavior = .none
        panel.becomesKeyOnlyIfNeeded = true
        panel.ignoresMouseEvents = false

        let view = NotchDetailView(
            store: store,
            presentation: presentation,
            onOpenDashboard: { [weak self] in
                self?.onOpenDashboard?()
            },
            onClose: { [weak self] in
                self?.collapse()
            },
            onQuit: { [weak self] in
                self?.onQuit?()
            }
        )
        .onHover { [weak self] hovering in
            self?.hoverChanged(hovering)
        }

        let host = NSHostingView(rootView: view)
        host.translatesAutoresizingMaskIntoConstraints = false

        let container = NSView()
        container.wantsLayer = true
        container.layer?.backgroundColor = NSColor.black.cgColor
        container.layer?.cornerRadius = NotchDetailView.cornerRadius
        container.layer?.cornerCurve = .continuous
        container.layer?.maskedCorners = [.layerMinXMaxYCorner, .layerMaxXMaxYCorner]
        container.layer?.masksToBounds = true
        container.addSubview(host)
        NSLayoutConstraint.activate([
            host.centerXAnchor.constraint(equalTo: container.centerXAnchor),
            host.topAnchor.constraint(equalTo: container.topAnchor),
            host.widthAnchor.constraint(equalToConstant: NotchDetailView.width),
            host.heightAnchor.constraint(equalToConstant: NotchDetailView.expandedHeight),
        ])
        panel.contentView = container
        panel.orderOut(nil)
        panelWindow = panel
    }

    private func hoverChanged(_ hovering: Bool) {
        self.hovering = hovering
        if hovering {
            cancelCollapse()
            if !expanded {
                expand()
            }
        } else if expanded {
            scheduleCollapse()
        }
    }

    private func cancelCollapse() {
        collapseTimer?.invalidate()
        collapseTimer = nil
    }

    private func scheduleCollapse() {
        guard expanded else { return }
        cancelCollapse()
        let timer = Timer(timeInterval: 0.55, repeats: false) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                if self.expanded && !self.hovering {
                    self.collapse()
                }
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        collapseTimer = timer
    }

    private func rebuild() {
        guard enabled, let geometry = findGeometry() else {
            self.geometry = nil
            expanded = false
            presentation.expanded = false
            panelWindow?.orderOut(nil)
            return
        }
        self.geometry = geometry
        presentation.cameraWidth = geometry.cameraWidth
        panelWindow?.setFrame(
            expanded ? geometry.expandedRect : geometry.compactRect,
            display: true
        )
        panelWindow?.orderFrontRegardless()
    }

    private func findGeometry() -> NotchGeometry? {
        for screen in NSScreen.screens {
            let insets = screen.safeAreaInsets
            guard insets.top > 0 else { continue }
            guard let left = screen.auxiliaryTopLeftArea,
                  let right = screen.auxiliaryTopRightArea else { continue }
            let notchWidth = right.minX - left.maxX
            guard notchWidth > 40 else { continue }
            guard screen.frame.height > NotchDetailView.expandedHeight + 20 else { continue }

            let notchMidX = left.maxX + notchWidth / 2
            let width = NotchDetailView.width
            let x = min(
                max(screen.frame.minX + 10, notchMidX - width / 2),
                screen.frame.maxX - width - 10
            )

            let compactRect = NSRect(
                x: x,
                y: screen.frame.maxY - NotchDetailView.compactHeight,
                width: width,
                height: NotchDetailView.compactHeight
            )
            let expandedRect = NSRect(
                x: x,
                y: screen.frame.maxY - NotchDetailView.expandedHeight,
                width: width,
                height: NotchDetailView.expandedHeight
            )

            return NotchGeometry(
                compactRect: compactRect,
                expandedRect: expandedRect,
                cameraWidth: notchWidth
            )
        }
        return nil
    }
}

private final class NotchDetailPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}
