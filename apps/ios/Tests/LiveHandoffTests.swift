import XCTest

@testable import Recce

/// Answers each request as the test says (nil: the connection is lost) and keeps the paths asked for.
private final class HandoffStub: URLProtocol, @unchecked Sendable {
    typealias Rule = @Sendable (_ path: String) -> (Int, String)?
    private static let lock = NSLock()
    nonisolated(unsafe) private static var rule: Rule = { _ in nil }
    nonisolated(unsafe) private static var log: [String] = []

    nonisolated(unsafe) private static var hung: [HandoffStub] = []

    static func answer(_ new: @escaping Rule) { lock.withLock { rule = new; log = []; hung = [] } }
    static var asked: [String] { lock.withLock { log } }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let path = request.url!.path.replacingOccurrences(of: "/api/v1/projects/p/", with: "")
        let rule = Self.lock.withLock { Self.log.append(path); return Self.rule }
        // No answer: the request hangs, as one in flight does, until the test releases it.
        guard let reply = rule(path) else { return Self.lock.withLock { Self.hung.append(self) } }
        give(reply)
    }

    /// Answers the requests left hanging that are still wanted.
    static func release(_ reply: (Int, String)) {
        let waiting = lock.withLock { () -> [HandoffStub] in
            defer { hung = [] }
            return hung
        }
        for stub in waiting { stub.give(reply) }
    }

    override func stopLoading() { Self.lock.withLock { Self.hung.removeAll { $0 === self } } }

    private func give(_ reply: (Int, String)) {
        let (status, text) = reply
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(text.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

private let picture = Data([1, 2, 3])
private let pictureSha = FrameEncoder.sha256(picture)

private func took(_ sha: String = pictureSha) -> (Int, String) {
    (202, #"{"photo_id": "000001.jpeg", "sha256": "\#(pictureSha)", "files": [{"role": "image", "sha256": "\#(sha)", "status": "verified"}]}"#)
}

private func answer(_ reply: (Int, String)) -> TransportResult { .answer(reply.0, Data(reply.1.utf8)) }

@MainActor
final class LiveHandoffTests: XCTestCase {
    private var transport: FakeTransport!
    private var queue: UploadQueue!
    private var made: [String] = []
    private var inFront = true
    private var free: Int64 = 1_000_000_000_000
    private var borrowed = 0, givenBack = 0

    override func setUp() async throws {
        HandoffStub.answer { _ in nil }
        inFront = true
        queue = make()
    }

    override func tearDown() async throws {
        queue.stop()
        for id in made { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
    }

    private var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [HandoffStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    private func make(surviving: [TransportTask] = [], window: PreparationWindow = PreparationWindow(),
                      firstDelay: TimeInterval = 0.01) -> UploadQueue {
        transport = FakeTransport(session: client.session)
        transport.surviving = surviving
        let host = SendHost(isInFront: { [weak self] in self?.inFront ?? true },
                            freeBytes: { [weak self] in self?.free ?? 0 },
                            borrowTime: { [weak self] in
                                self?.borrowed += 1
                                return { self?.givenBack += 1 }
                            })
        return UploadQueue(firstDelay: firstDelay, transport: transport, host: host,
                           policy: RetryPolicy(delays: [0, 0, 0]), window: window)
    }

    /// A run with its photographs queued, the first of them in flight in front.
    private func run(_ photos: Int = 2, ended: Bool = false) async throws -> String {
        let id = "run-handoff-\(UUID().uuidString.prefix(8))"
        made.append(id)
        queue.updateClient(client)
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date()))
        for index in 1...photos {
            let dir = QueuedPhoto.dir(runID: id, index: index)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            try picture.write(to: dir.appendingPathComponent("image.jpg"))
            try Data(#"{"index": \#(index)}"#.utf8).write(to: dir.appendingPathComponent("meta.json"))
            queue.enqueue(QueuedPhoto(dir: dir, index: index, format: .jpeg))
        }
        if ended { queue.end(runID: id) }
        try await Task.sleep(nanoseconds: 50_000_000)
        return id
    }

    private func leave() async {
        inFront = false
        queue.leave()
        await queue.settleHandover()
    }

    private func answerNext() async {
        _ = await transport.answerNext()
        await queue.settleHandover()
    }

    private func settle() async throws {
        for _ in 0..<500 where queue.isSending { try await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertFalse(queue.isSending, "the queue did not come to rest")
    }

    private func entries(_ run: String) -> [String] {
        ((try? FileManager.default.contentsOfDirectory(atPath: QueuedPhoto.root(runID: run).path)) ?? []).sorted()
    }

    private func task(_ at: Int) -> TransportTask { transport.pending[at].task }

    func testLeavingHandsOverEveryUnsentPhotographTheOneInFlightToo() async throws {
        let id = try await run(3)
        XCTAssertEqual(HandoffStub.asked, ["runs/\(id)/photos"])
        await leave()
        XCTAssertEqual(transport.handed.map(\.index), [1, 2, 3])
        XCTAssertEqual(Set(transport.handed.map(\.sendID)), ["live:\(id)"])
        XCTAssertEqual(transport.handed[0].url.path, "/api/v1/projects/p/runs/\(id)/photos")
        XCTAssertEqual(transport.handed[0].token, "t")
        let body = try String(decoding: Data(contentsOf: transport.handed[0].body), as: UTF8.self)
        XCTAssertTrue(body.contains(pictureSha))
        // Nothing is gone before the Studio vouches for it.
        XCTAssertEqual(entries(id), ["000001", "000002", "000003", "run.json"])
        XCTAssertEqual(queue.waiting, 3)
    }

    func testAPhotographTakenWhileAwayIsHandedOverToo() async throws {
        let id = try await run(1)
        await leave()
        let dir = QueuedPhoto.dir(runID: id, index: 2)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try picture.write(to: dir.appendingPathComponent("image.jpg"))
        try Data("{}".utf8).write(to: dir.appendingPathComponent("meta.json"))
        queue.enqueue(QueuedPhoto(dir: dir, index: 2, format: .jpeg))
        await queue.settleHandover()
        XCTAssertEqual(transport.handed.map(\.index), [1, 2])
    }

    func testOnlyAsManyBodiesAreWrittenAsThereIsRoomFor() async throws {
        free = 0
        let id = try await run(2)
        await leave()
        XCTAssertTrue(transport.handed.isEmpty)
        XCTAssertEqual(entries(id), ["000001", "000002", "run.json"])
    }

    func testAnswersDeleteOnlyWhatTheStudioVouchesFor() async throws {
        let id = try await run(2)
        await leave()
        transport.onComplete?(task(0), answer(took()))
        transport.onComplete?(task(1), answer(took("beef")))
        await queue.settleHandover()
        XCTAssertEqual(entries(id), ["000002", "run.json"])
        XCTAssertEqual(queue.record(id)?.acknowledged, [pictureSha])
        XCTAssertEqual(transport.handed.map(\.index), [1, 2, 2])
    }

    func testAnAnswerDeliveredAfterARelaunchIsWrittenDownAndNothingIsHandedTwice() async throws {
        let id = try await run(3, ended: true)
        await leave()
        let before = transport.pending.map(\.task)
        queue.stop()
        HandoffStub.answer { _ in nil }

        queue = make(surviving: [before[1], before[2]])
        queue.load(client: client)
        // The first task's answer was still on its way when the system was asked for its tasks.
        await queue.settleHandover()
        XCTAssertTrue(transport.handed.isEmpty)
        transport.onComplete?(before[0], answer(took()))
        HandoffStub.answer { _ in (200, #"{"ok": true}"#) }
        await queue.delivered()
        XCTAssertTrue(transport.handed.isEmpty)
        XCTAssertTrue(HandoffStub.asked.isEmpty)
        XCTAssertEqual(entries(id), ["000002", "000003", "run.json"])
        XCTAssertEqual(RunRecord.load(runID: id)?.acknowledged, [pictureSha])
        XCTAssertEqual(RunRecord.load(runID: id)?.ledger?.map(\.id), ["000001.jpeg", "000002.jpeg", "000003.jpeg"])

        transport.onComplete?(before[1], answer(took()))
        transport.onComplete?(before[2], answer(took()))
        await queue.delivered()
        XCTAssertEqual(HandoffStub.asked, ["runs/\(id)/end"], "the run ends once its last answer is in")
        XCTAssertNil(queue.record(id))
        XCTAssertEqual(entries(id), [])
    }

    func testANotFoundWhileAwayHoldsTheRunAndDeletesNothing() async throws {
        let id = try await run(2, ended: true)
        await leave()
        HandoffStub.answer { _ in (404, #"{"detail": "no run"}"#) }
        await answerNext()
        await answerNext()
        XCTAssertEqual(transport.handed.count, 2)
        XCTAssertEqual(entries(id), ["000001", "000002", "run.json"])
        XCTAssertNotNil(queue.heldNote(runID: id))
        XCTAssertEqual(queue.rejected, 0)
        XCTAssertFalse(HandoffStub.asked.contains { $0.hasSuffix("/end") })
    }

    func testARefusedPhotographIsParkedWithoutItsBody() async throws {
        let id = try await run(1)
        await leave()
        transport.onComplete?(task(0), answer((422, #"{"detail": "not a picture"}"#)))
        XCTAssertEqual(entries(id), ["000001.rejected", "run.json"])
        XCTAssertEqual(queue.rejected, 1)
        let parked = QueuedPhoto.root(runID: id).appendingPathComponent("000001.rejected")
        XCTAssertFalse(FileManager.default.fileExists(atPath: parked.appendingPathComponent("upload.body").path))
    }

    func testAPhotographThatStaysDamagedIsSentThreeMoreTimesThenKept() async throws {
        let id = try await run(1)
        await leave()
        HandoffStub.answer { _ in
            (422, #"{"detail": {"code": "hash_mismatch", "message": "the image arrived damaged"}}"#)
        }
        while !transport.pending.isEmpty { await answerNext() }
        XCTAssertEqual(transport.handed.count, 4)
        XCTAssertEqual(entries(id), ["000001.damaged", "run.json"])
    }

    func testAnUnreachableStudioIsTriedThreeMoreTimesThenLeftForTheFront() async throws {
        let id = try await run(1)
        await leave()
        for _ in 0..<6 {
            guard !transport.pending.isEmpty else { break }
            transport.onComplete?(task(transport.pending.count - 1), .failed(.unreachable("away")))
            transport.cancel([task(0)])
            await queue.settleHandover()
        }
        XCTAssertEqual(transport.handed.count, 4)
        XCTAssertNotNil(transport.handed.last?.earliest)
        XCTAssertEqual(entries(id), ["000001", "run.json"])
    }

    func testComingBackCallsTheTasksOffAndSendsInFrontCountingEachOnce() async throws {
        let id = try await run(2)
        await leave()
        let first = task(0)
        HandoffStub.answer { _ in took() }
        inFront = true
        queue.comeBack()
        XCTAssertTrue(transport.pending.isEmpty)
        XCTAssertEqual(transport.cancelled.count, 2)
        try await settle()
        XCTAssertEqual(queue.sent, 2)
        // The called-off task had arrived all the same, and says so afterwards.
        transport.onComplete?(first, answer(took()))
        XCTAssertEqual(queue.sent, 2)
        XCTAssertEqual(queue.record(id)?.acknowledged, [pictureSha])
        XCTAssertEqual(entries(id), ["run.json"])
    }

    func testTheCalledOffTasksFailureDoesNotCountAgainstTheNextHandover() async throws {
        _ = try await run(1)
        await leave()
        let first = task(0)
        inFront = true
        queue.comeBack()
        await leave()
        transport.onComplete?(first, .failed(.unreachable("cancelled")))
        await queue.settleHandover()
        XCTAssertEqual(transport.handed.count, 2)
        XCTAssertNotEqual(transport.handed[0].serial, transport.handed[1].serial)
    }

    private func hasBody(_ run: String, _ index: Int) -> Bool {
        FileManager.default.fileExists(atPath: body(run, index).path)
    }

    private func body(_ run: String, _ index: Int) -> URL {
        QueuedPhoto.dir(runID: run, index: index).appendingPathComponent("upload.body")
    }

    private func wait(_ done: () -> Bool) async throws {
        for _ in 0..<500 where !done() { try await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertTrue(done())
    }

    /// A photograph on disk that nothing queued.
    private func files(_ run: String, _ index: Int) throws {
        let dir = QueuedPhoto.dir(runID: run, index: index)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try picture.write(to: dir.appendingPathComponent("image.jpg"))
        try Data("{}".utf8).write(to: dir.appendingPathComponent("meta.json"))
    }

    private func failTransiently() async {
        while let last = transport.pending.last?.task {
            transport.cancel([last])
            transport.onComplete?(last, .failed(.unreachable("away")))
            await queue.settleHandover()
        }
    }

    func testABodyIsNotBackedUpAndGoesWhenItsTaskEnds() async throws {
        let id = try await run(2)
        await leave()
        XCTAssertEqual(try body(id, 1).resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup, true)
        transport.onComplete?(task(0), answer(took()))
        XCTAssertFalse(hasBody(id, 1))
        XCTAssertTrue(hasBody(id, 2))
    }

    func testComingBackRemovesEveryBody() async throws {
        let id = try await run(2)
        await leave()
        inFront = true
        queue.comeBack()
        XCTAssertFalse(hasBody(id, 1))
        XCTAssertFalse(hasBody(id, 2))
    }

    func testAHeldRunKeepsNoBodyOfAnAnsweredTask() async throws {
        let id = try await run(1)
        await leave()
        transport.onComplete?(task(0), answer((404, #"{"detail": "no run"}"#)))
        XCTAssertFalse(hasBody(id, 1))
        XCTAssertEqual(entries(id), ["000001", "run.json"])
    }

    func testAGivenUpPhotographKeepsNoBodyAndIsNotHandedAgainAfterARelaunch() async throws {
        let id = try await run(1)
        await leave()
        await failTransiently()
        XCTAssertEqual(transport.handed.count, 4)
        XCTAssertFalse(hasBody(id, 1))
        queue.stop()

        inFront = false
        queue = make()
        queue.load(client: client)
        await queue.delivered()
        XCTAssertFalse(transport.handed.contains { $0.sendID == "live:\(id)" })
        // Leaving the front anew gives it its tries again.
        queue.comeBack()
        queue.stop()
        await leave()
        XCTAssertTrue(transport.handed.contains { $0.sendID == "live:\(id)" })
    }

    func testAWrongKeyHoldsTheRunWithoutRetries() async throws {
        let id = try await run(1)
        await leave()
        transport.onComplete?(task(0), .failed(.pinMismatch))
        await queue.settleHandover()
        XCTAssertEqual(transport.handed.count, 1)
        XCTAssertEqual(queue.lastError?.contains("key does not match"), true)
        XCTAssertEqual(queue.heldNote(runID: id)?.contains("key does not match"), true)
        XCTAssertEqual(RunRecord.load(runID: id)?.givenUp, [1])
        XCTAssertFalse(hasBody(id, 1))
        XCTAssertEqual(entries(id), ["000001", "run.json"])
    }

    func testARelaunchRemovesOrphanedBodies() async throws {
        let id = try await run(2)
        queue.stop()
        try picture.write(to: body(id, 1))
        try picture.write(to: body(id, 2))
        inFront = false
        queue = make()
        queue.load(client: client)
        await queue.settleHandover()
        XCTAssertFalse(hasBody(id, 1))
        XCTAssertFalse(hasBody(id, 2))
    }

    func testABodyLeftByASurvivingTaskCountsAgainstTheRoom() async throws {
        let id = try await run(2)
        queue.stop()
        try Data(count: 1000).write(to: body(id, 1))
        inFront = false
        var window = PreparationWindow()
        window.cap = 1000
        queue = make(surviving: [TransportTask(id: 9, sendID: "live:\(id)", index: 1, serial: 100)], window: window)
        queue.load(client: client)
        await queue.delivered()
        XCTAssertTrue(transport.handed.isEmpty)
        XCTAssertTrue(hasBody(id, 1))
    }

    func testOnlyEnteringTheBackgroundHandsOverAndTheTimeIsBorrowedAtOnce() async throws {
        _ = try await run(1)
        let center = NotificationCenter()
        AppDelegate.watchTheFront(queue, on: center)
        center.post(name: UIApplication.willResignActiveNotification, object: nil)
        await queue.settleHandover()
        XCTAssertTrue(transport.handed.isEmpty)
        inFront = false
        center.post(name: UIApplication.didEnterBackgroundNotification, object: nil)
        XCTAssertEqual(borrowed, 1)
        XCTAssertEqual(givenBack, 0)
        await queue.settleHandover()
        XCTAssertEqual(transport.handed.count, 1)
        try await wait { self.givenBack == self.borrowed }
    }

    func testWhatTheStudioLacksAtTheEndIsHandedOverWhileAway() async throws {
        queue.updateClient(client)
        await leave()
        let id = "run-handoff-\(UUID().uuidString.prefix(8))"
        made.append(id)
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date()))
        try files(id, 1)
        HandoffStub.answer { _ in
            (409, #"{"detail": {"code": "incomplete", "message": "1 item has not arrived", "missing": [{"id": "000001.jpeg", "role": "image"}], "mismatch": [], "unexpected": []}}"#)
        }
        queue.end(runID: id)
        try await settle()
        await queue.settleHandover()
        XCTAssertEqual(transport.handed.map(\.sendID), ["live:\(id)"])
    }

    func testAWakeWaitsForOneTryOfARunsEndOnly() async throws {
        inFront = false
        queue = make(firstDelay: 30)
        await queue.settleHandover()
        let id = "run-handoff-\(UUID().uuidString.prefix(8))"
        made.append(id)
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date()))
        queue.end(runID: id)
        queue.updateClient(client)
        var done = false
        let wake = Task {
            await queue.delivered()
            done = true
        }
        try await wait { HandoffStub.asked.count == 1 }
        try await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertFalse(done)
        HandoffStub.release((503, #"{"detail": "busy"}"#))
        try await wait { done }
        wake.cancel()
        XCTAssertEqual(HandoffStub.asked, ["runs/\(id)/end"])
        XCTAssertNotNil(queue.record(id))
    }

    func testAnAnswerArrivingRightAfterLaunchIsApplied() async throws {
        let id = try await run(1)
        await leave()
        let before = task(0)
        queue.stop()
        inFront = true
        queue = make()
        AppDelegate.open(queue, client: nil) { transport.onComplete?(before, answer(took())) }
        XCTAssertEqual(RunRecord.load(runID: id)?.acknowledged, [pictureSha])
        XCTAssertEqual(entries(id), ["run.json"])
    }

    func testALateAnswerWhileTheSamePhotographIsSentAgainIsCountedOnce() async throws {
        let id = try await run(1)
        await leave()
        let first = task(0)
        var acknowledged = 0
        queue.onAck = { _, _ in acknowledged += 1 }
        HandoffStub.answer { _ in nil }
        inFront = true
        queue.comeBack()
        try await wait { HandoffStub.asked.count == 1 }
        transport.onComplete?(first, answer(took()))
        XCTAssertEqual(entries(id), ["run.json"])
        HandoffStub.release(took())
        try await settle()
        XCTAssertEqual(acknowledged, 1)
        XCTAssertEqual(queue.sent, 1)
        XCTAssertEqual(queue.record(id)?.acknowledged, [pictureSha])
        XCTAssertEqual(queue.record(id)?.ledger?.map(\.id), ["000001.jpeg"])
    }

    func testEachUserOfTheSharedUploaderSeesOnlyItsOwnTasks() async throws {
        let base = FakeTransport(session: client.session)
        base.surviving = [TransportTask(id: 1, sendID: "abc", index: 1, serial: 1),
                          TransportTask(id: 2, sendID: "live:run-1", index: 1, serial: 1)]
        let split = TransportSplit(base)
        var heard: [String] = []
        split.staged.onComplete = { task, _ in heard.append("staged \(task.id)") }
        split.live.onComplete = { task, _ in heard.append("live \(task.id)") }
        for task in base.surviving { base.onComplete?(task, .interrupted) }
        XCTAssertEqual(heard, ["staged 1", "live 2"])
        let staged = await split.staged.tasks(), live = await split.live.tasks()
        XCTAssertEqual(staged.map(\.id), [1])
        XCTAssertEqual(live.map(\.id), [2])
        split.staged.cancel(base.surviving)
        XCTAssertEqual(base.cancelled.map(\.id), [1])
    }
}
