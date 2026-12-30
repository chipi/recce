import SwiftUI
import XCTest

@testable import Recce

private let hotspot = NetworkPath(expensive: true)

/// Keeps what each upload was made with.
private final class NetworkStub: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var log: [(path: String, rule: NetworkRule)] = []

    static func reset() { lock.withLock { log = [] } }
    static var requests: [(path: String, rule: NetworkRule)] { lock.withLock { log } }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let path = request.url!.path.replacingOccurrences(of: "/api/v1/", with: "")
        Self.lock.withLock { Self.log.append((path, NetworkRule(of: request))) }
        var body = "{}"
        if path.hasSuffix("/uploads") { body = #"{"run_id": "r1"}"# }
        if path.hasSuffix("/files") { body = #"{"photo_id": "a.jpg", "sha256": "00", "bytes": 1000}"# }
        if path.hasSuffix("/finish") { body = #"{"run_id": "run-1", "photos": 2, "runs": [{"run_id": "run-1", "found": 2}], "missing": 0, "refused": []}"# }
        let response = HTTPURLResponse(url: request.url!, statusCode: path.hasSuffix("/photos") ? 503 : 200,
                                       httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

@MainActor
private var studio: StudioClient {
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [NetworkStub.self]
    return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                        session: URLSession(configuration: config))
}

final class NetworkRuleTests: XCTestCase {
    private let defaults = UserDefaults(suiteName: "rule-\(UUID().uuidString)")!

    func testOriginalsGoOverWiFiAloneUntilThePersonSaysOtherwise() {
        let rule = NetworkRule.of(batchAllowed: false, defaults: defaults)
        XCTAssertEqual(rule, .wifiOnly)
        var request = URLRequest(url: URL(string: "https://studio.test")!)
        rule.apply(to: &request)
        XCTAssertFalse(request.allowsCellularAccess)
        XCTAssertFalse(request.allowsExpensiveNetworkAccess)
        XCTAssertFalse(request.allowsConstrainedNetworkAccess)

        defaults.set(true, forKey: Prefs.mobileDataKey)
        XCTAssertEqual(NetworkRule.of(batchAllowed: false, defaults: defaults), .mobile)
        XCTAssertEqual(NetworkRule.of(batchAllowed: true, defaults: defaults), .any)
    }

    func testWhatWaitsOnWhichNetwork() {
        XCTAssertNil(NetworkRule.wifiOnly.waits(on: NetworkPath()))
        XCTAssertEqual(NetworkRule.wifiOnly.waits(on: hotspot), .wifi)
        XCTAssertNil(NetworkRule.mobile.waits(on: hotspot))
        let saving = NetworkPath(constrained: true)
        XCTAssertEqual(NetworkRule.wifiOnly.waits(on: saving), .lowData)
        XCTAssertEqual(NetworkRule.mobile.waits(on: saving), .lowData)
        XCTAssertNil(NetworkRule.any.waits(on: saving))
        XCTAssertNil(NetworkRule.wifiOnly.waits(on: NetworkPath(connected: false, expensive: true)),
                     "no network at all is not a wait for Wi-Fi")
    }

    func testASizeThatIsPartlyGuessedSaysAbout() {
        let wait = MobileWait(why: .wifi, count: 2, bytes: 1_200_000_000, approximate: true)
        // The number is written as the phone writes numbers.
        let size = ByteCountFormatter.string(fromByteCount: 1_200_000_000, countStyle: .file)
        XCTAssertEqual(wait.line, "2 photographs · about \(size)")
        XCTAssertEqual(wait.why.button(wait.size), "Send now over mobile data (about \(size))")
    }
}

@MainActor
final class SendOverMobileDataTests: XCTestCase {
    private var dir: URL!
    private var harness: SendHarness!

    override func setUp() async throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        NetworkStub.reset()
        harness = SendHarness(client: studio)
    }

    override func tearDown() async throws {
        harness.remove()
        try? FileManager.default.removeItem(at: dir)
    }

    private func start(_ count: Int) async throws {
        let sources = try (1...count).map { i -> PhotoSource in
            let url = dir.appendingPathComponent("\(i).jpg")
            try Data(repeating: 65, count: 1000).write(to: url)
            return PhotoSource.file(url)
        }
        let refused = await harness.start(sources)
        XCTAssertNil(refused)
    }

    private var waiting: [UploadJob] { harness.transport.pending.map(\.job) }

    func testAJobIsMadeForWiFiAloneAndSaysWhatWaits() async throws {
        harness.network.set(hotspot)
        try await start(3)
        XCTAssertEqual(waiting.map(\.network), [.wifiOnly, .wifiOnly, .wifiOnly])
        XCTAssertEqual(harness.coordinator.mobileWait, MobileWait(why: .wifi, count: 3, bytes: 3000, project: "Kitchen"))
        XCTAssertEqual(harness.coordinator.state?.line, "Sending 0 of 3 to Kitchen · waiting for Wi-Fi")
        let upload = NetworkStub.requests.first { $0.path.hasSuffix("/uploads") }
        XCTAssertEqual(upload?.rule, .any, "what is small goes over any network")

        harness.network.set(NetworkPath())
        XCTAssertNil(harness.coordinator.mobileWait)
    }

    func testSendNowIsForThisSendAlone() async throws {
        harness.network.set(hotspot)
        try await start(2)
        let before = waiting.map(\.serial)
        harness.coordinator.sendNowOverMobile()
        await harness.coordinator.settle()
        XCTAssertEqual(waiting.map(\.network), [.any, .any])
        XCTAssertEqual(harness.transport.cancelled.map(\.serial).sorted(), before.sorted(), "the old tasks go")
        XCTAssertNil(harness.coordinator.mobileWait)
        await harness.run()
        XCTAssertEqual(harness.record?.isDone, true)
        harness.coordinator.acknowledge()
        try await start(1)
        XCTAssertEqual(waiting.map(\.network), [.wifiOnly], "the next send asks anew")
    }

    func testSendNowOutlivesTheApp() async throws {
        harness.network.set(hotspot)
        try await start(2)
        harness.coordinator.sendNowOverMobile()
        await harness.coordinator.settle()
        await harness.relaunch(surviving: harness.transport.pending.map(\.task))
        XCTAssertEqual(harness.record?.mobile, true)
        XCTAssertTrue(harness.transport.cancelled.isEmpty, "a task made as allowed is left with the system")
    }

    func testTheSettingChangesWhatIsAlreadyWithTheSystem() async throws {
        try await start(2)
        harness.defaults.set(true, forKey: Prefs.mobileDataKey)
        harness.coordinator.mobileSettingChanged()
        await harness.coordinator.settle()
        XCTAssertEqual(waiting.map(\.network), [.mobile, .mobile])
        XCTAssertEqual(harness.transport.cancelled.count, 2)

        harness.coordinator.sendNowOverMobile()
        await harness.coordinator.settle()
        harness.defaults.set(false, forKey: Prefs.mobileDataKey)
        harness.coordinator.mobileSettingChanged()
        await harness.coordinator.settle()
        XCTAssertEqual(waiting.map(\.network), [.wifiOnly, .wifiOnly], "off takes back every permission")
        XCTAssertNil(harness.record?.mobile)
        await harness.run()
        XCTAssertEqual(harness.record?.sent, 2, "a file called off and handed again is sent once")
    }

    func testATaskOfABuildFromBeforeTheSettingIsMadeAgain() async throws {
        try await start(2)
        var old = harness.transport.pending.map(\.task)
        for at in old.indices { old[at].network = .any }
        await harness.relaunch(surviving: old)
        XCTAssertEqual(Set(harness.transport.cancelled.map(\.label)), Set(old.map(\.label)))
        XCTAssertEqual(waiting.map(\.network), [.wifiOnly, .wifiOnly])
        await harness.run()
        XCTAssertEqual(harness.record?.sent, 2)
    }
}

@MainActor
final class CaptureOverMobileDataTests: XCTestCase {
    private let network = NetworkWatch()
    private let defaults = UserDefaults(suiteName: "queue-\(UUID().uuidString)")!
    private var run = ""
    private var queue: UploadQueue!

    override func setUp() async throws {
        run = "run-net-\(UUID().uuidString.prefix(8))"
        NetworkStub.reset()
        network.set(hotspot)
        queue = UploadQueue(network: network, defaults: defaults)
        queue.updateClient(studio)
    }

    override func tearDown() async throws {
        queue.stop()
        try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: run))
    }

    private func capture(_ count: Int = 2) throws {
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: run, startedAt: Date()))
        for index in 1...count { queue.enqueue(try photoOnDisk(run, index)) }
    }

    private func settle() async throws { try await Task.sleep(nanoseconds: 200_000_000) }

    private var uploads: [NetworkRule] {
        NetworkStub.requests.filter { $0.path.hasSuffix("/photos") }.map(\.rule)
    }

    func testNothingIsTriedOverMobileDataAndThePersonIsAskedOnce() async throws {
        try capture()
        try await settle()
        XCTAssertEqual(uploads, [])
        XCTAssertEqual(queue.asksMobile, run)
        XCTAssertTrue(queue.currentWaits)
        XCTAssertEqual(queue.mobileWait?.count, 2)
        XCTAssertEqual(queue.mobileWait?.bytes, 6)
        XCTAssertEqual(queue.waitingByProject().first?.held, "waiting for Wi-Fi")

        queue.answerMobile(runID: run, send: false)
        try await settle()
        XCTAssertNil(queue.asksMobile)
        XCTAssertEqual(uploads, [])
        queue.begin(queue.record(run)!)
        XCTAssertNil(queue.asksMobile, "one capture is asked about once")
    }

    func testAQuestionLeftOpenGoesWithItsCapture() async throws {
        try capture()
        queue.end(runID: run)
        XCTAssertNil(queue.asksMobile)
    }

    func testYesAtTheStartSendsAsItGoes() async throws {
        try capture()
        queue.answerMobile(runID: run, send: true)
        try await settle()
        XCTAssertEqual(uploads.first, .any)
        XCTAssertNil(queue.mobileWait)
        XCTAssertFalse(queue.currentWaits)
    }

    func testOnWiFiEachPhotographIsStillHeldToWiFi() async throws {
        network.set(NetworkPath())
        try capture(1)
        try await settle()
        XCTAssertEqual(uploads.first, .wifiOnly)
        XCTAssertNil(queue.asksMobile)
    }

    func testTheSettingLetsThePhotographsGo() async throws {
        try capture(1)
        try await settle()
        defaults.set(true, forKey: Prefs.mobileDataKey)
        queue.mobileSettingChanged()
        try await settle()
        XCTAssertEqual(uploads.first, .mobile)
    }

    func testWhatTheUploaderIsHandedBehindTheFrontIsHeldToTheRuleToo() async throws {
        let transport = FakeTransport(session: studio.session)
        queue = UploadQueue(transport: transport, network: network, defaults: defaults)
        queue.updateClient(studio)
        try capture(1)
        await queue.settleHandover()
        queue.leave()
        await queue.settleHandover()
        XCTAssertEqual(transport.pending.map(\.job.network), [.wifiOnly])
        queue.sendNowOverMobile()
        await queue.settleHandover()
        XCTAssertEqual(transport.pending.map(\.job.network), [.any])
    }
}

