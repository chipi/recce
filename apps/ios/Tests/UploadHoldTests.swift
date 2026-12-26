import XCTest

@testable import Recce

/// Answers every request as the test says, and keeps the paths asked for.
private final class QueueStub: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var rule: @Sendable (String) -> (Int, String) = { _ in (500, "") }
    nonisolated(unsafe) private static var log: [String] = []

    static func answer(_ new: @escaping @Sendable (String) -> (Int, String)) {
        lock.withLock { rule = new; log = [] }
    }

    static var asked: [String] { lock.withLock { log } }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let path = request.url!.path.replacingOccurrences(of: "/api/v1/", with: "")
        let (status, body) = Self.lock.withLock { Self.log.append(path); return Self.rule(path) }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

/// A run waits only because the Studio answered 404 to one of its requests; it is tried again when the open
/// catalog changes, on re-pairing, at launch and in the foreground.
@MainActor
final class UploadHoldTests: XCTestCase {
    private let queue = UploadQueue()
    private var made: [String] = []
    private var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [QueueStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    override func tearDown() async throws {
        queue.stop()
        for id in made { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
    }

    /// A run with its photographs on disk and in the queue; nothing is sent until `send()`.
    private func run(_ project: String, catalog: String?, photos: Int = 2, ended: Bool = true,
                     age: TimeInterval = 0) throws -> String {
        let id = "run-hold-\(UUID().uuidString.prefix(8))"
        made.append(id)
        var record = RunRecord(projectID: project, projectName: project, runID: id,
                               startedAt: Date(timeIntervalSinceNow: -age))
        record.catalogID = catalog
        record.catalogName = catalog.map { "Name of \($0)" }
        queue.begin(record)
        for index in stride(from: 1, through: photos, by: 1) {
            let dir = QueuedPhoto.dir(runID: id, index: index)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            try Data([1, 2, 3]).write(to: dir.appendingPathComponent("image.jpg"))
            try Data("{}".utf8).write(to: dir.appendingPathComponent("meta.json"))
            queue.enqueue(QueuedPhoto(dir: dir, index: index, format: .jpeg))
        }
        if ended { queue.end(runID: id) }
        return id
    }

    private func send() async throws {
        queue.updateClient(client)
        try await settle()
    }

    private func settle() async throws {
        for _ in 0..<500 where queue.isSending { try await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertFalse(queue.isSending, "the queue did not come to rest")
    }

    private func entries(_ run: String) -> [String] {
        ((try? FileManager.default.contentsOfDirectory(atPath: QueuedPhoto.root(runID: run).path)) ?? []).sorted()
    }

    private let whole = ["000001", "000002", "run.json"]

    /// Takes every photograph and every end.
    nonisolated private static func accept(_ path: String) -> (Int, String) {
        path.hasSuffix("/photos")
            // The files as the Studio lists them: the three bytes the helper writes.
            ? (202, #"{"photo_id": "p.jpg", "sha256": "\#(UUID().uuidString)", "files": [{"role": "image", "status": "verified", "sha256": "039058c6f2c0cb492c533b0a4d14ef77cc0f78abccced5287d84a1a2011cfb81"}]}"#)
            : (200, "{}")
    }

    nonisolated private static let noProject = (404, #"{"detail": "no project prj-a"}"#)
    nonisolated private static let noRun = (404, #"{"detail": "no run run-x"}"#)

    private func photos(_ project: String, _ run: String, _ count: Int = 1) -> [String] {
        Array(repeating: "projects/\(project)/runs/\(run)/photos", count: count)
    }

    func testARunOfAnotherCatalogIsSentWhenTheStudioTakesIt() async throws {
        QueueStub.answer { Self.accept($0) }
        queue.openCatalog("cat-b")
        let id = try run("prj-a", catalog: "cat-a")
        try await send()
        XCTAssertEqual(entries(id), [])
        XCTAssertNil(queue.record(id))
        XCTAssertEqual(QueueStub.asked, photos("prj-a", id, 2) + ["projects/prj-a/runs/\(id)/end"])
    }

    func testAProjectTheStudioDoesNotFindHoldsTheRun() async throws {
        QueueStub.answer { _ in Self.noProject }
        let id = try run("prj-a", catalog: nil)
        try await send()
        XCTAssertEqual(entries(id), whole)
        XCTAssertEqual(queue.rejected, 0)
        XCTAssertEqual(QueueStub.asked.count, 1)
        XCTAssertEqual(queue.stored().first { $0.id == id }?.waiting, 2)
    }

    func testARunTheStudioDoesNotFindIsHeldNotRejected() async throws {
        QueueStub.answer { _ in Self.noRun }
        let id = try run("prj-a", catalog: nil)
        try await send()
        XCTAssertEqual(entries(id), whole)
        XCTAssertEqual(queue.stored().first { $0.id == id }?.rejected, 0)
        XCTAssertEqual(QueueStub.asked.count, 1)
        queue.deleteRejected()
        XCTAssertEqual(entries(id), whole)
    }

    func testAHeldRunDoesNotBlockAnotherRun() async throws {
        QueueStub.answer { $0.hasPrefix("projects/prj-a/") ? Self.noProject : Self.accept($0) }
        let held = try run("prj-a", catalog: "cat-a", age: 60)
        let other = try run("prj-b", catalog: "cat-a")
        try await send()
        XCTAssertEqual(entries(held), whole)
        XCTAssertNil(queue.record(other))
        XCTAssertEqual(QueueStub.asked, photos("prj-a", held) + photos("prj-b", other, 2)
                       + ["projects/prj-b/runs/\(other)/end"])
    }

    func testAHeldRunIsTriedAgainOnlyWhenTheOpenCatalogChanges() async throws {
        QueueStub.answer { _ in Self.noProject }
        queue.openCatalog("cat-b")
        let id = try run("prj-a", catalog: "cat-a")
        try await send()
        XCTAssertEqual(QueueStub.asked.count, 1)

        queue.openCatalog("cat-b")
        try await settle()
        XCTAssertEqual(QueueStub.asked.count, 1, "the same catalog is no reason to ask again")

        queue.openCatalog("cat-c")
        try await settle()
        XCTAssertEqual(QueueStub.asked.count, 2, "one request per change")
        XCTAssertEqual(entries(id), whole)

        QueueStub.answer { Self.accept($0) }
        queue.openCatalog("cat-a")
        try await settle()
        XCTAssertEqual(entries(id), [])
        XCTAssertNil(queue.record(id))
    }

    func testAHeldRunIsTriedAgainByANewClient() async throws {
        QueueStub.answer { _ in Self.noRun }
        let id = try run("prj-a", catalog: nil)
        try await send()
        QueueStub.answer { Self.accept($0) }
        try await send()
        XCTAssertNil(queue.record(id))
    }

    /// The catalog changes back while the refused request is on its way: no later change would retry it.
    func testA404OvertakenByACatalogChangeIsTriedAgain() async throws {
        queue.openCatalog("cat-b")
        let id = try run("prj-a", catalog: "cat-a")
        let queue = self.queue
        let first = NSLock()
        nonisolated(unsafe) var refused = false
        QueueStub.answer { path in
            let refuse = first.withLock { () -> Bool in
                defer { refused = true }
                return !refused
            }
            guard refuse else { return Self.accept(path) }
            DispatchQueue.main.sync { MainActor.assumeIsolated { queue.openCatalog("cat-a") } }
            return Self.noProject
        }
        try await send()
        XCTAssertEqual(entries(id), [])
        XCTAssertNil(queue.record(id))
    }

    func testARecordDecodesWithAndWithoutTheCatalog() throws {
        let old = #"{"projectID": "prj-a", "projectName": "A", "runID": "r", "startedAt": 0, "ended": true, "acknowledged": []}"#
        let without = try JSONDecoder().decode(RunRecord.self, from: Data(old.utf8))
        XCTAssertNil(without.catalogID)
        XCTAssertNil(without.catalogName)

        var record = without
        record.catalogID = "cat-a"
        record.catalogName = "Weddings"
        let with = try JSONDecoder().decode(RunRecord.self, from: JSONEncoder().encode(record))
        XCTAssertEqual(with, record)
    }

    func testAHeldRunIsTriedAgainInTheForeground() async throws {
        QueueStub.answer { _ in Self.noProject }
        let id = try run("prj-a", catalog: nil)
        try await send()
        queue.retryHeld()
        try await settle()
        XCTAssertEqual(QueueStub.asked.count, 2, "one request per retry")
        QueueStub.answer { Self.accept($0) }
        queue.retryHeld()
        try await settle()
        XCTAssertNil(queue.record(id))
    }

    func testTheWordingOfAHeldRun() {
        let notFound = "waits: the Studio does not find it"
        XCTAssertEqual(UploadQueue.heldWording(catalogID: "cat-a", catalogName: "Weddings", open: "cat-b"),
                       "waits for the Studio to open Weddings")
        XCTAssertEqual(UploadQueue.heldWording(catalogID: "cat-a", catalogName: "Weddings", open: "cat-a"), notFound)
        XCTAssertEqual(UploadQueue.heldWording(catalogID: nil, catalogName: nil, open: "cat-b"), notFound)
    }

    func testTheCurrentRunAndTheStoredRunsSayTheyAreHeld() async throws {
        QueueStub.answer { _ in Self.noRun }
        queue.openCatalog("cat-b")
        let id = try run("prj-a", catalog: "cat-a", ended: false)
        queue.resume(runID: id)
        try await send()
        XCTAssertEqual(queue.heldCurrent, "The Studio changed catalog: photographs stay on the phone")
        XCTAssertEqual(queue.stored().first { $0.id == id }?.held, "waits for the Studio to open Name of cat-a")

        queue.openCatalog("cat-a")
        try await settle()
        XCTAssertEqual(queue.heldCurrent, "Not found by the Studio: photographs stay on the phone")

        queue.end(runID: id)
        XCTAssertNil(queue.heldCurrent)
        XCTAssertEqual(queue.heldElsewhere, "waits: the Studio does not find it")
    }

    func testTheRunStartAnswerWithAndWithoutTheCatalog() async throws {
        let header = RunHeader(withDepth: false)
        QueueStub.answer { _ in (200, #"{"run_id": "run-1", "catalog": {"id": "cat-b", "name": "Weddings"}}"#) }
        let told = try await client.startRun(projectID: "prj-a", device: "d", header: header)
        XCTAssertEqual(told.runId, "run-1")
        XCTAssertEqual(told.catalog, OpenCatalog(id: "cat-b", name: "Weddings"))

        QueueStub.answer { _ in (200, #"{"run_id": "run-2"}"#) }
        let older = try await client.startRun(projectID: "prj-a", device: "d", header: header)
        XCTAssertEqual(older.runId, "run-2")
        XCTAssertNil(older.catalog)
    }

    func testARefusedPhotographIsStillParked() async throws {
        QueueStub.answer { $0.hasSuffix("/photos") ? (422, #"{"detail": "bad"}"#) : (200, "{}") }
        let id = try run("prj-a", catalog: nil, photos: 1, ended: false)
        try await send()
        XCTAssertEqual(entries(id), ["000001.rejected", "run.json"])
        XCTAssertEqual(queue.rejected, 1)
    }

    /// The Studio refused the photographs and then ended the run without them: they are the only copies.
    func testAnEndedRunKeepsTheRejectedPhotographsUntilTheyAreDeleted() async throws {
        QueueStub.answer { $0.hasSuffix("/photos") ? (422, #"{"detail": "bad"}"#) : (200, #"{"ok": true}"#) }
        let id = try run("prj-a", catalog: nil)
        try await send()
        XCTAssertEqual(entries(id), ["000001.rejected", "000002.rejected", "run.json"])
        XCTAssertEqual(queue.stored().first { $0.id == id }?.rejected, 2)

        try await send()
        XCTAssertEqual(QueueStub.asked.filter { $0.hasSuffix("/end") }.count, 1, "ended once")

        queue.deleteRejected()
        XCTAssertEqual(entries(id), [])
        XCTAssertNil(queue.record(id))
    }

    func testARefusedEndKeepsTheRejectedPhotographsUntilTheyAreDeleted() async throws {
        QueueStub.answer { $0.hasSuffix("/photos") ? (422, #"{"detail": "bad"}"#) : (409, #"{"detail": "differs"}"#) }
        let id = try run("prj-a", catalog: nil)
        try await send()
        XCTAssertEqual(entries(id), ["000001.rejected", "000002.rejected", "run.json"])
        XCTAssertTrue(queue.lastError?.contains("could not be ended") == true)
        let stored = queue.stored().first { $0.id == id }
        XCTAssertEqual(stored?.rejected, 2)
        XCTAssertEqual(stored?.waiting, 0)

        try await send()
        XCTAssertEqual(QueueStub.asked.filter { $0.hasSuffix("/end") }.count, 1, "not asked again")
        XCTAssertEqual(RunRecord.load(runID: id)?.endRefused, true, "nor after a relaunch")

        queue.deleteRejected()
        XCTAssertEqual(entries(id), [])
        XCTAssertNil(queue.record(id))
    }

    func testARefusedEndOfARunWithNothingLeftCleansItUp() async throws {
        QueueStub.answer { _ in (409, #"{"detail": "differs"}"#) }
        let id = try run("prj-a", catalog: nil, photos: 0)
        try await send()
        XCTAssertEqual(entries(id), [])
        XCTAssertNil(queue.record(id))
    }
    /// Every photograph is at the Studio and the end gets 404: the run is kept and ended later.
    func testASentRunWhoseEndIsNotFoundIsKeptToBeEndedLater() async throws {
        for answer in [Self.noProject, Self.noRun] {
            QueueStub.answer { _ in answer }
            let id = try run("prj-a", catalog: nil, photos: 0)
            try await send()
            XCTAssertNotNil(queue.record(id), answer.1)
            XCTAssertEqual(entries(id), ["run.json"], answer.1)
            XCTAssertNil(queue.record(id)?.endRefused, answer.1)
        }
    }

    func testAHeldRunDoesNotStopTheCapture() {
        XCTAssertTrue(CaptureController.mayTake(later: false, waiting: 5, held: false))
        XCTAssertFalse(CaptureController.mayTake(later: false, waiting: 6, held: false))
        XCTAssertTrue(CaptureController.mayTake(later: false, waiting: 40, held: true))
        XCTAssertTrue(CaptureController.mayTake(later: true, waiting: 40, held: false))
    }
}
