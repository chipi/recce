import XCTest
@testable import Recce

func photoOnDisk(_ run: String, _ index: Int) throws -> QueuedPhoto {
    let dir = QueuedPhoto.dir(runID: run, index: index)
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    try Data("{}".utf8).write(to: dir.appendingPathComponent("meta.json"))
    try Data([1, 2, 3]).write(to: dir.appendingPathComponent("image.jpg"))
    return QueuedPhoto(dir: dir, index: index, format: .jpeg)
}

/// B1: End while the shutter's photograph is still being written.
@MainActor
final class ShutterThenEndTests: XCTestCase {
    private let queue = UploadQueue()
    private var run = ""

    override func setUp() async throws { run = "run-b1-\(UUID().uuidString.prefix(8))" }
    override func tearDown() async throws {
        queue.stop()
        try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: run))
    }

    private func settle() async throws {
        try await Task.sleep(nanoseconds: 100_000_000)
        for _ in 0..<300 where queue.isSending { try await Task.sleep(nanoseconds: 10_000_000) }
    }

    func testAPhotographWrittenAfterEndIsStillThereAndIsSent() async throws {
        SendStudioStub.answer { key, _ in
            key.hasSuffix("/photos") ? .init(status: 503, body: #"{"detail": "busy"}"#) : .init(body: "{}")
        }
        queue.updateClient(SendStudioStub.client)
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: run, startedAt: Date()))
        queue.captureBegan(runID: run)
        queue.end(runID: run)
        try await settle()
        XCTAssertNotNil(queue.record(run), "a run with a capture in flight is not ended")
        XCTAssertFalse(SendStudioStub.asked.contains { $0.hasSuffix("/end") })
        // The slow encoder delivers now.
        let photo = try photoOnDisk(run, 1)
        queue.enqueue(photo)
        queue.captureEnded(runID: run)
        try await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertTrue(FileManager.default.fileExists(atPath: photo.imageURL.path))
        XCTAssertNotNil(queue.record(run))
        XCTAssertTrue(SendStudioStub.asked.contains { $0.hasSuffix("/photos") })
    }

    func testAPhotographWhoseRunHasNoRecordIsKeptNotDropped() async throws {
        queue.updateClient(SendStudioStub.client)
        let photo = try photoOnDisk(run, 1)
        queue.enqueue(photo)
        try await settle()
        XCTAssertTrue(FileManager.default.fileExists(atPath: photo.imageURL.path))
        XCTAssertEqual(queue.waitingByProject().count + queue.orphans, 1)
    }
}

/// B2 and M7: what a pairing asks, and runs that stay with their own Studio.
@MainActor
final class PairingGuardTests: XCTestCase {
    private var made: [String] = []
    private let queue = UploadQueue()

    override func tearDown() async throws {
        queue.stop()
        for id in made { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
    }

    func testAStudioIsKnownByItsKeyElseByItsAddress() {
        XCTAssertEqual(StudioIdentity.of(pin: "sha256/AB", address: "a:1"), "sha256/AB")
        XCTAssertEqual(StudioIdentity.of(pin: nil, address: " HTTP://Studio.local:8710/ "), "address:studio.local:8710")
    }

    func testATokenWithoutAnAddressIsNotAPairing() {
        XCTAssertFalse(PairQuestion.paired(token: "t", address: ""))
        XCTAssertFalse(PairQuestion.paired(token: nil, address: "a:1"))
        XCTAssertTrue(PairQuestion.paired(token: "t", address: "a:1"))
    }

    func testReplacingAStudioAsksAndSaysWhatIsAbandoned() {
        let question = PairQuestion(newName: "Other", newAddress: "10.0.0.9:8710",
                                    replaces: .init(name: "Mine", address: "studio:8710", sending: 3, waiting: 1),
                                    encrypted: true)
        XCTAssertTrue(question.needsAsking)
        for part in ["Mine", "studio:8710", "Other", "10.0.0.9:8710", "3 photographs being sent",
                     "1 captured photograph"] {
            XCTAssertTrue(question.message.contains(part), part)
        }
    }

    func testAnUnencryptedPairingIsAskedAboutAndAnEncryptedFirstOneIsNot() {
        XCTAssertFalse(PairQuestion.encrypted(scheme: "http", pin: nil))
        XCTAssertFalse(PairQuestion.encrypted(scheme: "https", pin: nil))
        let open = PairQuestion(newName: "s", newAddress: "a", replaces: nil, encrypted: false)
        XCTAssertTrue(open.needsAsking)
        XCTAssertTrue(open.message.contains(PairQuestion.unencrypted))
        XCTAssertFalse(PairQuestion(newName: "s", newAddress: "a", replaces: nil, encrypted: true).needsAsking)
    }

    func testARunOfAnotherStudioWaitsUntilThePersonSaysSendHere() async throws {
        SendStudioStub.answer { _, _ in .init(status: 503, body: #"{"detail": "busy"}"#) }
        let id = "run-b2-\(UUID().uuidString.prefix(8))"
        made.append(id)
        queue.load(client: nil, studio: "studio-a", studioName: "Mine")
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date()))
        queue.enqueue(try photoOnDisk(id, 1))
        queue.end(runID: id)
        SendStudioStub.answer { _, _ in .init(body: "{}") }
        queue.updateClient(SendStudioStub.client, studio: "studio-b", studioName: "Other")
        try await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertEqual(SendStudioStub.asked, [], "nothing of it reaches the other Studio")
        XCTAssertEqual(queue.heldNote(runID: id), "made for Mine")
        XCTAssertEqual(queue.stored().first { $0.id == id }?.madeFor, "Mine")
        queue.sendHere(runID: id)
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertFalse(SendStudioStub.asked.isEmpty)
    }
}

/// B3, M1, M2, n2, n10, n11, n14, M5.
final class GuardRuleTests: XCTestCase {
    func testTheCameraStates() {
        XCTAssertEqual(CameraAccess(.authorized), .allowed)
        XCTAssertEqual(CameraAccess(.notDetermined), .notAsked)
        XCTAssertEqual(CameraAccess(.denied), .refused)
        XCTAssertEqual(CameraAccess(.restricted), .refused)
    }

