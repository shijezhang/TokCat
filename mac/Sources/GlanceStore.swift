import Foundation
import Combine

@MainActor
final class GlanceStore: ObservableObject {
    @Published private(set) var data: GlanceResponse?
    @Published private(set) var error: String?
    @Published private(set) var isLoading = false
    @Published private(set) var lastUpdated: Date?

    var onDataChanged: (() -> Void)?

    private let backend: BackendController
    private let settings: AppSettings
    private let session: URLSession
    private var timer: Timer?
    private var refreshing = false
    private var lastBackendRefresh = Date.distantPast

    init(backend: BackendController, settings: AppSettings) {
        self.backend = backend
        self.settings = settings
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 15
        config.timeoutIntervalForResource = 30
        config.waitsForConnectivity = false
        session = URLSession(configuration: config)
    }

    deinit {
        timer?.invalidate()
    }

    func start() {
        timer?.invalidate()
        let timer = Timer(timeInterval: 60, repeats: true) { [weak self] _ in
            Task { @MainActor in
                await self?.refresh()
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    func stop() {
        timer?.invalidate()
        timer = nil
    }

    func setPreviewData(_ preview: GlanceResponse) {
        data = preview
        error = nil
        lastUpdated = Date()
    }

    func refresh(triggerIndex: Bool = false) async {
        guard !refreshing else { return }
        refreshing = true
        isLoading = true
        defer {
            refreshing = false
            isLoading = false
        }

        guard let baseURL = backend.baseURL else {
            let message = backend.lastError ?? "TokCat 服务未连接"
            error = message
            onDataChanged?()
            return
        }

        let shouldIndex = triggerIndex ||
            Date().timeIntervalSince(lastBackendRefresh) >= settings.refreshInterval
        if shouldIndex {
            await backend.refreshIndex()
            lastBackendRefresh = Date()
        }

        do {
            let url = baseURL.appendingPathComponent("api/glance")
            let (payload, response) = try await session.data(from: url)
            guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                throw GlanceError.message("用量服务返回异常")
            }
            let glance = try GlanceDecoding.decoder.decode(GlanceResponse.self, from: payload)
            data = glance
            error = nil
            lastUpdated = Date()
        } catch let caught {
            error = caught.localizedDescription
        }
        onDataChanged?()
    }
}

private enum GlanceError: LocalizedError {
    case message(String)
    var errorDescription: String? {
        switch self {
        case .message(let text): return text
        }
    }
}
