import ARKit
import Foundation

/// Owns the ARKit session; one capture is: a frame, its files on disk, an entry in the queue.
@MainActor
final class CaptureController: NSObject, ObservableObject, ARSessionDelegate {
    let session = ARSession()

    @Published private(set) var trackingText = "Starting"
    @Published private(set) var taken = 0
    @Published private(set) var capturing = false
    @Published private(set) var lastError: String?
    @Published var auto = false {
        didSet { auto ? startTimer() : stopTimer() }
    }

    let supported = ARWorldTrackingConfiguration.isSupported
    let hasDepth = ARWorldTrackingConfiguration.supportsFrameSemantics(.sceneDepth)

    private weak var app: AppState?
    private var timer: Timer?
    private var lastTrackingState: ARCamera.TrackingState = .notAvailable

    override init() {
        super.init()
        session.delegate = self
    }

    func bind(_ app: AppState) { self.app = app }

    func start() {
        guard supported else {
            trackingText = "ARKit is not available on this device"
            return
        }
        let config = ARWorldTrackingConfiguration()
        if hasDepth { config.frameSemantics.insert(.sceneDepth) }
        session.run(config)
    }

    func stop() {
        auto = false
        session.pause()
    }

    // MARK: ARSessionDelegate

    nonisolated func session(_ session: ARSession, cameraDidChangeTrackingState camera: ARCamera) {
        let state = camera.trackingState
        Task { @MainActor in
            self.lastTrackingState = state
            self.trackingText = Self.describe(state)
        }
    }

    nonisolated func session(_ session: ARSession, didFailWithError error: Error) {
        Task { @MainActor in self.lastError = error.localizedDescription }
    }

    static func describe(_ state: ARCamera.TrackingState) -> String {
        switch CaptureConvert.trackingString(state) {
        case "normal": return "Tracking normal"
        case "not_available": return "Tracking not available"
        case "limited:initializing": return "Tracking limited: initializing"
        case "limited:excessive_motion": return "Tracking limited: moving too fast"
        case "limited:insufficient_features": return "Tracking limited: too few features"
        case "limited:relocalizing": return "Tracking limited: relocalizing"
        default: return "Tracking limited"
        }
    }

    // MARK: Capture

    private func startTimer() {
        stopTimer()
        let period = 1.0 / Prefs.autoRate
        timer = Timer.scheduledTimer(withTimeInterval: period, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.capture() }
        }
    }

    private func stopTimer() {
        timer?.invalidate()
        timer = nil
    }

    func capture() async {
        guard let app, !capturing, let runID = app.run?.runID else { return }
        guard supported, session.currentFrame != nil else {
            lastError = "The camera is not ready."
            return
        }
        guard lastTrackingState != .notAvailable else {
            lastError = "Tracking is not available; the photograph is skipped."
            return
        }
        capturing = true
        defer { capturing = false }

        // The high-resolution still carries its own pose; where it fails, the video frame stands in.
        let still: ARFrame? = try? await session.captureHighResolutionFrame()
        guard let frame = still ?? session.currentFrame else { return }
        let video = session.currentFrame
        guard let index = app.takeIndex() else { return }

        let format = Prefs.format
        let quality = Prefs.quality
        let dir = QueuedPhoto.dir(runID: runID, index: index)
        do {
            let (photo, record) = try await Task.detached(priority: .userInitiated) {
                try Self.store(frame: frame, depthFrame: video, index: index, dir: dir,
                               format: format, quality: quality)
            }.value
            app.noteIntrinsics(record.intrinsics)
            app.queue.enqueue(photo)
            taken += 1
            lastError = nil
        } catch {
            lastError = error.localizedDescription
        }
    }

    /// Writes one photograph's files and returns its queue entry and record.
    nonisolated static func store(frame: ARFrame, depthFrame: ARFrame?, index: Int, dir: URL,
                                  format: ImageFormat, quality: Double) throws -> (QueuedPhoto, PhotoRecord) {
        let image = try FrameEncoder.encodeImage(frame.capturedImage, format: format, quality: quality)
        let width = CVPixelBufferGetWidth(frame.capturedImage)
        let height = CVPixelBufferGetHeight(frame.capturedImage)

        // Depth from the still when it has any, else from the video frame taken just before.
        var depthSource: String?
        var depthMap: ARDepthData?
        if let d = frame.sceneDepth {
            depthMap = d
            depthSource = "still"
        } else if let d = depthFrame?.sceneDepth {
            depthMap = d
            depthSource = "video"
        }

        let uptimeOffset = ProcessInfo.processInfo.systemUptime - frame.timestamp
        let wall = Date().timeIntervalSince1970 - uptimeOffset
        let record = PhotoRecord(
            index: index,
            sensor: "cam0",
            sha256: FrameEncoder.sha256(image),
            pose: CaptureConvert.pose(from: frame.camera.transform),
            intrinsics: CaptureConvert.intrinsics(frame.camera.intrinsics, width: width, height: height),
            trackingState: CaptureConvert.trackingString(frame.camera.trackingState),
            timestampNs: Int64(wall * 1e9),
            exposureDurationS: frame.camera.exposureDuration,
            exposureOffset: Double(frame.camera.exposureOffset),
            depthSource: depthMap == nil ? nil : depthSource
        )

        let fm = FileManager.default
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        let photo = QueuedPhoto(dir: dir, index: index, format: format)
        if let depthMap {
            try FrameEncoder.depthPNG(depthMap.depthMap).write(to: dir.appendingPathComponent("depth.png"))
            if let conf = depthMap.confidenceMap {
                try FrameEncoder.confidencePNG(conf).write(to: dir.appendingPathComponent("confidence.png"))
            }
        }
        try CaptureConvert.encodeJSON(record).write(to: photo.metaURL)
        // The image goes last: a folder without it is not a queued photograph (see QueuedPhoto.pending).
        try image.write(to: photo.imageURL, options: .atomic)
        return (photo, record)
    }
}