    func testTheDotIsNeverGreenWithoutFrames() {
        let now = Date()
        XCTAssertEqual(TrackDot.of(lastFrame: nil, now: now, limited: false), .noFrames)
        XCTAssertEqual(TrackDot.of(lastFrame: now.addingTimeInterval(-2), now: now, limited: false), .noFrames)
        XCTAssertEqual(TrackDot.of(lastFrame: now, now: now, limited: false), .good)
        XCTAssertEqual(TrackDot.of(lastFrame: now, now: now, limited: true), .limited)
    }

    func testWhatTheStatusLineSays() {
        let room: Int64 = 10_000_000_000
        XCTAssertNil(StatusLine.of(captureError: nil, queueError: nil, pairingLost: false, freeBytes: room, waiting: 0))
        XCTAssertEqual(StatusLine.of(captureError: nil, queueError: "x", pairingLost: true, freeBytes: room, waiting: 0)?
            .pairAgain, true)
        XCTAssertEqual(StatusLine.of(captureError: "c", queueError: nil, pairingLost: false, freeBytes: 1, waiting: 2)?.text,
                       "The phone is full: 2 photographs wait to be sent.")
        XCTAssertEqual(StatusLine.of(captureError: nil, queueError: "Photograph 3 rejected. The Studio answers 500: boom",
                                     pairingLost: false, freeBytes: room, waiting: 0)?.text,
                       "Photograph 3 rejected. The Studio had a problem. Try again.")
    }

    func testPlainWordsKeepTheTechnicalTextApart() {
        XCTAssertEqual(Plain.of("The Studio answers 422: bad thing").short, "The Studio did not accept this.")
        XCTAssertEqual(Plain.of("The Studio answers 422: bad thing").detail, "The Studio answers 422: bad thing")
        XCTAssertNil(Plain.of("The room was not found again.").detail)
    }

    @MainActor
    func testTheScreenStaysOnWhileAnyoneNeedsIt() {
        var on = false
        let awake = Awake { on = $0 }
        awake.set("send", true)
        awake.set("capture", true)
        awake.set("send", false)
        XCTAssertTrue(on)
        awake.set("capture", false)
        XCTAssertFalse(on)
    }

    func testServerIdsThatBecomeFolders() {
        XCTAssertTrue(SafeID.valid("run-8as4n8"))
        for bad in ["", ".", "..", "../x", "a/b", "a\\b", "a..b", String(repeating: "a", count: 65), "é"] {
            XCTAssertFalse(SafeID.valid(bad), bad)
        }
    }

    func testLevelHeldEitherWay() {
        XCTAssertEqual(Level.off(roll: 1), 1, accuracy: 0.001)
        XCTAssertEqual(Level.off(roll: 89), 1, accuracy: 0.001)
        XCTAssertEqual(Level.off(roll: -91), 1, accuracy: 0.001)
        XCTAssertEqual(Level.off(roll: 45), 45, accuracy: 0.001)
    }

    func testHeatSlowsThenPauses() {
        XCTAssertEqual(Heat(.nominal).rate(2), 2)
        XCTAssertEqual(Heat(.serious).rate(2), 0.5)
        XCTAssertNil(Heat(.critical).rate(2))
        XCTAssertNotNil(Heat(.serious).words)
        XCTAssertNil(Heat(.fair).words)
    }

    func testTheRoomIsFoundOrGivenUp() {
        var found = Relocalisation()
        found.interrupted()
        XCTAssertEqual(found.frame(normal: true, at: 1), .nothing, "not before the camera is back")
        found.resumed(at: 10)
        XCTAssertEqual(found.frame(normal: false, at: 12), .nothing)
        XCTAssertEqual(found.frame(normal: true, at: 13), .found)
        XCTAssertFalse(found.looking)
        var lost = Relocalisation()
        lost.interrupted()
        lost.resumed(at: 10)
        XCTAssertEqual(lost.frame(normal: false, at: 26), .giveUp)
    }

