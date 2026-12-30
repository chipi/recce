import ARKit
import AVFoundation
import CoreMotion
import Foundation

/// Owns the ARKit session; one capture is: a frame, its files on disk, an entry in the queue.
@MainActor
final class CaptureController: NSObject, ObservableObject, ARSessionDelegate {
    let session = ARSession()

    @Published private(set) var trackingText = "Starting"
    @Published private(set) var taken = 0
    @Published private(set) var capturing = false
    @Published private(set) var access = CameraAccess(AVCaptureDevice.authorizationStatus(for: .video))
    /// When a frame last arrived; nil until one has.
    @Published private(set) var lastFrame: Date?
    @Published private(set) var relocalisation = Relocalisation()
    @Published private(set) var heat = Heat(ProcessInfo.processInfo.thermalState)
    /// Upload later was switched on by the app, so it switches back.
    private var fellBehind = false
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
    /// The data strip's camera values: ISO, shutter and white balance.
    @Published private(set) var exposure: (iso: String, shutter: String, wb: String) = ("—", "—", "—")
    /// The phone's roll in degrees, from the motion sensor, for the level.
    @Published private(set) var roll: Double = 0
    /// Share of the room found so far that two or more photographs have seen.
    @Published private(set) var donePercent = 0
    /// Video: how far toward the next kept frame (movement or turn), 0 to 1.
    @Published private(set) var nextProgress: Double = 0
    private let motion = CMMotionManager()
    private nonisolated(unsafe) var doneAt: TimeInterval = 0

    /// "Slower" or the height hint, for the line under the top bar; nil for neither.
    @Published private(set) var hint: CaptureHints.Hint?
    private var hints = CaptureHints()

    let veil = CoverageVeil()
    #if DEBUG
    /// Simulator only: `-replay <dir>` feeds a recorded run instead of the camera (`ReplayFeeder`).
    private var replay: [ReplayFeeder.Shot] = []
    #endif
    private var positions: [Int: SIMD3<Float>] = [:]
    /// The newest photograph's pose, for where the phone is when there is no frame.
    private var newest: simd_float4x4?
    /// Where this run's photographs were taken, seen from above, in order: the map's path.
    @Published private(set) var track: [CGPoint] = []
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

    /// Looks at what the person allowed, asking the first time; called again when the app comes back.
    func checkAccess() {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("-cameraRefused") { access = .refused; return }
        #endif
        access = CameraAccess(AVCaptureDevice.authorizationStatus(for: .video))
        // Not asked for where nothing can be captured.
        guard supported, access == .notAsked else { return }
        AVCaptureDevice.requestAccess(for: .video) { [weak self] _ in
            Task { @MainActor in
                self?.checkAccess()
                self?.start()
            }
        }
    }

    /// Another world: nothing placed in the old one holds in it.
    func resetWorld() {
        running = false
        veil.reset()
        positions = [:]
        session.run(Self.configuration(depth: hasDepth), options: [.resetTracking, .removeExistingAnchors])
        running = true
    }

    private static func configuration(depth: Bool) -> ARWorldTrackingConfiguration {
        let config = ARWorldTrackingConfiguration()
        if depth { config.frameSemantics.insert(.sceneDepth) }
        if CoverageVeil.supported { config.sceneReconstruction = .mesh }
        config.environmentTexturing = .none
        // For where the phone may tell a person to stand.
        config.planeDetection = [.horizontal]
        return config
    }

    func start() {
        checkAccess()
        freeBytes = Prefs.freeBytes()
        guard !running, access == .allowed || !supported else { return }
        guard supported else {
            trackingText = "ARKit is not available on this device"
            #if DEBUG
            let args = ProcessInfo.processInfo.arguments
            if let i = args.firstIndex(of: "-replay"), i + 1 < args.count,
               let shots = try? ReplayFeeder.shots(in: URL(fileURLWithPath: args[i + 1])), !shots.isEmpty {
                replay = shots
                trackingText = "Replay · \(shots.count) photographs"
                if args.contains("-autoRecord") { auto = true }
            }
            #endif
            return
        }
        // No reset options: after a pause ARKit relocalizes into the same world, so the next run's poses and
        // the Studio's gaps share one frame.
        session.run(Self.configuration(depth: hasDepth))
        running = true
        if motion.isDeviceMotionAvailable {
            motion.deviceMotionUpdateInterval = 1.0 / 30
            motion.startDeviceMotionUpdates(to: .main) { [weak self] m, _ in
                // Portrait: upright, gravity points down the screen (0, -1); the roll is the tilt from that.
                guard let g = m?.gravity else { return }
                self?.roll = atan2(g.x, -g.y) * 180 / .pi
            }
        }
    }

