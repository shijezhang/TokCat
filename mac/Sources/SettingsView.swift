import SwiftUI
import AppKit

struct SettingsView: View {
    @ObservedObject var settings: AppSettings
    @ObservedObject var backend: BackendController
    @ObservedObject var store: GlanceStore

    let onRestart: () -> Void
    let onOpenDashboard: () -> Void
    let onClose: () -> Void

    @State private var projectRoot: String
    @State private var portText: String
    @State private var validationMessage: String?

    init(
        settings: AppSettings,
        backend: BackendController,
        store: GlanceStore,
        onRestart: @escaping () -> Void,
        onOpenDashboard: @escaping () -> Void,
        onClose: @escaping () -> Void
    ) {
        self.settings = settings
        self.backend = backend
        self.store = store
        self.onRestart = onRestart
        self.onOpenDashboard = onOpenDashboard
        self.onClose = onClose
        _projectRoot = State(initialValue: settings.projectRoot)
        _portText = State(initialValue: String(settings.preferredPort))
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                VStack(alignment: .leading, spacing: 1) {
                    Text("TokCat 设置")
                        .font(.system(size: 16, weight: .semibold))
                    Text("菜单栏、刘海与本地服务")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Button("完成", action: onClose)
                    .keyboardShortcut(.defaultAction)
            }
            .padding(.horizontal, 18)
            .padding(.top, 16)
            .padding(.bottom, 10)

            Divider()

            Form {
                Section("菜单栏") {
                    Picker("显示内容", selection: $settings.menuBarMode) {
                        ForEach(MenuBarMode.allCases) { mode in
                            Text(mode.label).tag(mode)
                        }
                    }
                    Picker("刷新间隔", selection: $settings.refreshMinutes) {
                        Text("1 分钟").tag(1)
                        Text("5 分钟").tag(5)
                        Text("10 分钟").tag(10)
                        Text("30 分钟").tag(30)
                    }
                    Picker("打开完整仪表盘", selection: $settings.dashboardOpenMode) {
                        ForEach(DashboardOpenMode.allCases) { mode in
                            Text(mode.label).tag(mode)
                        }
                    }
                }

                Section("刘海 HUD") {
                    Toggle("启用刘海 HUD", isOn: $settings.notchEnabled)
                    Text("仅在带刘海的内置屏显示；外接屏或关闭时自动回退到菜单栏。收起时只显示一条极窄的用量指示，悬停或点击展开。")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }

                Section("TokCat 服务") {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(backend.status.isRunning ? Color.green : Color.orange)
                            .frame(width: 6, height: 6)
                        Text(backend.statusText)
                            .font(.system(size: 11.5))
                            .lineLimit(2)
                        Spacer()
                        Button("打开日志") {
                            NSWorkspace.shared.open(URL(fileURLWithPath: backend.logPath))
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(TokTheme.blue)
                    }

                    TextField("项目目录", text: $projectRoot)
                        .textFieldStyle(.roundedBorder)
                    HStack {
                        Button("选择项目目录…") {
                            chooseProjectRoot()
                        }
                        Spacer()
                        Text("端口")
                            .foregroundStyle(.secondary)
                        TextField("8787", text: $portText)
                            .textFieldStyle(.roundedBorder)
                            .frame(width: 76)
                        Button("应用并重连") {
                            applyBackend()
                        }
                    }

                    if let validationMessage {
                        Text(validationMessage)
                            .font(.system(size: 10.5))
                            .foregroundStyle(TokTheme.orange)
                    }

                    Text("App 手动启动，不添加登录项。退出 App 时会停止由它启动的 Python 服务；复用已运行的服务则不会。")
                        .font(.system(size: 10.5))
                        .foregroundStyle(.tertiary)
                        .fixedSize(horizontal: false, vertical: true)
                }

                Section("完整仪表盘") {
                    HStack {
                        Text("菜单栏和刘海只显示摘要；完整趋势、热力图和会话明细仍在 Web 仪表盘中。")
                            .font(.system(size: 11))
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button("打开仪表盘", action: onOpenDashboard)
                            .buttonStyle(.borderedProminent)
                            .tint(TokTheme.blue)
                    }
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
        }
        .frame(width: 560, height: 620)
        .background(Color(nsColor: .windowBackgroundColor))
    }

    private func chooseProjectRoot() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.directoryURL = URL(fileURLWithPath: projectRoot)
        if panel.runModal() == .OK, let url = panel.url {
            projectRoot = url.path
        }
    }

    private func applyBackend() {
        guard let port = Int(portText), (1..<65536).contains(port) else {
            validationMessage = "端口必须是 1–65535 之间的数字。"
            return
        }
        let root = projectRoot.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !root.isEmpty else {
            validationMessage = "请选择 TokCat 项目目录。"
            return
        }
        validationMessage = nil
        settings.projectRoot = root
        settings.preferredPort = port
        onRestart()
    }
}