    func testTheLegendWithoutLiDARExplainsNoShading() {
        let all = CaptureLegend.sections.flatMap { CaptureLegend.shown($0.1, depth: false).map(\.id) }
        XCTAssertFalse(all.contains("Ring and %"))
        XCTAssertFalse(all.contains("Shading on surfaces"))
        XCTAssertTrue(all.contains("Green count"))
    }
}

/// M3 and M4.
@MainActor
final class KeptSafeTests: XCTestCase {
    private var run = ""
    private let queue = UploadQueue()

    override func setUp() async throws { run = "run-m4-\(UUID().uuidString.prefix(8))" }
    override func tearDown() async throws {
        queue.stop()
        try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: run))
    }

    func testAFolderWithPhotographsAndAnUnreadableRecordIsSetAsideNotDeleted() throws {
        let photo = try photoOnDisk(run, 1)
        try Data("{ not json".utf8).write(to: RunRecord.url(runID: run))
        SetAside.sweep()
        XCTAssertTrue(FileManager.default.fileExists(atPath: photo.imageURL.path))
        XCTAssertEqual(SetAside.all().first { $0.id == run }?.files.count, 1)
        try FileManager.default.removeItem(at: photo.dir)
        SetAside.sweep()
        XCTAssertFalse(FileManager.default.fileExists(atPath: QueuedPhoto.root(runID: run).path))
    }

    func testAFrozenRecordOfTheFirstVersionDecodes() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("Fixtures/run-v1.json")
        let record = try JSONDecoder().decode(RunRecord.self, from: Data(contentsOf: file))
        XCTAssertEqual(record.runID, "run-8as4n8")
        XCTAssertEqual(record.acknowledged.count, 2)
        XCTAssertEqual(record.ledger?.count, 2)
    }

    /// Whatever is added later: an unknown key is passed over and any key but the three that name the run may
    /// be missing.
    func testTodaysRecordStillDecodesWithAKeyMoreOrLess() throws {
        var record = RunRecord(projectID: "p", projectName: "n", runID: "r", startedAt: Date())
        record.catalogID = "c"
        record.endRefused = true
        record.givenUp = [1]
        record.ledger = [LedgerItem(id: "000001.heic", role: .image, bytes: 3, sha256: "a")]
        record.empty = false
        record.studio = "s"
        record.studioName = "S"
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(record)) as? [String: Any])
        func decode(_ o: [String: Any]) throws { _ = try JSONDecoder().decode(RunRecord.self, from: JSONSerialization.data(withJSONObject: o)) }
        try decode(object.merging(["a_new_key": 1]) { a, _ in a })
        for key in object.keys where !["projectID", "runID"].contains(key) {
            var fewer = object
            fewer.removeValue(forKey: key)
            XCTAssertNoThrow(try decode(fewer), key)
        }
    }

    func testTheRunStateAndAKeptVideoDecodeWithoutTheirDefaultedKeys() throws {
        let state = #"{"projectID": "p", "projectName": "n", "withDepth": true}"#
        XCTAssertEqual(try JSONDecoder().decode(RunState.self, from: Data(state.utf8)).nextIndex, 1)
        let video = #"[{"sendID": "s", "index": 1, "projectID": "p", "name": "a.mov", "sha256": "0"}]"#
        let copies = try JSONDecoder().decode([VideoCopy].self, from: Data(video.utf8))
        XCTAssertEqual(copies.first?.verified, false)
        XCTAssertEqual(copies.first?.runIDs, [])
    }

    func testAnOldSendRecordDecodes() throws {
        let old = #"{"id": "s", "projectID": "p", "uploadID": "u", "items": [{"index": 1}]}"#
        let record = try JSONDecoder().decode(SendRecord.self, from: Data(old.utf8))
        XCTAssertEqual(record.items.first?.state, .waiting)
        XCTAssertFalse(record.cancelled)
    }

    func testRefusedPhotographsCanBeTriedAgainAndCopiedOut() throws {
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: run, startedAt: Date()))
        let photo = try photoOnDisk(run, 1)
        let parked = URL(fileURLWithPath: photo.dir.path + ".rejected")
        try FileManager.default.moveItem(at: photo.dir, to: parked)
        XCTAssertEqual(queue.files(runID: run).count, 1)
        let copies = Export.copies(queue.files(runID: run), named: run)
        XCTAssertEqual(copies.map(\.lastPathComponent), ["\(run)-000001.jpg"])
        queue.tryAgain(runID: run)
        XCTAssertTrue(FileManager.default.fileExists(atPath: photo.imageURL.path))
        XCTAssertEqual(queue.waitingByProject().first?.waiting, 1)
    }

    func testADeleteSaysTheCountAndThatThereIsNoOtherCopy() {
        XCTAssertEqual(Export.deleteWords(1), "Delete 1 photograph? It exists nowhere else.")
        XCTAssertEqual(Export.deleteWords(3), "Delete 3 photographs? They exist nowhere else.")
    }
}