/// Draws the screens with something waiting into `MOBILE_RENDER_DIR`, to look at.
@MainActor
final class MobileDataPictureTests: XCTestCase {
    func testDrawsTheWaitingStates() async throws {
        guard let folder = ProcessInfo.processInfo.environment["MOBILE_RENDER_DIR"] else { return }
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let explained = UserDefaults.standard.object(forKey: Prefs.mobileDataExplainedKey)
        UserDefaults.standard.removeObject(forKey: Prefs.mobileDataExplainedKey)
        let harness = SendHarness(client: studio)
        let run = "run-draw-\(UUID().uuidString.prefix(8))"
        defer {
            harness.remove()
            try? FileManager.default.removeItem(at: dir)
            try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: run))
            UserDefaults.standard.set(explained, forKey: Prefs.mobileDataExplainedKey)
        }
        harness.network.set(hotspot)
        let sources = try (1...24).map { i -> PhotoSource in
            let url = dir.appendingPathComponent("\(i).jpg")
            try Data(repeating: 65, count: 2_000_000).write(to: url)
            return PhotoSource.file(url)
        }
        _ = await harness.start(sources)
        let app = AppState()
        try await draw(AddPhotosView(purpose: .status), app, harness.coordinator, "\(folder)/send-waiting.png")

        harness.network.set(NetworkPath(constrained: true))
        try await draw(AddPhotosView(purpose: .status), app, harness.coordinator, "\(folder)/send-low-data.png")
        harness.network.set(hotspot)

        let network = NetworkWatch(path: hotspot)
        let queue = UploadQueue(network: network, defaults: harness.defaults)
        queue.begin(RunRecord(projectID: "p", projectName: "Courtyard", runID: run, startedAt: Date()))
        for index in 1...12 {
            let photo = try photoOnDisk(run, index)
            try Data(repeating: 65, count: 2_400_000).write(to: photo.imageURL)
            queue.enqueue(photo)
        }
        try await draw(CaptureView(live: app.live, capture: app.capture, queue: queue), app, harness.coordinator,
                       "\(folder)/capture-asked.png")
        queue.answerMobile(runID: run, send: false)
        try await draw(CaptureView(live: app.live, capture: app.capture, queue: queue), app, harness.coordinator,
                       "\(folder)/capture-waiting.png")
        try await draw(NavigationStack { ProjectsScreen(queue: queue) }, app, harness.coordinator,
                       "\(folder)/projects-waiting.png")
        try await draw(SettingsView(), app, harness.coordinator, "\(folder)/settings.png")
    }

    private func draw(_ view: some View, _ app: AppState, _ sends: SendCoordinator, _ file: String) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.overrideUserInterfaceStyle = .dark
        window.rootViewController = UIHostingController(
            rootView: view.environmentObject(app).environmentObject(sends).preferredColorScheme(.dark))
        window.makeKeyAndVisible()
        try await Task.sleep(nanoseconds: 1_500_000_000)
        let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(to: URL(fileURLWithPath: file))
        window.rootViewController?.presentedViewController?.dismiss(animated: false)
        window.isHidden = true
    }
}
