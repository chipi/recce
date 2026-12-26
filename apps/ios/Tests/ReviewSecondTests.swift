import Network
import XCTest
@testable import Recce

/// A server on this device that answers every request with `status` and `headers`, and notes what reached it.
private final class Local: @unchecked Sendable {
    private let listener: NWListener
    private let lock = NSLock()
    private var got: [String] = []
    var requests: [String] { lock.withLock { got } }
    var port: UInt16 { listener.port!.rawValue }

    init(_ answer: String) async throws {
        listener = try NWListener(using: .tcp, on: .any)
        listener.newConnectionHandler = { [weak self] connection in
            connection.start(queue: .global())
            connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { data, _, _, _ in
                self?.note(String(decoding: data ?? Data(), as: UTF8.self))
                connection.send(content: Data(answer.utf8), isComplete: true,
                                completion: .contentProcessed { _ in connection.cancel() })
            }
        }
        await withCheckedContinuation { continuation in
            listener.stateUpdateHandler = { state in
                if case .ready = state { continuation.resume() }
            }
            listener.start(queue: .global())
        }
        listener.stateUpdateHandler = nil
    }

    private func note(_ request: String) { lock.withLock { got.append(request) } }
    func stop() { listener.cancel() }
}

/// Ends every request as the pin check does: "cancelled".
private final class Cancelling: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var count = 0
    static var asked: Int { lock.withLock { count } }
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}
    override func startLoading() {
        Self.lock.withLock { Self.count += 1 }
        client?.urlProtocol(self, didFailWithError: URLError(.cancelled))
    }
}

@MainActor
final class ReviewSecondTests: XCTestCase {
    private var made: [String] = []
    private var suites: [String] = []

    override func tearDown() async throws {
        for id in made { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
        for name in suites { UserDefaults.standard.removePersistentDomain(forName: name) }
    }

    private func url(_ text: String) -> URL { URL(string: text)! }

    private func defaults() -> UserDefaults {
        let name = "review-\(UUID().uuidString)"
        suites.append(name)
        return UserDefaults(suiteName: name)!
    }

    private func held(_ id: String, studio: String? = nil) throws -> URL {
        made.append(id)
        var record = RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date())
        record.studio = studio
        record.save()
        let dir = QueuedPhoto.dir(runID: id, index: 1)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let image = dir.appendingPathComponent("image.jpg")
        try Data([0xff, 0xd8]).write(to: image)
        return image
    }

    private func coordinator() -> SendCoordinator {
        SendCoordinator(store: SendStore(root: FileManager.default.temporaryDirectory
            .appendingPathComponent("plain-\(UUID().uuidString)")), transport: FakeTransport(), client: { nil })
    }

    // MARK: Redirects

    func testARedirectIsFollowedOnlyWithinTheSameOrigin() {
        let from = url("https://studio.local:8710/api/v1/a")
        XCTAssertTrue(Redirect.follows(from: from, to: url("https://STUDIO.local:8710/api/v1/b")))
        XCTAssertTrue(Redirect.follows(from: url("https://s.local/a"), to: url("https://s.local:443/b")))
        for to in ["http://studio.local:8710/api/v1/a", "https://other.local:8710/a", "https://studio.local:9/a",
                   "http://100.64.0.7:8710/a"] {
            XCTAssertFalse(Redirect.follows(from: from, to: url(to)), to)
        }
        XCTAssertFalse(Redirect.follows(from: nil, to: from))
        XCTAssertFalse(Redirect.follows(from: from, to: nil))
    }

