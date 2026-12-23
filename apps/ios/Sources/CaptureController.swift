import ARKit
import AVFoundation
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
    /// Depth at the centre of the view, metres, from LiDAR; nil without depth.
    @Published private(set) var centreDepth: Float?
    @Published private(set) var limited = false
    /// The newest photograph's index, for the reticle's line.
    @Published private(set) var lastIndex: Int?
    /// Sides of the scene photographed: 12 sectors of 30 degrees around the photographs' centre.
    @Published private(set) var sides = [Int](repeating: 0, count: 12)
    @Published private(set) var debug = DebugFields()

    let veil = CoverageVeil()
    private var positions: [Int: SIMD3<Float>] = [:]
    private var lastSample: TimeInterval = 0

    let supported = ARWorldTrackingConfiguration.isSupported
    let hasDepth = depthSupported
    nonisolated static let depthSupported = ARWorldTrackingConfiguration.supportsFrameSemantics(.sceneDepth)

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
        if CoverageVeil.supported { config.sceneReconstruction = .mesh }
        config.environmentTexturing = .none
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
            if case .limited = state { self.limited = true } else { self.limited = false }
        }
    }

    /// Samples the frame five times a second: the centre depth and the debug fields.
    nonisolated func session(_ session: ARSession, didUpdate frame: ARFrame) {
        let t = frame.timestamp
        let depth = frame.sceneDepth.flatMap { Self.centre(of: $0.depthMap) }
        let fields = DebugFields(frame: frame)
        Task { @MainActor in
            guard t - self.lastSample > 0.2 else { return }
            self.lastSample = t
            self.centreDepth = depth
            self.debug = fields.with(device: Self.deviceFields())
        }
    }

    nonisolated static func centre(of map: CVPixelBuffer) -> Float? {
        CVPixelBufferLockBaseAddress(map, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(map, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(map) else { return nil }
        let w = CVPixelBufferGetWidth(map), h = CVPixelBufferGetHeight(map), row = CVPixelBufferGetBytesPerRow(map)
        var values: [Float] = []
        for y in (h / 2 - 2)...(h / 2 + 2) {
            let line = base.advanced(by: y * row).assumingMemoryBound(to: Float32.self)
            for x in (w / 2 - 2)...(w / 2 + 2) where line[x] > 0 { values.append(line[x]) }
        }
        guard !values.isEmpty else { return nil }
        return values.sorted()[values.count / 2]
    }

    nonisolated static func deviceFields() -> [String: String] {
        guard let d = ARWorldTrackingConfiguration.configurableCaptureDeviceForPrimaryCamera else { return [:] }
        let g = d.deviceWhiteBalanceGains
        let tt = d.temperatureAndTintValues(for: g)
        return [
            "ISO": String(format: "%.0f", d.iso),
            "exposure": String(format: "1/%.0f s", 1 / max(1e-6, d.exposureDuration.seconds)),
            "white balance": String(format: "%.0f K, tint %.0f", tt.temperature, tt.tint),
            "lens position": String(format: "%.2f", d.lensPosition),
            "focus": d.isAdjustingFocus ? "adjusting" : "locked",
        ]
    }

    nonisolated func session(_ session: ARSession, didFailWithError error: Error) {
        Task { @MainActor in self.lastError = error.localizedDescription }
    }

    /// RC-05 section 9's words for ARKit's tracking state.
    static func describe(_ state: ARCamera.TrackingState) -> String {
        switch CaptureConvert.trackingString(state) {
        case "normal": return "Tracking"
        case "not_available": return "Not tracking"
        case "limited:initializing": return "Starting"
        case "limited:excessive_motion": return "Move more slowly"
        case "limited:insufficient_features": return "Point at more detail"
        case "limited:relocalizing": return "Finding its place"
        default: return "Tracking limited"
        }
    }

    var rate: Double {
        get { Prefs.autoRate }
        set {
            objectWillChange.send()
            UserDefaults.standard.set(newValue, forKey: Prefs.rateKey)
            if auto { startTimer() }
        }
    }

    func heldByStudio(_ indices: [Int]) {
        for i in indices { veil.unstamp(index: i) }
    }

    private func noteSide(index: Int, at p: SIMD3<Float>) {
        positions[index] = p
        let all = Array(positions.values)
        let c = all.reduce(SIMD3<Float>.zero, +) / Float(all.count)
        var n = [Int](repeating: 0, count: 12)
        for q in all where simd_length(SIMD2(q.x - c.x, q.z - c.z)) > 0.05 {
            let a = atan2(q.z - c.z, q.x - c.x) * 180 / .pi
            n[Int(((a + 360).truncatingRemainder(dividingBy: 360)) / 30) % 12] += 1
        }
        sides = n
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
            lastIndex = index
            lastError = nil
            let size = CGSize(width: CVPixelBufferGetWidth(frame.capturedImage), height: CVPixelBufferGetHeight(frame.capturedImage))
            let camera = frame.camera, anchors = frame.anchors, veil = self.veil
            Task.detached(priority: .utility) { veil.stamp(index: index, camera: camera, imageSize: size, anchors: anchors) }
            let t = frame.camera.transform.columns.3
            noteSide(index: index, at: SIMD3(t.x, t.y, t.z))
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
