import Foundation
import Combine

@MainActor
final class BackendController: ObservableObject {
    enum Status: Equatable {
        case idle
        case starting
        case running(port: Int, external: Bool)
        case failed(String)

        var isRunning: Bool {
            if case .running = self { return true }
            return false
        }
    }

    @Published private(set) var status: Status = .idle
    @Published private(set) var baseURL: URL?
    @Published private(set) var lastError: String?

    private var process: Process?
    private var spawned = false
    private var logHandle: FileHandle?
    private let healthSession: URLSession
    private let apiSession: URLSession

    let logPath: String

    init() {
        let healthConfig = URLSessionConfiguration.ephemeral
        healthConfig.timeoutIntervalForRequest = 0.8
        healthConfig.timeoutIntervalForResource = 1.2
        healthConfig.waitsForConnectivity = false
        healthSession = URLSession(configuration: healthConfig)

        let apiConfig = URLSessionConfiguration.ephemeral
        apiConfig.timeoutIntervalForRequest = 20
        apiConfig.timeoutIntervalForResource = 60
        apiConfig.waitsForConnectivity = false
        apiSession = URLSession(configuration: apiConfig)

        let library = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library")
        logPath = library.appendingPathComponent("Logs/TokCat/server.log").path
    }

    var statusText: String {
        switch status {
        case .idle: return "未连接"
        case .starting: return "正在启动服务…"
        case .running(let port, let external):
            return "已连接 127.0.0.1:\(port)" + (external ? "（复用已运行服务）" : "")
        case .failed(let message): return "连接失败：\(message)"
        }
    }

    func start(projectRoot: String, preferredPort: Int) async {
        stop()
        status = .starting
        lastError = nil

        if let port = await discover(preferredPort: preferredPort) {
            finish(port: port, external: true)
            return
        }

        let rootURL = URL(fileURLWithPath: projectRoot, isDirectory: true)
        let scriptURL = rootURL.appendingPathComponent("tokcat.py")
        guard FileManager.default.fileExists(atPath: scriptURL.path) else {
            let message = "找不到 \(scriptURL.path)"
            status = .failed(message)
            lastError = message
            return
        }

        let logURL = URL(fileURLWithPath: logPath)
        do {
            try FileManager.default.createDirectory(
                at: logURL.deletingLastPathComponent(),
                withIntermediateDirectories: true
            )
            if !FileManager.default.fileExists(atPath: logURL.path) {
                FileManager.default.createFile(atPath: logURL.path, contents: nil)
            }
            logHandle = try FileHandle(forWritingTo: logURL)
            logHandle?.seekToEndOfFile()
        } catch {
            logHandle = nil
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = [scriptURL.path, "--no-open", "--port", String(max(1, preferredPort))]
        process.currentDirectoryURL = rootURL
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONUNBUFFERED"] = "1"
        process.environment = environment
        if let logHandle {
            process.standardOutput = logHandle
            process.standardError = logHandle
        } else {
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
        }
        process.terminationHandler = { [weak self] terminated in
            Task { @MainActor in
                self?.processDidTerminate(terminated)
            }
        }

        do {
            try process.run()
            self.process = process
            spawned = true
        } catch {
            let message = "无法启动服务：\(error.localizedDescription)"
            status = .failed(message)
            lastError = message
            return
        }

        for _ in 0..<60 {
            if let port = await discover(preferredPort: preferredPort) {
                finish(port: port, external: false)
                return
            }
            if let process = self.process, !process.isRunning {
                break
            }
            try? await Task.sleep(nanoseconds: 250_000_000)
        }

        self.process = nil
        spawned = false
        logHandle?.closeFile()
        logHandle = nil
        let message = "服务未能在 15 秒内启动，请查看日志"
        status = .failed(message)
        lastError = message
    }

    func restart(projectRoot: String, preferredPort: Int) async {
        await start(projectRoot: projectRoot, preferredPort: preferredPort)
    }

    func stop() {
        if spawned, let process {
            self.process = nil
            process.terminationHandler = nil
            if process.isRunning {
                process.terminate()
            }
        }
        process = nil
        spawned = false
        logHandle?.closeFile()
        logHandle = nil
        baseURL = nil
        status = .idle
    }

    func refreshIndex() async {
        guard let baseURL else { return }
        do {
            let metaURL = baseURL.appendingPathComponent("api/meta")
            let meta: MetaResponse = try await getJSON(metaURL)
            var request = URLRequest(url: baseURL.appendingPathComponent("api/refresh"))
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.setValue(meta.csrfToken, forHTTPHeaderField: "X-TokCat-Token")
            request.httpBody = Data("{}".utf8)
            let (_, response) = try await apiSession.data(for: request)
            guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                throw BackendError.message("刷新请求失败")
            }
            for _ in 0..<80 {
                let latest: MetaResponse = try await getJSON(metaURL)
                if latest.indexStatus?.running != true {
                    if latest.indexStatus?.phase == "error" {
                        throw BackendError.message(latest.indexStatus?.message ?? "索引失败")
                    }
                    return
                }
                try? await Task.sleep(nanoseconds: 300_000_000)
            }
        } catch {
            lastError = error.localizedDescription
        }
    }

    private func finish(port: Int, external: Bool) {
        let url = URL(string: "http://127.0.0.1:\(port)")!
        baseURL = url
        status = .running(port: port, external: external)
        lastError = nil
    }

    private func discover(preferredPort: Int) async -> Int? {
        for offset in 0..<20 {
            let port = max(1, preferredPort) + offset
            if await isTokCat(port: port) {
                return port
            }
        }
        return nil
    }

    private func isTokCat(port: Int) async -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/health") else { return false }
        var request = URLRequest(url: url)
        request.timeoutInterval = 0.8
        do {
            let (data, response) = try await healthSession.data(for: request)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200 else { return false }
            let health = try JSONDecoder().decode(HealthResponse.self, from: data)
            return health.ok
        } catch {
            return false
        }
    }

    private func getJSON<T: Decodable>(_ url: URL) async throws -> T {
        let (data, response) = try await apiSession.data(from: url)
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            throw BackendError.message("HTTP 请求失败")
        }
        return try GlanceDecoding.decoder.decode(T.self, from: data)
    }

    private func processDidTerminate(_ terminated: Process) {
        guard process === terminated else { return }
        process = nil
        spawned = false
        logHandle?.closeFile()
        logHandle = nil
        baseURL = nil
        let message = "后台服务已退出，请重试或查看日志"
        status = .failed(message)
        lastError = message
    }
}

private enum BackendError: LocalizedError {
    case message(String)
    var errorDescription: String? {
        switch self {
        case .message(let text): return text
        }
    }
}

private struct HealthResponse: Decodable {
    let ok: Bool
    let version: String?
}

private struct MetaResponse: Decodable {
    let csrfToken: String
    let indexStatus: IndexStatus?
}

private struct IndexStatus: Decodable {
    let running: Bool?
    let phase: String?
    let message: String?
}