    func testTheSessionsDelegateRefusesToFollowARedirectElsewhere() async throws {
        let other = try await Local("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
        let studio = try await Local("HTTP/1.1 307 Temporary Redirect\r\nLocation: http://127.0.0.1:\(other.port)/leak"
            + "\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        defer { other.stop(); studio.stop() }
        let session = URLSession(configuration: .ephemeral, delegate: PinningDelegate(pin: nil), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        var request = URLRequest(url: url("http://127.0.0.1:\(studio.port)/photos"))
        request.httpMethod = "POST"
        request.setValue("Bearer secret", forHTTPHeaderField: "Authorization")
        let (_, response) = try await session.upload(for: request, from: Data("a photograph".utf8))
        XCTAssertEqual((response as? HTTPURLResponse)?.statusCode, 307)
        XCTAssertTrue(other.requests.isEmpty, "\(other.requests)")
    }

    // MARK: Dropping a plain pairing

    func testAPlainPairingIsDroppedAndWhatItHeldStaysItsOwn() async throws {
        let store = defaults()
        let id = "run-plain-\(UUID().uuidString.prefix(8))"
        let image = try held(id)
        store.set("http://192.168.1.20:8710", forKey: Prefs.addressKey)
        store.set("http", forKey: Prefs.schemeKey)
        store.set("Mine", forKey: Prefs.studioNameKey)
        store.set(try JSONEncoder().encode(RunState(projectID: "p", projectName: "p", runID: id, withDepth: false)),
                  forKey: Prefs.runKey)
        var cancelled = false, forgotten = false
        PlainPairing.drop(token: "t", defaults: store, send: coordinator(), cancelTransport: { cancelled = true },
                          forgetToken: { forgotten = true })
        XCTAssertTrue(cancelled)
        XCTAssertTrue(forgotten)
        XCTAssertNil(store.data(forKey: Prefs.runKey))
        XCTAssertEqual(store.string(forKey: Prefs.addressKey), "192.168.1.20:8710")
        let record = try XCTUnwrap(RunRecord.load(runID: id))
        XCTAssertEqual(record.studio, "address:192.168.1.20:8710")
        XCTAssertEqual(record.studioName, "Mine")
        XCTAssertTrue(record.ended)
        XCTAssertTrue(FileManager.default.fileExists(atPath: image.path))
        XCTAssertTrue(try XCTUnwrap(PlainPairing.words(held: 1, defaults: store))
            .contains("1 photograph is waiting on this phone and is kept."))

        // Paired again, with another Studio: the run is offered, not sent.
        SendStudioStub.answer { _, _ in .init(body: "{}") }
        let queue = UploadQueue()
        queue.load(client: nil)
        queue.updateClient(SendStudioStub.client, studio: "sha256/new", studioName: "New")
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertEqual(queue.heldNote(runID: id), "made for Mine")
        XCTAssertTrue(FileManager.default.fileExists(atPath: image.path))
        XCTAssertFalse(SendStudioStub.asked.contains { $0.contains(id) }, "\(SendStudioStub.asked)")
    }

    func testAnEncryptedPairingIsLeftAlone() {
        let store = defaults()
        store.set("studio.local:8710", forKey: Prefs.addressKey)
        store.set("https", forKey: Prefs.schemeKey)
        PlainPairing.drop(token: "t", defaults: store, send: coordinator(), cancelTransport: { XCTFail("cancelled") },
                          forgetToken: { XCTFail("forgotten") })
        XCTAssertNil(PlainPairing.words(held: 3, defaults: store))
    }

    func testARunWithNoStudioLoadedUnpairedWaitsForSendHere() async throws {
        let id = "run-none-\(UUID().uuidString.prefix(8))"
        _ = try held(id)
        SendStudioStub.answer { _, _ in .init(body: "{}") }
        let queue = UploadQueue()
        queue.load(client: nil)
        queue.updateClient(SendStudioStub.client, studio: "sha256/new", studioName: "New")
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertNotNil(queue.heldNote(runID: id))
        XCTAssertFalse(SendStudioStub.asked.contains { $0.contains(id) }, "\(SendStudioStub.asked)")
    }

    func testNoClientForAnotherSchemeThanHTTPS() {
        let app = AppState()
        for address in ["http://192.168.1.20:8710", "ftp://studio.local"] {
            app.address = address
            XCTAssertNil(app.client, address)
        }
    }

    // MARK: A changed key

    func testACancelledRequestWithAnotherKeyIsAPinMismatch() {
        let delegate = PinningDelegate(pin: "sha256/pinned")
        let session = URLSession(configuration: .ephemeral, delegate: delegate, delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        func kind(abandoned: Bool = false) -> String {
            switch StudioClient.unreachable(URLError(.cancelled), session: session, abandoned: abandoned) {
            case .pinMismatch: return "pin"
            default: return "other"
            }
        }
        XCTAssertEqual(kind(), "other")
        delegate.saw("sha256/pinned")
        XCTAssertEqual(kind(), "other")
        delegate.saw("sha256/another")
        XCTAssertEqual(kind(), "pin")
        XCTAssertEqual(kind(abandoned: true), "other")
    }

    func testAChangedKeyStopsTheQueueAndOffersToPairAgain() {
        let line = StatusLine.of(captureError: nil, queueError: "x", pairingLost: true, freeBytes: .max, waiting: 1,
                                 keyChanged: true)
        XCTAssertEqual(line?.text, StudioError.pinMismatch.localizedDescription)
        XCTAssertEqual(line?.pairAgain, true)
    }

    func testTheQueueDoesNotAskAgainOnceTheKeyHasChanged() async throws {
        let id = "run-key-\(UUID().uuidString.prefix(8))"
        let image = try held(id, studio: "sha256/pinned")
        try Data("{}".utf8).write(to: image.deletingLastPathComponent().appendingPathComponent("meta.json"))
        let delegate = PinningDelegate(pin: "sha256/pinned")
        delegate.saw("sha256/another")
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [Cancelling.self]
        let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let before = Cancelling.asked
        let queue = UploadQueue(firstDelay: 0.01)
        queue.load(client: StudioClient(base: url("https://studio.test/api/v1"), token: "t", session: session),
                   studio: "sha256/pinned")
        for _ in 0..<200 where !queue.keyChanged { try await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertTrue(queue.keyChanged)
        queue.retryHeld()
        try await Task.sleep(nanoseconds: 200_000_000)
        // Other records of the host app's queue folder may be there; one request in all, then none.
        XCTAssertEqual(Cancelling.asked - before, 1)
        XCTAssertTrue(FileManager.default.fileExists(atPath: image.path))
    }

    // MARK: The demo

    func testADemoPhotographLeftByAnEndedAppIsRemovedAtLaunch() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent("queue-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: base) }
        for name in ["demo-1234/000001", "run-real/000001"] {
            try FileManager.default.createDirectory(at: base.appendingPathComponent(name), withIntermediateDirectories: true)
        }
        DemoQueue.sweep(base: base)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: base.path), ["run-real"])
    }

    func testSettingsChangedInTheDemoArePutBack() {
        let store = defaults()
        store.set(0.5, forKey: Prefs.rateKey)
        DemoPrefs.keep(store)
        store.set(2.0, forKey: Prefs.rateKey)
        store.set(true, forKey: Prefs.uploadLaterKey)
        DemoPrefs.restore(store)
        XCTAssertEqual(store.double(forKey: Prefs.rateKey), 0.5)
        XCTAssertNil(store.object(forKey: Prefs.uploadLaterKey))
    }

    func testLeavingTheDemoDuringACaptureLeavesNothingRunningOrKept() async throws {
        let app = AppState()
        try XCTSkipIf(app.isPaired, "a paired phone has no demo")
        app.enterDemo()
        app.enter(app.projects[0])
        await app.startCapture()
        let runID = try await app.openRun()
        made.append(runID)
        let demoQueue = app.queue
        demoQueue.captureBegan(runID: runID)
        app.leaveDemo()
        // The photograph being written stays with the demo's queue, which removes it.
        let dir = QueuedPhoto.dir(runID: runID, index: 1)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let photo = QueuedPhoto(dir: dir, index: 1, format: .jpeg)
        try Data([0xff, 0xd8]).write(to: photo.imageURL)
        demoQueue.enqueue(photo)
        demoQueue.captureEnded(runID: runID)
        XCTAssertNil(app.run)
        XCTAssertEqual(app.stage, .pair)
        XCTAssertFalse(FileManager.default.fileExists(atPath: dir.path))
        XCTAssertEqual(Sends.queue.capturing(runID: runID), 0)
        do {
            _ = try await app.openRun()
            XCTFail("a run was opened after the demo")
        } catch {}
    }
}