    private var running = false

    /// Pauses the camera between runs; the world and the coverage stay for the next run.
    func pause() {
        auto = false
        guard running else { return }
        running = false
        motion.stopDeviceMotionUpdates()
        session.pause()
    }

    var standing: Standing? {
        guard let t = session.currentFrame?.camera.transform ?? newest else { return nil }
        return Standing(position: SIMD3(t.columns.3.x, t.columns.3.y, t.columns.3.z),
                        forward: -SIMD3(t.columns.2.x, t.columns.2.y, t.columns.2.z))
    }

    /// A new run: the counts start empty and the ARKit world carries on. A gap run keeps the coverage of the
    /// run before it, which is the same room.
    func newRun(keepCoverage: Bool) {
        if !keepCoverage { veil.reset(); positions = [:] }
        sides = [Int](repeating: 0, count: 12)
        taken = 0
        lastIndex = nil
        newest = nil
        track = []
        hints = CaptureHints()
        hint = nil
        saidNoRun = false
    }

    private var saidNoRun = false

    /// The Studio did not make the run: nothing is taken, and Video asks again in a while.
    private func noRun(_ error: Error, video: ARFrame?) {
        lastError = error.localizedDescription
        if let video {
            pacing = "the Studio does not answer"
            lastKept = nil
            lastKeptAt = video.timestamp + Self.retryRunAfter
            guard !saidNoRun else { return }
        }
        saidNoRun = true
        note = "Nothing was taken. \(error.localizedDescription)"
    }

    static let retryRunAfter: TimeInterval = 5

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

    private nonisolated let sampleLock = NSLock()
    private nonisolated(unsafe) var sampledAt: TimeInterval = 0
    private nonisolated(unsafe) var movedAt: TimeInterval = 0

