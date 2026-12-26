import XCTest
@testable import Recce

/// A Studio for one send: files are taken as the rule says, and so is each finish.
final class SendStudioStub: URLProtocol, @unchecked Sendable {
    struct Say {
        var status = 200
        var body = #"{"photo_id": "a", "sha256": "0", "bytes": 1, "status": "verified"}"#
    }

    private static let lock = NSLock()
    nonisolated(unsafe) private static var rule: @Sendable (String, Int) -> Say? = { _, _ in Say() }
    nonisolated(unsafe) private static var log: [String] = []

    /// `rule` gets the method and path, and how many times they have been asked; nil refuses the connection.
    static func answer(_ new: @escaping @Sendable (String, Int) -> Say?) {
        lock.withLock { rule = new; log = [] }
    }

    static var asked: [String] { lock.withLock { log } }

    static var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [SendStudioStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        var path = request.url!.path.replacingOccurrences(of: "/api/v1/projects/p/", with: "")
            .replacingOccurrences(of: "/api/v1/", with: "")
        if let query = request.url!.query { path += "?" + query }
        let key = "\(request.httpMethod ?? "GET") \(path)"
        let say: Say? = Self.lock.withLock {
            Self.log.append(key)
            return Self.rule(key, Self.log.filter { $0 == key }.count)
        }
        guard let say else {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: say.status, httpVersion: "HTTP/1.1",
                                       headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(say.body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    static func usual(_ key: String) -> Say {
        if key == "POST uploads" { return Say(body: #"{"run_id": "r1"}"#) }
        if key.hasPrefix("POST uploads/r1/finish") { return Say(body: #"{"photos": 2}"#) }
        return Say()
    }
}

@MainActor
final class KeptBodyTests: XCTestCase {
    private var dir: URL!
    private var app: SendHarness!

    override func setUp() async throws {
        SendStudioStub.answer { key, _ in SendStudioStub.usual(key) }
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        app = SendHarness(client: SendStudioStub.client)
    }

    override func tearDown() async throws {
        app.remove()
        try? FileManager.default.removeItem(at: dir)
    }

    /// Library photographs: nothing can read them again after a relaunch.
    private func library(_ count: Int) throws -> [PhotoSource] {
        try (1...count).map { i in
            let url = dir.appendingPathComponent("lib-\(i).jpg")
            try Data([UInt8(i)]).write(to: url)
            return PhotoSource(label: "Photograph \(i)", libraryID: "asset-\(i)", offered: ["public.jpeg"]) {
                OutgoingFile(url: url, filename: "lib-\(i).jpg")
            }
        }
    }

    private var bodies: Set<Int> { app.store.bodyIndices(sendID: app.record?.id ?? "") }

    func testABodyStaysUntilTheFinishConfirmsIt() async throws {
        await app.start(try library(2))
        await app.answer()
        XCTAssertEqual(app.record?.sent, 1)
        XCTAssertEqual(bodies, [1, 2], "the file's own 200 is not the word to delete it on")
        await app.run()
        XCTAssertEqual(app.record?.isDone, true)
        XCTAssertEqual(bodies, [])
    }

    /// The app ends after the last file and before the finish was answered; the Studio then lacks one.
    func testAfterACrashBeforeTheFinishWhatTheStudioLacksGoesAgainFromTheKeptBody() async throws {
        SendStudioStub.answer { key, _ in key.hasPrefix("POST uploads/r1/finish") ? nil : SendStudioStub.usual(key) }
        await app.send(try library(2))
        XCTAssertEqual(app.record?.isDone, false)
        XCTAssertEqual(bodies, [1, 2])
        SendStudioStub.answer { key, time in
            if key == "POST uploads/r1/finish", time == 1 {
                return .init(status: 409, body: #"{"detail": {"message": "1 missing", "missing": 1, "missing_indices": [1]}}"#)
            }
            return SendStudioStub.usual(key)
        }
        await app.relaunch()
        XCTAssertEqual(app.transport.handed.map(\.index), [1])
        await app.run()
        XCTAssertEqual(app.record?.sent, 2)
        XCTAssertEqual(app.record?.isDone, true)
        XCTAssertEqual(app.report.notSent, [])
        XCTAssertEqual(bodies, [])
    }

    func testWhatIsKeptIsCounted() async throws {
        await app.start(try library(2))
        XCTAssertEqual(app.coordinator.keptBodies.count, 0, "not yet sent")
        await app.answer()
        XCTAssertEqual(app.coordinator.keptBodies.count, 1)
        XCTAssertGreaterThan(app.coordinator.keptBodies.bytes, 0)
        await app.run()
        XCTAssertEqual(app.coordinator.keptBodies.count, 0)
    }

    func testKeptBodiesGiveWayOnlyForRoomTheReadableOnesFirst() {
        let kept = [KeptBody(index: 1, bytes: 100, rereadable: false), KeptBody(index: 2, bytes: 100, rereadable: true),
                    KeptBody(index: 3, bytes: 100, rereadable: false)]
        XCTAssertEqual(KeptBody.toDrop(kept, free: 500, need: 400), [])
        XCTAssertEqual(KeptBody.toDrop(kept, free: 350, need: 400), [2])
        XCTAssertEqual(KeptBody.toDrop(kept, free: 250, need: 400), [2, 1])
        XCTAssertEqual(KeptBody.toDrop(kept, free: 0, need: 400), [], "dropping all would not be enough")
    }

    private static let full = #"""
    {"detail": "the Studio's disk is too full for this upload", "unfinished_bytes": 2500000000,
     "unfinished_uploads": [{"upload_id": "old1", "project_id": "p", "bytes": 1500000000, "at": "2026-12-24T10:00:00Z"},
                            {"upload_id": "old2", "project_id": "q", "bytes": 1000000000, "at": "2026-12-25T10:00:00Z"},
                            {"upload_id": "r1", "project_id": "p", "bytes": 5, "at": "2026-12-25T11:00:00Z"}]}
    """#

    func testAFullStudioIsSaidAndNothingIsClearedWithoutTheTap() async throws {
        SendStudioStub.answer { key, time in
            if key == "POST uploads/r1/files", time == 1 { return .init(status: 507, body: Self.full) }
            return SendStudioStub.usual(key)
        }
        await app.start(try library(2))
        await app.run()
        XCTAssertEqual(app.record?.full?.uploads.map(\.uploadId), ["old1", "old2"], "the current one is left out")
        XCTAssertEqual(app.record?.isDone, false)
        XCTAssertNil(app.record?.note, "nothing goes on by itself while it waits")
        XCTAssertTrue(app.transport.pending.isEmpty)
        // The number is written as the phone's region writes it.
        let held = ByteCountFormatter.string(fromByteCount: 2_500_000_000, countStyle: .file)
        XCTAssertEqual(app.record?.full?.words, "2 unfinished uploads from this phone hold \(held) there.")
        XCTAssertFalse(SendStudioStub.asked.contains { $0.hasPrefix("DELETE") || $0.contains("finish") })
        await app.relaunch()
        XCTAssertNotNil(app.record?.full, "a relaunch still waits for the tap")
        XCTAssertTrue(app.transport.handed.isEmpty)
        await app.coordinator.clearUnfinished()
        await app.coordinator.settle()
        await app.run()
        XCTAssertEqual(SendStudioStub.asked.filter { $0.hasPrefix("DELETE") },
                       ["DELETE uploads/old1", "DELETE projects/q/uploads/old2"])
        XCTAssertNil(app.record?.full)
        XCTAssertEqual(app.record?.sent, 2)
        XCTAssertEqual(app.record?.isDone, true)
    }

    func testAFullStudioWithNothingOfThisPhonesStopsAsBefore() async throws {
        SendStudioStub.answer { key, _ in
            key == "POST uploads/r1/files" ? .init(status: 507, body: #"{"detail": "the Studio's disk is full"}"#)
                : SendStudioStub.usual(key)
        }
        await app.send(try library(1))
        XCTAssertNil(app.record?.full)
        XCTAssertNotNil(app.record?.stopped)
    }
}

@MainActor
final class EmptyRunTests: XCTestCase {
    private let queue = UploadQueue()
    private var made: [String] = []

    override func tearDown() async throws {
        queue.stop()
        for id in made { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
    }

    private func emptyRun() -> String {
        let id = "run-empty-\(UUID().uuidString.prefix(8))"
        made.append(id)
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date()))
        return id
    }

    private func discard(_ id: String) async throws {
        queue.discard(runID: id)
        queue.updateClient(SendStudioStub.client)
        for _ in 0..<300 where queue.isSending { try await Task.sleep(nanoseconds: 10_000_000) }
    }

    func testARunWithNothingInItIsDeletedAtTheStudio() async throws {
        SendStudioStub.answer { _, _ in .init(body: "{}") }
        let id = emptyRun()
        XCTAssertTrue(queue.isUntouched(runID: id))
        try await discard(id)
        XCTAssertEqual(SendStudioStub.asked, ["DELETE runs/\(id)"])
        XCTAssertNil(queue.record(id))
    }

    func testAnOlderStudioGetsItEndedInstead() async throws {
        for status in [403, 404, 405, 409] {
            SendStudioStub.answer { key, _ in
                key.hasPrefix("DELETE") ? .init(status: status, body: #"{"detail": "no"}"#) : .init(body: "{}")
            }
            let id = emptyRun()
            try await discard(id)
            XCTAssertEqual(SendStudioStub.asked, ["DELETE runs/\(id)", "POST runs/\(id)/end"], "\(status)")
            XCTAssertNil(queue.record(id), "\(status)")
        }
    }
}
