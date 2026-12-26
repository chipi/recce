import XCTest

@testable import Recce

/// Answers each request as the test says (nil: the answer is lost) and keeps the paths and bodies.
private final class LedgerStub: URLProtocol, @unchecked Sendable {
    typealias Rule = @Sendable (_ path: String, _ time: Int, _ body: String) -> (Int, String)?
    private static let lock = NSLock()
    nonisolated(unsafe) private static var rule: Rule = { _, _, _ in nil }
    nonisolated(unsafe) private static var log: [(path: String, body: String)] = []

    static func answer(_ new: @escaping Rule) { lock.withLock { rule = new; log = [] } }
    static var asked: [String] { lock.withLock { log.map(\.path) } }
    static func bodies(_ suffix: String) -> [String] {
        lock.withLock { log.filter { $0.path.hasSuffix(suffix) }.map(\.body) }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    private func sentBody() -> String {
        if let body = request.httpBody { return String(decoding: body, as: UTF8.self) }
        guard let stream = request.httpBodyStream else { return "" }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var piece = [UInt8](repeating: 0, count: 4096)
        while true {
            let read = stream.read(&piece, maxLength: piece.count)
            guard read > 0 else { break }
            data.append(contentsOf: piece[0..<read])
        }
        return String(decoding: data, as: UTF8.self)
    }

    override func startLoading() {
        let path = request.url!.path.replacingOccurrences(of: "/api/v1/projects/p/", with: "")
        let body = sentBody()
        let (rule, time) = Self.lock.withLock { () -> (Rule, Int) in
            Self.log.append((path, body))
            return (Self.rule, Self.log.filter { $0.path == path }.count)
        }
        guard let (status, text) = rule(path, time, body) else {
            client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
            return
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(text.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

private func stubbedClient() -> StudioClient {
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [LedgerStub.self]
    return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                        session: URLSession(configuration: config))
}

private let image = Data([1, 2, 3]), depth = Data([4, 5, 6, 7]), confidence = Data([8])
private let imageSha = FrameEncoder.sha256(image), depthSha = FrameEncoder.sha256(depth)
private let confidenceSha = FrameEncoder.sha256(confidence)

private enum Studio {
    /// A Studio from before the contract.
    static let older = (202, #"{"photo_id": "000001.jpeg", "sha256": "\#(imageSha)"}"#)

    static func took(image: String = imageSha) -> (Int, String) {
        let files = [("image", image), ("depth", depthSha), ("confidence", confidenceSha)]
            .map { #"{"role": "\#($0.0)", "bytes": 3, "sha256": "\#($0.1)", "status": "verified"}"# }
            .joined(separator: ",")
        return (202, #"{"photo_id": "000001.jpeg", "sha256": "\#(image)", "status": "verified", "files": [\#(files)]}"#)
    }

    static let mismatch = (422, #"{"detail": {"code": "hash_mismatch", "role": "depth", "expected": "a", "got": "b", "message": "the depth map arrived damaged"}}"#)
    static let refused = (422, #"{"detail": "image must be HEIC, JPEG or PNG"}"#)

    static func inventory(_ ids: [String]) -> (Int, String) {
        let items = ids.flatMap { id in ["image", "depth", "confidence"].map { #"{"id": "\#(id)", "role": "\#($0)", "status": "verified"}"# } }
            .joined(separator: ",")
        return (200, #"{"ok": true, "inventory": {"declared": \#(ids.count * 3), "received": \#(ids.count * 3), "verified": \#(ids.count * 3), "items": [\#(items)]}}"#)
    }

    static func incomplete(_ id: String) -> (Int, String) {
        (409, #"{"detail": {"code": "incomplete", "message": "1 item has not arrived", "missing": [{"id": "\#(id)", "role": "image"}], "mismatch": [], "unexpected": []}}"#)
    }
}

@MainActor
final class LedgerQueueTests: XCTestCase {
    private var queue = UploadQueue(firstDelay: 0.01)
    private var made: [String] = []

    override func tearDown() async throws {
        queue.stop()
        for id in made { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
    }

    private func begin() -> String {
        let id = "run-ledger-\(UUID().uuidString.prefix(8))"
        made.append(id)
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date()))
        return id
    }

    /// A photograph as a capture leaves it, with a meta record that says nothing about its files.
    @discardableResult
    private func files(_ run: String, _ index: Int) throws -> QueuedPhoto {
        let dir = QueuedPhoto.dir(runID: run, index: index)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try image.write(to: dir.appendingPathComponent("image.jpg"))
        try depth.write(to: dir.appendingPathComponent("depth.png"))
        try confidence.write(to: dir.appendingPathComponent("confidence.png"))
        try Data(#"{"index": \#(index), "sensor": "cam0"}"#.utf8).write(to: dir.appendingPathComponent("meta.json"))
        return QueuedPhoto(dir: dir, index: index, format: .jpeg)
    }

    private func send() async throws {
        queue.updateClient(stubbedClient())
        try await settle()
    }

    private func settle() async throws {
        for _ in 0..<1500 where queue.isSending { try await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertFalse(queue.isSending, "the queue did not come to rest")
    }

    private func entries(_ run: String) -> [String] {
        ((try? FileManager.default.contentsOfDirectory(atPath: QueuedPhoto.root(runID: run).path)) ?? []).sorted()
    }

    private func manifestItems(_ body: String) throws -> [[String: Any]] {
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any])
        return try XCTUnwrap((object["manifest"] as? [String: Any])?["items"] as? [[String: Any]])
    }

    func testMetaCarriesTheThreeHashesAndSizes() async throws {
        LedgerStub.answer { _, _, _ in Studio.took() }
        let run = begin()
        queue.enqueue(try files(run, 1))
        try await send()
        let body = try XCTUnwrap(LedgerStub.bodies("/photos").first)
        let part = try XCTUnwrap(body.components(separatedBy: "name=\"meta\"\r\n\r\n").last?.components(separatedBy: "\r\n").first)
        let meta = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(part.utf8)) as? [String: Any])
        XCTAssertEqual(meta["sha256"] as? String, imageSha)
        XCTAssertEqual(meta["bytes"] as? Int, 3)
        XCTAssertEqual(meta["depth_sha256"] as? String, depthSha)
        XCTAssertEqual(meta["depth_bytes"] as? Int, 4)
        XCTAssertEqual(meta["confidence_sha256"] as? String, confidenceSha)
        XCTAssertEqual(meta["confidence_bytes"] as? Int, 1)
    }

    func testAnAnswerWithAnotherHashKeepsThePhotographAndSendsItAgain() async throws {
        let run = begin()
        let dir = QueuedPhoto.dir(runID: run, index: 1)
        nonisolated(unsafe) var keptForTheSecondSend = false
        LedgerStub.answer { _, time, _ in
            guard time == 1 else {
                keptForTheSecondSend = FileManager.default.fileExists(atPath: dir.path)
                return Studio.took()
            }
            return Studio.took(image: "beef")
        }
        queue.enqueue(try files(run, 1))
        try await send()
        XCTAssertEqual(LedgerStub.asked, ["runs/\(run)/photos", "runs/\(run)/photos"])
        XCTAssertTrue(keptForTheSecondSend)
        XCTAssertEqual(entries(run), ["run.json"])
    }

    /// A file cut short on the way is as damaged as one with a wrong hash: sent again, never rejected.
    func testAPhotographOfAnotherSizeIsSentAgainNotRejected() async throws {
        let short = (422, #"{"detail": {"code": "size_mismatch", "role": "image", "message": "the image arrived short"}}"#)
        LedgerStub.answer { path, _, _ in path.hasSuffix("/photos") ? short : Studio.inventory([]) }
        let run = begin()
        queue.enqueue(try files(run, 1))
        queue.end(runID: run)
        try await send()
        XCTAssertEqual(LedgerStub.bodies("/photos").count, 4, "sent, then again three times")
        XCTAssertEqual(entries(run), ["000001.damaged", "run.json"])
        XCTAssertEqual(queue.rejected, 0)
    }

    func testAPhotographThatStaysDamagedIsKeptAndSurvivesTheEnd() async throws {
        LedgerStub.answer { path, _, _ in path.hasSuffix("/photos") ? Studio.mismatch : Studio.inventory([]) }
        let run = begin()
        queue.enqueue(try files(run, 1))
        queue.end(runID: run)
        try await send()
        XCTAssertEqual(LedgerStub.bodies("/photos").count, 4, "sent, then again three times")
        XCTAssertEqual(entries(run), ["000001.damaged", "run.json"])
        XCTAssertEqual(queue.rejected, 0)
        let item = try XCTUnwrap(manifestItems(try XCTUnwrap(LedgerStub.bodies("/end").first)).first)
        XCTAssertEqual(item["status"] as? String, "dropped")
        XCTAssertEqual(item["reason"] as? String, "damaged in transit")
        queue.deleteRejected()
        XCTAssertEqual(entries(run), ["000001.damaged", "run.json"])
        // Only the person removes a damaged photograph, and then its run goes with it.
        queue.deleteDamaged()
        XCTAssertEqual(entries(run), [])
        XCTAssertNil(queue.record(run))
    }

    /// Until 2026-12-26 such an answer deleted the photograph: the phone's copy may be the only one.
    func testAnAnswerThatListsNoFilesKeepsThePhonesCopy() async throws {
        LedgerStub.answer { path, _, _ in path.hasSuffix("/photos") ? Studio.older : (200, #"{"ok": true}"#) }
        let run = begin()
        queue.enqueue(try files(run, 1))
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertFalse(SetAside.photographs(in: QueuedPhoto.root(runID: run)).isEmpty)
        XCTAssertEqual(queue.record(run)?.acknowledged, [])
    }

    func testTheEndSendsTheLedgerWithWhatWasDroppedAndRejected() async throws {
        LedgerStub.answer { path, time, _ in
            path.hasSuffix("/end") ? (200, #"{"ok": true}"#) : time == 1 ? Studio.took() : Studio.refused
        }
        let run = begin()
        queue.enqueue(try files(run, 1))
        queue.enqueue(try files(run, 2))
        try await send()
        // The third is dropped before anything sends it.
        queue.stop()
        queue.enqueue(try files(run, 3))
        queue.dropWaiting(runID: run)
        queue.end(runID: run)
        try await settle()
        let items = try manifestItems(try XCTUnwrap(LedgerStub.bodies("/end").first))
        XCTAssertEqual(items.count, 9)
        let images = items.filter { $0["role"] as? String == "image" }
        XCTAssertEqual(images.map { $0["id"] as? String }, ["000001.jpeg", "000002.jpeg", "000003.jpeg"])
        XCTAssertEqual(images.map { $0["status"] as? String }, [nil, "rejected", "dropped"])
        XCTAssertEqual(images[1]["reason"] as? String, "image must be HEIC, JPEG or PNG")
        XCTAssertEqual(images[0]["sha256"] as? String, imageSha)
        XCTAssertEqual(images[0]["bytes"] as? Int, 3)
    }

    func testAnIncompleteEndSendsWhatIsOnThePhoneAndEndsAgain() async throws {
        LedgerStub.answer { path, time, _ in
            if path.hasSuffix("/photos") { return Studio.took() }
            return time == 1 ? Studio.incomplete("000001.jpeg") : Studio.inventory(["000001.jpeg"])
        }
        let run = begin()
        try files(run, 1)  // on the phone, not in the queue
        queue.end(runID: run)
        try await send()
        XCTAssertEqual(LedgerStub.asked, ["runs/\(run)/end", "runs/\(run)/photos", "runs/\(run)/end"])
        XCTAssertNil(queue.record(run))
    }

    func testAnItemOnNeitherSideIsReportedOnceAndNotLoopedOn() async throws {
        LedgerStub.answer { path, _, _ in path.hasSuffix("/photos") ? Studio.took() : Studio.incomplete("000001.jpeg") }
        let run = begin()
        queue.enqueue(try files(run, 1))
        queue.end(runID: run)
        try await send()
        let ends = LedgerStub.bodies("/end")
        XCTAssertEqual(ends.count, 2)
        guard ends.count == 2 else { return }
        let image = try XCTUnwrap(manifestItems(ends[1]).first { $0["role"] as? String == "image" })
        XCTAssertEqual(image["status"] as? String, "dropped")
        XCTAssertEqual(image["reason"] as? String, "not on the phone")
    }

    func testAnEndedRunWithAnInventoryKeepsDamagedAndRejectedPhotographs() async throws {
        LedgerStub.answer { path, _, body in
            guard path.hasSuffix("/photos") else { return Studio.inventory([]) }
            return body.contains("\"index\": 1") || body.contains("\"index\":1") ? Studio.refused : Studio.mismatch
        }
        let run = begin()
        queue.enqueue(try files(run, 1))
        queue.enqueue(try files(run, 2))
        queue.end(runID: run)
        try await send()
        XCTAssertEqual(entries(run), ["000001.rejected", "000002.damaged", "run.json"])
        XCTAssertNotNil(RunRecord.load(runID: run))
    }
}

@MainActor
final class LedgerUploadTests: XCTestCase {
    private var dir: URL!

    override func setUp() async throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    private var harnesses: [SendHarness] = []

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: dir)
        harnesses.forEach { $0.remove() }
        harnesses = []
    }

    private func sources(_ count: Int) throws -> [PhotoSource] {
        try (1...count).map { i in
            let url = dir.appendingPathComponent("\(i).jpg")
            try image.write(to: url)
            return PhotoSource.file(url)
        }
    }

    private func send(_ sources: [PhotoSource]) async -> SendHarness {
        let sending = SendHarness(client: stubbedClient())
        harnesses.append(sending)
        await sending.send(sources)
        return sending
    }

    nonisolated private static func studio(_ path: String, files: (Int, String)? = nil, finish: (Int, String)? = nil,
                                           stored: Int = 2) -> (Int, String)? {
        if path.hasSuffix("/projects/p") {
            return (200, #"{"runs": [{"run_id": "run-1", "ended_at": "x", "import": {"stored": \#(stored)}}]}"#)
        }
        if path == "uploads" { return (200, #"{"run_id": "r1"}"#) }
        if path.hasSuffix("/files") { return files ?? (200, #"{"photo_id": "a.jpg", "sha256": "00", "bytes": 3, "status": "verified"}"#) }
        if path.hasSuffix("/finish") { return finish ?? (200, #"{"photos": 2, "runs": [{"run_id": "run-1"}]}"#) }
        return nil
    }

    func testTheStartDeclaresTheItemsAndEachFileCarriesItsHash() async throws {
        LedgerStub.answer { path, _, _ in Self.studio(path) }
        _ = await send(try sources(2))
        let start = try XCTUnwrap(LedgerStub.bodies("uploads").first)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(start.utf8)) as? [String: Any])
        let items = try XCTUnwrap(object["items"] as? [[String: Any]])
        XCTAssertEqual(items.map { $0["index"] as? Int }, [1, 2])
        XCTAssertEqual(items.map { $0["name"] as? String }, ["1.jpg", "2.jpg"])
        XCTAssertEqual(items.map { $0["bytes"] as? Int }, [3, 3])
        for body in LedgerStub.bodies("/files") {
            XCTAssertTrue(body.contains("name=\"sha256\"\r\n\r\n\(imageSha)\r\n"), body)
        }
    }

    func testAHashMismatchIsSentAgainThenCountedAsDamaged() async throws {
        let damaged = (422, #"{"detail": {"code": "hash_mismatch", "message": "2.jpg arrived damaged"}}"#)
        LedgerStub.answer { path, time, _ in
            Self.studio(path, files: path.hasSuffix("/files") && time > 1 ? damaged : nil,
                        finish: (200, #"{"photos": 1, "runs": [{"run_id": "run-1"}], "missing": 1}"#), stored: 1)
        }
        let sending = await send(try sources(2))
        XCTAssertEqual(LedgerStub.bodies("/files").count, 5)
        XCTAssertEqual(sending.report.detail, "Not sent: 1 damaged in transit (2.jpg).")
    }

    func testASizeMismatchThatPassesTheSecondTimeIsSent() async throws {
        let short = (422, #"{"detail": {"code": "size_mismatch", "message": "short"}}"#)
        LedgerStub.answer { path, time, _ in Self.studio(path, files: path.hasSuffix("/files") && time == 1 ? short : nil) }
        let sending = await send(try sources(2))
        XCTAssertEqual(LedgerStub.bodies("/files").count, 3)
        XCTAssertEqual(sending.record?.sent, 2)
    }

    func testTheFinishItemsAreTheResult() async throws {
        LedgerStub.answer { path, _, _ in
            Self.studio(path, finish: (200, #"{"photos": 1, "runs": [{"run_id": "run-1"}], "items": [{"index": 1, "name": "1.jpg", "status": "verified"}, {"index": 2, "name": "2.jpg", "status": "mismatch"}]}"#),
                        stored: 1)
        }
        let sending = await send(try sources(2))
        XCTAssertEqual(sending.report.detail, "Not sent: 1 damaged in transit (2.jpg).")
    }

    func testAFinishItemWithoutAPlaceOrAHashStillReads() async throws {
        LedgerStub.answer { path, _, _ in
            Self.studio(path, finish: (200, #"{"photos": 2, "runs": [{"run_id": "run-1"}], "items": [{"index": null, "name": "x.jpg", "status": "rejected", "reason": "not a photograph"}, {"index": 1, "name": "1.jpg", "status": "unverified"}, {"index": 2, "name": "2.jpg", "status": "verified"}]}"#))
        }
        let sending = await send(try sources(2))
        XCTAssertEqual(sending.report.detail, "Not sent: 1 refused (not a photograph) (x.jpg).")
    }

    func testALostFinishAnswerIsAskedForAgain() async throws {
        LedgerStub.answer { path, time, _ in path.hasSuffix("/finish") && time == 1 ? nil : Self.studio(path) }
        let sending = await send(try sources(2))
        XCTAssertEqual(LedgerStub.asked.filter { $0.hasSuffix("/finish") }.count, 2)
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "2 photographs sent to Kitchen")
        XCTAssertNil(sending.report.detail)
    }
}

/// What a capture writes, and the words for what became of a run.
@MainActor
final class LedgerWordingTests: XCTestCase {
    private var made: [String] = []

    override func tearDown() async throws {
        for id in made { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
    }

    func testACaptureWritesAndRecordsTheThreeHashes() throws {
        let run = "run-write-\(UUID().uuidString.prefix(8))"
        made.append(run)
        let record = PhotoRecord(
            index: 1, sensor: "cam0", sha256: imageSha,
            pose: PoseRecord(position: Vec3Record(x: 0, y: 0, z: 0), orientation: QuatRecord(x: 0, y: 0, z: 0, w: 1),
                             frame: "arkit", source: "belief"),
            intrinsics: IntrinsicsRecord(width: 1, height: 1, fx: 1, fy: 1, cx: 0, cy: 0), trackingState: "normal")
        let (photo, written) = try CaptureController.write(record, image: image, depth: depth, confidence: confidence,
                                                           format: .heic, dir: QueuedPhoto.dir(runID: run, index: 1))
        let meta = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: photo.metaURL)) as? [String: Any])
        XCTAssertEqual(meta["bytes"] as? Int, 3)
        XCTAssertEqual(meta["depth_sha256"] as? String, depthSha)
        XCTAssertEqual(meta["depth_bytes"] as? Int, 4)
        XCTAssertEqual(meta["confidence_sha256"] as? String, confidenceSha)
        XCTAssertEqual(meta["confidence_bytes"] as? Int, 1)
        let items = Ledger.items(of: written, id: photo.photoID)
        XCTAssertEqual(items.map(\.id), Array(repeating: "000001.heic", count: 3))
        XCTAssertEqual(items.map(\.sha256), [imageSha, depthSha, confidenceSha])
        XCTAssertEqual(Ledger.read(photo), items)
        // A record that declares its files goes byte for byte.
        let data = try Data(contentsOf: photo.metaURL)
        XCTAssertEqual(Ledger.meta(data, declaring: items), data)
    }

    func testTheWordsForARun() {
        XCTAssertEqual(RunTally(captured: 12, confirmed: 12).line, "12 captured · 12 confirmed")
        XCTAssertEqual(
            RunTally(captured: 12, confirmed: 8, rejected: 1, damaged: 2, onPhone: 1,
                     rejectedReason: "not a photograph", damagedReason: "arrived damaged").line,
            "12 captured · 8 confirmed · 1 rejected (not a photograph) · 2 damaged · 1 still on the phone")
        XCTAssertEqual(RunTally(captured: 2, confirmed: 1, damaged: 1, damagedReason: "why").line,
                       "2 captured · 1 confirmed · 1 damaged (why)")
        XCTAssertEqual(RunTally(captured: 2, confirmed: 1, lostPhotographs: 1).line,
                       "2 captured · 1 confirmed · 1 photograph is on neither the phone nor the Studio")
        XCTAssertNil(RunTally(captured: 2, damaged: 1).line)

        XCTAssertEqual(RunTally.title(taken: 4, reached: 3, sending: 0, held: false, tally: RunTally(damaged: 1)),
                       "3 of 4 reached the Studio · 1 damaged in transit")
        XCTAssertEqual(RunTally.title(taken: 4, reached: 4, sending: 0, held: false, tally: nil),
                       "All photographs reached the Studio")
        XCTAssertEqual(RunTally.title(taken: 4, reached: 1, sending: 3, held: false, tally: nil), "Sending to the Studio")
        XCTAssertEqual(RunTally.title(taken: 4, reached: 1, sending: 3, held: true, tally: nil),
                       "Photographs stay on the phone")
    }

    func testAnOlderRunsLedgerIsNotDeclared() {
        var record = RunRecord(projectID: "p", projectName: "p", runID: "r", startedAt: Date())
        record.acknowledged = ["sent-by-an-older-build"]
        record.ledger = [LedgerItem(id: "000002.heic", role: .image, bytes: 3, sha256: imageSha)]
        XCTAssertFalse(Ledger.covers(record))
        record.acknowledged = [imageSha]
        XCTAssertTrue(Ledger.covers(record))
    }

    func testTheTallyOfAnEndedRunAndItsStoredCount() async throws {
        let queue = UploadQueue(firstDelay: 0.01)
        defer { queue.stop() }
        let run = "run-tally-\(UUID().uuidString.prefix(8))"
        made.append(run)
        LedgerStub.answer { path, time, body in
            if path.hasSuffix("/end") { return Studio.inventory(["000001.jpeg"]) }
            return body.contains("\"index\":1") ? Studio.took() : Studio.mismatch
        }
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: run, startedAt: Date()))
        for index in 1...2 {
            let (photo, record) = try CaptureController.write(
                PhotoRecord(index: index, sensor: "cam0", sha256: imageSha,
                            pose: PoseRecord(position: Vec3Record(x: 0, y: 0, z: 0),
                                             orientation: QuatRecord(x: 0, y: 0, z: 0, w: 1), frame: "arkit",
                                             source: "belief"),
                            intrinsics: IntrinsicsRecord(width: 1, height: 1, fx: 1, fy: 1, cx: 0, cy: 0),
                            trackingState: "normal"),
                image: image, depth: depth, confidence: confidence, format: .jpeg,
                dir: QueuedPhoto.dir(runID: run, index: index))
            queue.enqueue(photo, ledger: Ledger.items(of: record, id: photo.photoID))
        }
        queue.end(runID: run)
        queue.updateClient(stubbedClient())
        for _ in 0..<1500 where queue.isSending { try await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertEqual(queue.tallies[run]?.line,
                       "2 captured · 1 confirmed · 1 damaged (the depth map arrived damaged)")
        XCTAssertEqual(queue.stored().first { $0.id == run }?.damaged, 1)
        XCTAssertNotNil(RunRecord.load(runID: run)?.inventory)
    }
}