    /// Samples the frame five times a second (the check comes before any work): the centre depth and the
    /// debug fields. ARKit calls this for every frame.
    nonisolated func session(_ session: ARSession, didUpdate frame: ARFrame) {
        let t = frame.timestamp
        let motionDue = sampleLock.withLock { () -> Bool in
            guard t - movedAt >= 0.1 else { return false }
            movedAt = t
            return true
        }
        if motionDue {
            var pose: simd_float4x4?
            if case .normal = frame.camera.trackingState { pose = frame.camera.transform }
            Task { @MainActor [pose] in self.noteMotion(pose, at: t) }
        }
        let due = sampleLock.withLock { () -> Bool in
            guard t - sampledAt > 0.2 else { return false }
            sampledAt = t
            return true
        }
        guard due else { return }
        let depth = frame.sceneDepth.flatMap { Self.centre(of: $0.depthMap) }
        let device = Self.deviceFields()
        let fields = DebugFields(frame: frame).with(device: device)
        let wb = device["white balance"].map { String($0.prefix(while: { $0 != "," })) } ?? "—"
        let exposure = (device["ISO"].map { "ISO \($0)" } ?? "ISO —", device["exposure"]?.replacingOccurrences(of: " s", with: "") ?? "1/—", wb)
        let camera = frame.camera.transform, veil = self.veil
        let doneDue = sampleLock.withLock { () -> Bool in
            guard t - doneAt > 1 else { return false }
            doneAt = t
            return true
        }
        let normal = frame.camera.trackingState == .normal
        Task { @MainActor in
            self.lastFrame = Date()
            self.heat = Heat(ProcessInfo.processInfo.thermalState)
            if self.relocalisation.looking {
                switch self.relocalisation.frame(normal: normal, at: t) {
                case .found: self.lastError = nil
                case .giveUp: self.app?.newWorld()
                case .nothing: break
                }
            }
            self.centreDepth = depth
            self.debug = fields
            self.exposure = exposure
            if case .normal = frame.camera.trackingState, let last = self.lastKept, self.auto {
                self.nextProgress = Self.progress(from: last, to: camera)
            }
        }
        if doneDue {
            Task.detached(priority: .utility) {
                let pct = veil.donePercent()
                await MainActor.run { self.donePercent = pct }
            }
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
        // temperatureAndTintValues raises an Objective-C exception for gains outside 1...max, which happens
        // while the camera settles; clamp them first.
        let top = d.maxWhiteBalanceGain
        var g = d.deviceWhiteBalanceGains
        g.redGain = min(max(g.redGain, 1), top); g.greenGain = min(max(g.greenGain, 1), top); g.blueGain = min(max(g.blueGain, 1), top)
        let tt = d.temperatureAndTintValues(for: g)
        return [
            "ISO": String(format: "%.0f", d.iso),
            "exposure": String(format: "1/%.0f s", 1 / max(1e-6, d.exposureDuration.seconds)),
            "white balance": String(format: "%.0f K, tint %.0f", tt.temperature, tt.tint),
            "lens position": String(format: "%.2f", d.lensPosition),
            "focus": d.isAdjustingFocus ? "adjusting" : "locked",
        ]
    }

    nonisolated func sessionShouldAttemptRelocalization(_ session: ARSession) -> Bool { true }

    nonisolated func sessionWasInterrupted(_ session: ARSession) {
        Task { @MainActor in
            self.relocalisation.interrupted()
            self.lastError = "The camera was interrupted."
        }
    }

    nonisolated func sessionInterruptionEnded(_ session: ARSession) {
        let now = ProcessInfo.processInfo.systemUptime
        Task { @MainActor in
            self.lastError = nil
            self.relocalisation.resumed(at: now)
        }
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

    private func noteMotion(_ pose: simd_float4x4?, at time: TimeInterval) {
        hints.motion(pose: pose, at: time)
        let now = hints.hint(at: time)
        if now != hint { hint = now }
    }

    private func noteSide(index: Int, at p: SIMD3<Float>) {
        positions[index] = p
        track.append(CGPoint(x: CGFloat(p.x), y: CGFloat(-p.z)))
        hints.photograph(height: p.y)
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

    /// Why Record is not taking a frame right now, for the reticle; nil while it is.
    @Published private(set) var pacing: String?
    private var lastKept: simd_float4x4?
    private var lastKeptAt: TimeInterval = 0
    static let keepAfterMetres: Float = 0.15
    static let keepAfterDegrees: Float = 10
    static let maxWaiting = 5

    /// Live upload waits for the Studio to catch up. A held run is not catching up: its photographs stay
    /// on the phone, so the capture goes on.
    nonisolated static func mayTake(later: Bool, waiting: Int, held: Bool) -> Bool {
        later || held || waiting <= maxWaiting
    }
    static let switchToLaterAfter = 15
    static let warnBelowBytes: Int64 = 1_000_000_000
    static let stopBelowBytes: Int64 = 300_000_000
    @Published private(set) var freeBytes: Int64 = .max
    /// A one-off message for the person, shown once.
    @Published var note: String?
    private var storageCheckedAt: TimeInterval = 0

    /// Record keeps a video frame (silent, no still capture) when the phone has moved 15 cm or turned
    /// 10 degrees since the last kept one, tracking is normal, the rate's interval has passed, and the upload
    /// is keeping up; standing still sends nothing.
    private func recordTick() async {
        #if DEBUG
        if !supported, !replay.isEmpty {
            if ProcessInfo.processInfo.systemUptime - lastKeptAt >= 1 / Prefs.autoRate {
                lastKeptAt = ProcessInfo.processInfo.systemUptime
                await capture()
            }
            return
        }
        #endif
        guard let app, !capturing, let frame = session.currentFrame else { return }
        guard case .normal = frame.camera.trackingState else { pacing = "waiting for tracking"; return }
        // The line above already says "Slower"; a photograph now would be a blurred one.
        guard hint != .slower else { pacing = nil; return }
        if frame.timestamp - storageCheckedAt > 5 {
            storageCheckedAt = frame.timestamp
            freeBytes = Prefs.freeBytes()
        }
        guard freeBytes > Self.stopBelowBytes else { pacing = "phone storage full"; return }
        heat = Heat(ProcessInfo.processInfo.thermalState)
        guard let rate = heat.rate(Prefs.autoRate) else { pacing = "too hot"; return }
        if fellBehind, app.queue.waiting <= Self.maxWaiting {
            fellBehind = false
            Prefs.uploadLater = false
        }
        // Photographs kept for Wi-Fi have not fallen behind: they neither hold the capture back nor change
        // the person's own choice of Live or Later.
        let forWiFi = app.queue.currentWaits
        if !Prefs.uploadLater, !forWiFi, app.queue.waiting > Self.switchToLaterAfter {
            Prefs.uploadLater = true
            fellBehind = true
            note = "The upload fell behind: frames are stored on the phone and sent when they can be."
        }
        let held = app.queue.heldCurrent != nil || forWiFi
        guard Self.mayTake(later: Prefs.uploadLater, waiting: app.queue.waiting, held: held)
        else { pacing = "waiting for upload"; return }
        guard frame.timestamp - lastKeptAt >= 1 / rate else { return }
        if let last = lastKept, !Self.moved(from: last, to: frame.camera.transform) { pacing = "move to take the next"; return }
        pacing = nil
        nextProgress = 0
        lastKept = frame.camera.transform
        lastKeptAt = frame.timestamp
        await capture(frame: frame)
    }

    /// 0 to 1: the larger of the distance over 15 cm and the turn over 10 degrees.
    nonisolated static func progress(from a: simd_float4x4, to b: simd_float4x4) -> Double {
        let (d, deg) = change(a, b)
        return Double(min(1, max(d / keepAfterMetres, deg / keepAfterDegrees)))
    }

    nonisolated static func change(_ a: simd_float4x4, _ b: simd_float4x4) -> (Float, Float) {
        let d = simd_distance(SIMD3(a.columns.3.x, a.columns.3.y, a.columns.3.z), SIMD3(b.columns.3.x, b.columns.3.y, b.columns.3.z))
        let ra = simd_float3x3(SIMD3(a.columns.0.x, a.columns.0.y, a.columns.0.z), SIMD3(a.columns.1.x, a.columns.1.y, a.columns.1.z),
                               SIMD3(a.columns.2.x, a.columns.2.y, a.columns.2.z))
        let rb = simd_float3x3(SIMD3(b.columns.0.x, b.columns.0.y, b.columns.0.z), SIMD3(b.columns.1.x, b.columns.1.y, b.columns.1.z),
                               SIMD3(b.columns.2.x, b.columns.2.y, b.columns.2.z))
        let r = ra.transpose * rb
        let c = max(-1, min(1, (r[0][0] + r[1][1] + r[2][2] - 1) / 2))
        return (d, acos(c) * 180 / .pi)
    }

    nonisolated static func moved(from a: simd_float4x4, to b: simd_float4x4) -> Bool {
        let d = simd_distance(SIMD3(a.columns.3.x, a.columns.3.y, a.columns.3.z), SIMD3(b.columns.3.x, b.columns.3.y, b.columns.3.z))
        let ra = simd_float3x3(SIMD3(a.columns.0.x, a.columns.0.y, a.columns.0.z), SIMD3(a.columns.1.x, a.columns.1.y, a.columns.1.z),
                               SIMD3(a.columns.2.x, a.columns.2.y, a.columns.2.z))
        let rb = simd_float3x3(SIMD3(b.columns.0.x, b.columns.0.y, b.columns.0.z), SIMD3(b.columns.1.x, b.columns.1.y, b.columns.1.z),
                               SIMD3(b.columns.2.x, b.columns.2.y, b.columns.2.z))
        let r = ra.transpose * rb
        let c = max(-1, min(1, (r[0][0] + r[1][1] + r[2][2] - 1) / 2))
        return d >= keepAfterMetres || acos(c) * 180 / .pi >= keepAfterDegrees
    }

    private func startTimer() {
        stopTimer()
        lastKept = nil
        lastKeptAt = 0
        let t = Timer(timeInterval: 0.1, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.recordTick() }
        }
        // Common modes, so scrolling the debug panel does not stall the shutter.
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    private func stopTimer() {
        timer?.invalidate()
        timer = nil
        pacing = nil
    }

    /// One photograph: a high-resolution still (Photo mode), or the given video frame (Record mode).
    func capture(frame given: ARFrame? = nil) async {
        guard let app, !capturing, app.run != nil, !app.saving, heat != .tooHot else { return }
        #if DEBUG
        if !supported, !replay.isEmpty {
            capturing = true
            defer { capturing = false }
            let runID: String
            do { runID = try await app.openRun() } catch { return noRun(error, video: nil) }
            let queue = app.queue
            queue.captureBegan(runID: runID)
            defer { queue.captureEnded(runID: runID) }
            let shot = replay.removeFirst()
            guard let index = app.takeIndex() else { return }
            do {
                let (photo, record) = try ReplayFeeder.store(shot, index: index, dir: QueuedPhoto.dir(runID: runID, index: index))
                app.noteIntrinsics(record.intrinsics)
                queue.enqueue(photo, ledger: Ledger.items(of: record, id: photo.photoID))
                taken += 1
                lastIndex = index
                let t = shot.transform.columns.3
                noteSide(index: index, at: SIMD3(t.x, t.y, t.z))
                newest = shot.transform
            } catch {
                lastError = error.localizedDescription
            }
            if replay.isEmpty { auto = false }
            return
        }
        #endif
        freeBytes = Prefs.freeBytes()
        guard freeBytes > Self.stopBelowBytes else { return }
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
        let runID: String
        do { runID = try await app.openRun() } catch { return noRun(error, video: given) }
        // Until the photograph is written, the run is neither ended nor removed.
        let queue = app.queue
        queue.captureBegan(runID: runID)
        defer { queue.captureEnded(runID: runID) }

        // Photo mode: the high-resolution still carries its own pose; where it fails, the video frame stands in.
        let still: ARFrame? = given == nil ? try? await session.captureHighResolutionFrame() : nil
        guard let frame = given ?? still ?? session.currentFrame else { return }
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
            queue.enqueue(photo, ledger: Ledger.items(of: record, id: photo.photoID))
            taken += 1
            lastIndex = index
            lastError = nil
            let size = CGSize(width: CVPixelBufferGetWidth(frame.capturedImage), height: CVPixelBufferGetHeight(frame.capturedImage))
            // The high-resolution still may carry no mesh anchors; the live frame's stand in.
            let anchors = frame.anchors.contains(where: { $0 is ARMeshAnchor }) ? frame.anchors : (session.currentFrame?.anchors ?? [])
            let camera = frame.camera, veil = self.veil
            Task.detached(priority: .utility) { veil.stamp(index: index, camera: camera, imageSize: size, anchors: anchors) }
            let t = frame.camera.transform.columns.3
            noteSide(index: index, at: SIMD3(t.x, t.y, t.z))
            newest = frame.camera.transform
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

        return try write(record, image: image, depth: try depthMap.map { try FrameEncoder.depthPNG($0.depthMap) },
                         confidence: try depthMap?.confidenceMap.map { try FrameEncoder.confidencePNG($0) },
                         format: format, dir: dir)
    }

    /// Writes a photograph's files, its record declaring the hash and size of each.
    nonisolated static func write(_ record: PhotoRecord, image: Data, depth: Data?, confidence: Data?,
                                  format: ImageFormat, dir: URL) throws -> (QueuedPhoto, PhotoRecord) {
        var record = record
        record.bytes = image.count
        record.depthSha256 = depth.map(FrameEncoder.sha256)
        record.depthBytes = depth?.count
        record.confidenceSha256 = confidence.map(FrameEncoder.sha256)
        record.confidenceBytes = confidence?.count

        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let photo = QueuedPhoto(dir: dir, index: record.index, format: format)
        try depth?.write(to: dir.appendingPathComponent("depth.png"))
        try confidence?.write(to: dir.appendingPathComponent("confidence.png"))
        try CaptureConvert.encodeJSON(record).write(to: photo.metaURL)
        // The image goes last: a folder without it is not a queued photograph (see QueuedPhoto.pending).
        try image.write(to: photo.imageURL, options: .atomic)
        return (photo, record)
    }
}
