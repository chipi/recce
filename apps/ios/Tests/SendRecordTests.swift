import UniformTypeIdentifiers
import XCTest

@testable import Recce

private let ack = TransportResult.answer(200, Data(#"{"photo_id": "a", "sha256": "0", "bytes": 1, "status": "verified"}"#.utf8))

private func refusal(_ status: Int, _ body: String = #"{"detail": "no"}"#) -> TransportResult {
    .answer(status, Data(body.utf8))
}

private func sample(_ count: Int, bookmarked: Bool = true) -> SendRecord {
    SendRecord(id: "s1", projectID: "p", projectName: "Kitchen", uploadID: "r1", createdAt: Date(timeIntervalSince1970: 0),
               updatedAt: Date(timeIntervalSince1970: 0),
               items: (1...count).map { SendItem(index: $0, name: "\($0).dng", bookmark: bookmarked ? Data([1]) : nil) })
}

extension SendRecord {
    fileprivate mutating func ready(_ index: Int) {
        prepared(index, name: "\(index).dng", bytes: 10, bodyBytes: 20, sha256: "h", boundary: "b")
    }

    /// Prepared and handed over; the task it went under.
    fileprivate mutating func upload(_ index: Int) -> TransportTask {
        if item(index)?.state == .waiting { ready(index) }
        let serial = handingOver(index)!
        started(index, task: 100 + index)
        return TransportTask(id: 100 + index, sendID: id, index: index, serial: serial)
    }

    @discardableResult
    fileprivate mutating func take(_ task: TransportTask, _ result: TransportResult, at seconds: Double = 1000) -> Bool {
        completed(task, result, policy: RetryPolicy(delays: [10, 60]), now: Date(timeIntervalSince1970: seconds))
    }
}

final class ItemOutcomeTests: XCTestCase {
    private func of(_ result: TransportResult, attempts: Int = 0) -> ItemOutcome {
        .of(result, name: "1.dng", attempts: attempts, policy: RetryPolicy(delays: [10, 60]))
    }

    func testAnAcknowledgementIsSentWithTheStudiosWord() {
        XCTAssertEqual(of(ack), .sent("verified", bytes: 1))
    }

    func testWhatCanPassIsTriedAgainWithGrowingWaits() {
        let damaged = refusal(422, #"{"detail": {"code": "hash_mismatch", "message": "damaged"}}"#)
        let lost = TransportResult.failed(.unreachable("lost"))
        for result in [damaged, lost, refusal(429), refusal(503), refusal(507), refusal(500), .answer(200, Data())] {
            XCTAssertEqual(of(result), .retry(after: 10))
            XCTAssertEqual(of(result, attempts: 1), .retry(after: 60))
            if case .retry = of(result, attempts: 2) { XCTFail("a third retry") }
        }
    }

    func testAfterTheLastTryEachHasItsVerdict() {
        let damaged = refusal(422, #"{"detail": {"code": "size_mismatch", "message": "short"}}"#)
        guard case .damaged = of(damaged, attempts: 2) else { return XCTFail() }
        guard case .stop(let full, _) = of(refusal(507), attempts: 2) else { return XCTFail() }
        XCTAssertEqual(full, "The Studio's disk is full.")
        guard case .stop = of(.failed(.unreachable("lost")), attempts: 2) else { return XCTFail() }
        guard case .stop = of(refusal(503), attempts: 2) else { return XCTFail() }
        guard case .failed = of(refusal(500), attempts: 2) else { return XCTFail() }
    }

    func testWhatCannotPassIsNotTriedAgain() {
        XCTAssertEqual(of(refusal(413)), .refused(.tooLarge, problem: "The Studio refused 1.dng: no"))
        XCTAssertEqual(of(refusal(422, #"{"detail": "1.dng is not a photograph"}"#)),
                       .refused(.notPhotograph, problem: "The Studio refused 1.dng: 1.dng is not a photograph"))
        XCTAssertEqual(of(refusal(404)), .gone)
        guard case .stop = of(refusal(401)) else { return XCTFail() }
        guard case .stop = of(.failed(.pinMismatch)) else { return XCTFail() }
    }

    func testATaskTheSystemDroppedGoesAgainAtOnce() {
        XCTAssertEqual(of(.interrupted, attempts: 9), .retry(after: 0))
    }
}

final class SendRecordTests: XCTestCase {
    func testAnItemGoesFromWaitingToSentAndStaysThere() {
        var send = sample(1)
        send.ready(1)
        XCTAssertEqual(send.item(1)?.state, .prepared)
        let task = send.upload(1)
        XCTAssertEqual(send.item(1)?.state, .uploading(101))
        XCTAssertTrue(send.take(task, ack))
        XCTAssertEqual(send.item(1)?.state, .sent("verified"))
        XCTAssertFalse(send.take(task, refusal(413)))
        send.unreadable(1, why: "late")
        send.lostSource(1)
        send.cancel()
        XCTAssertEqual(send.item(1)?.state, .sent("verified"))
    }

    func testARetryIsPreparedAgainWithItsWaitAndCounted() {
        var send = sample(1)
        let first = send.upload(1)
        send.take(first, refusal(503))
        XCTAssertEqual(send.item(1)?.state, .prepared)
        XCTAssertEqual(send.item(1)?.attempts, 1)
        XCTAssertEqual(send.item(1)?.notBefore, Date(timeIntervalSince1970: 1010))
        let second = send.upload(1)
        XCTAssertEqual(second.serial, 2)
        send.take(second, .interrupted)
        XCTAssertEqual(send.item(1)?.attempts, 1)
        XCTAssertNil(send.item(1)?.notBefore)
    }

    func testALateFailureOfAnEarlierTaskIsIgnoredAndALateSuccessCounts() {
        var send = sample(1)
        let first = send.upload(1)
        send.take(first, refusal(503))
        let second = send.upload(1)
        XCTAssertFalse(send.take(first, refusal(413)))
        XCTAssertEqual(send.item(1)?.state, .uploading(second.id))
        XCTAssertTrue(send.take(first, ack))
        XCTAssertEqual(send.item(1)?.state, .sent("verified"))
    }

    func testAnAnswerForAnotherSendIsIgnored() {
        var send = sample(1)
        _ = send.upload(1)
        XCTAssertFalse(send.take(TransportTask(id: 1, sendID: "old", index: 1, serial: 1), ack))
    }

    func testAForgottenUploadEndsTheSendAndAStopDropsTheRest() {
        var gone = sample(3)
        let first = gone.upload(1)
        gone.take(first, refusal(404))
        XCTAssertEqual(gone.outcome, .gone)
        XCTAssertEqual(gone.items.map(\.state), Array(repeating: .failed(.stopped), count: 3))
        XCTAssertEqual(gone.closing, .done)

        var stopped = sample(3)
        let one = stopped.upload(1)
        stopped.take(one, ack)
        let two = stopped.upload(2)
        stopped.take(two, refusal(401))
        XCTAssertNotNil(stopped.stopped)
        XCTAssertEqual(stopped.items.map(\.state), [.sent("verified"), .failed(.stopped), .failed(.stopped)])
        XCTAssertEqual(stopped.closing, .finish(partial: true))
    }

    func testTheFinishWaitsForEveryFileAndIsPartialWhenOneDidNotGo() {
        var send = sample(2)
        let first = send.upload(1)
        send.take(first, ack)
        XCTAssertEqual(send.closing, .wait)
        let second = send.upload(2)
        XCTAssertEqual(send.closing, .wait)
        var all = send
        all.take(second, ack)
        XCTAssertEqual(all.closing, .finish(partial: false))
        send.take(second, refusal(413))
        XCTAssertEqual(send.closing, .finish(partial: true))
    }

    func testWhatTheStudioLacksIsSentOnceMoreThenCountedMissing() {
        var send = sample(2)
        for index in 1...2 {
            let task = send.upload(index)
            send.take(task, ack)
        }
        send.studioLacks([2]) { _ in true }
        XCTAssertEqual(send.item(2)?.state, .waiting)
        let again = send.upload(2)
        send.take(again, ack)
        send.studioLacks([2]) { _ in true }
        XCTAssertEqual(send.item(2)?.state, .failed(.missing))
        XCTAssertEqual(send.closing, .finish(partial: true))

        var unreadable = sample(1)
        let task = unreadable.upload(1)
        unreadable.take(task, ack)
        unreadable.studioLacks([1]) { _ in false }
        XCTAssertEqual(unreadable.item(1)?.state, .failed(.missing))
    }

    func testAfterARelaunchTheRecordIsSquaredWithTheSystemsTasksAndTheBodies() {
        var send = sample(7)
        send.items[6].bookmark = nil
        let first = send.upload(1)
        send.take(first, ack)
        let alive = send.upload(2)     // the system still has it
        _ = send.upload(3)             // it has lost it, the body is there
        _ = send.upload(4)             // and the body is gone too
        send.ready(5)                  // prepared, the body is there
        let foreign = TransportTask(id: 9, sendID: "old", index: 1, serial: 1)
        let settled = TransportTask(id: 10, sendID: "s1", index: 1, serial: 1)
        let leftover = send.relaunched(tasks: [alive, foreign, settled], bodies: [2, 3, 5])
        XCTAssertEqual(leftover, [foreign, settled])
        XCTAssertEqual(send.items.map(\.state), [
            .sent("verified"), .uploading(102), .prepared, .waiting, .prepared, .waiting, .failed(.chooseAgain)])
    }

    func testAPreparedItemTheSystemAlreadyHasIsNotHandedOverAgain() {
        // The app ended between handing a task over and writing that down.
        var send = sample(1)
        send.ready(1)
        let serial = send.handingOver(1)!
        let task = TransportTask(id: 5, sendID: "s1", index: 1, serial: serial)
        XCTAssertEqual(send.relaunched(tasks: [task], bodies: [1]), [])
        XCTAssertEqual(send.item(1)?.state, .uploading(5))
    }

    func testWhatGoesOnInTheBackgroundAndTheStartScreensLine() {
        var send = sample(155)
        for index in 1...83 {
            let task = send.upload(index)
            send.take(task, ack, at: Double(index))
        }
        for index in 84...95 { _ = send.upload(index) }
        XCTAssertEqual(send.note, "Sending continues in the background for the photographs already prepared (12). "
            + "Open Recce to prepare the rest.")
        XCTAssertEqual(send.startLine, "Sending 83 of 155 to Kitchen")
        XCTAssertEqual(send.recent.count, 20)
        XCTAssertEqual(send.paceLine, "1 photograph a second · about 1 minute left")
        XCTAssertEqual(send.bytesSent, 830)

        var last = sample(2)
        _ = last.upload(1)
        _ = last.upload(2)
        XCTAssertNil(last.paceLine, "nothing until five have completed")
        XCTAssertEqual(last.note, "All are prepared: sending continues in the background.")

        XCTAssertEqual(sample(2).note, "Keep Recce open while it prepares the photographs.")
        XCTAssertEqual(sample(2).paceLine, "preparing…")

        var closing = sample(2)
        let one = closing.upload(1)
        closing.take(one, ack)
        let two = closing.upload(2)
        closing.take(two, refusal(413))
        XCTAssertEqual(closing.paceLine, "closing the upload")
        XCTAssertNil(closing.note)
        closing.outcome = .finished(UploadFinished(photos: 1))
        XCTAssertNil(closing.paceLine)
        XCTAssertEqual(closing.startLine, "1 of 2 photographs sent to Kitchen")
    }

    func testWhatWasNotPreparedBeforeRecceWasClosedIsAskedForAgain() {
        var send = sample(2, bookmarked: false)
        let task = send.upload(1)
        send.take(task, ack)
        _ = send.relaunched(tasks: [], bodies: [])
        send.outcome = .finished(UploadFinished(photos: 1, missing: 1))
        XCTAssertEqual(send.report.detail?.hasPrefix(
            "Not sent: 1 because Recce was closed first: open Add photographs and choose them again (2.dng)."), true)
    }

    func testOnlyAnOldFinishedSendIsStale() {
        var send = sample(1)
        let later = Date(timeIntervalSince1970: 8 * 24 * 3600)
        XCTAssertFalse(send.isStale(at: later))
        send.outcome = .nothing
        XCTAssertTrue(send.isStale(at: later))
        XCTAssertFalse(send.isStale(at: Date(timeIntervalSince1970: 3600)))
    }

    func testTheRecordIsReadBackAsWrittenAndItsBodiesAreSwept() throws {
        let store = SendStore(root: FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString))
        defer { try? FileManager.default.removeItem(at: store.root) }
        var send = sample(3)
        let task = send.upload(1)
        send.take(task, refusal(413))
        _ = send.upload(2)
        send.outcome = .closeFailed("why")
        store.keepBookmarks(of: send)
        store.save(send)
        XCTAssertEqual(store.load(), send, "the bookmarks come back from their own file")
        for name in ["s1-1", "s1-2", "s1-3.part", "old-2"] {
            try Data().write(to: store.bodies.appendingPathComponent(name))
        }
        try Data().write(to: store.thumbnail(sendID: "s1", index: 2))
        XCTAssertEqual(store.bodyIndices(sendID: "s1"), [1, 2])
        store.sweep(keeping: send)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: store.bodies.path), ["s1-2"])
        store.retire()
        XCTAssertNil(store.load())
        XCTAssertTrue(FileManager.default.fileExists(atPath: store.lastURL.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.thumbs.path))
    }
}

final class PreparationWindowTests: XCTestCase {
    private let window = PreparationWindow()

    func testAFifthOfTheFreeSpaceOrTwoGigabytesWhicheverIsLess() {
        XCTAssertEqual(window.budget(held: 0, free: 5_000_000_000), 1_000_000_000)
        XCTAssertEqual(window.budget(held: 1_000_000_000, free: 4_000_000_000), 1_000_000_000)
        XCTAssertEqual(window.budget(held: 0, free: 100_000_000_000), 2_000_000_000)
        XCTAssertEqual(window.budget(held: 10, free: .max), 2_000_000_000)
    }

    func testAsManyAsFitInOrder() {
        let raw = [Int64?](repeating: 50_000_000, count: 100)
        XCTAssertEqual(window.count(next: raw, held: 0, heldCount: 0, free: 100_000_000_000), 40)
        XCTAssertEqual(window.count(next: raw, held: 1_900_000_000, heldCount: 38, free: 100_000_000_000), 2)
        XCTAssertEqual(window.count(next: raw, held: 0, heldCount: 0, free: 5_000_000_000), 20)
    }

    func testAnUnknownSizeIsAssumed() {
        let unknown = [Int64?](repeating: nil, count: 100)
        XCTAssertEqual(window.count(next: unknown, held: 0, heldCount: 0, free: 100_000_000_000), 26)
        XCTAssertEqual(window.count(next: unknown, estimate: 25_000_000, held: 0, heldCount: 0,
                                    free: 100_000_000_000), 80)
    }

    func testNoMoreThanFiveHundredAreHeldHoweverSmall() {
        let small = [Int64?](repeating: 100_000, count: 2000)
        XCTAssertEqual(window.count(next: small, held: 0, heldCount: 0, free: 100_000_000_000), 500)
        XCTAssertEqual(window.count(next: small, held: 49_900_000, heldCount: 499, free: 100_000_000_000), 1)
        XCTAssertEqual(window.count(next: small, held: 50_000_000, heldCount: 500, free: 100_000_000_000), 0)
    }

    func testOneGoesAloneThoughLargerThanTheWindowUnlessThePhoneIsFull() {
        XCTAssertEqual(window.count(next: [50_000_000], held: 0, heldCount: 0, free: 400_000_000), 1)
        XCTAssertEqual(window.count(next: [50_000_000], held: 100_000_000, heldCount: 1, free: 200_000_000), 0)
        XCTAssertEqual(window.count(next: [50_000_000], held: 0, heldCount: 0, free: 320_000_000), 0)
    }
}

final class RawLostTests: XCTestCase {
    private let dng = PickedName.dng

    private func lost(_ offered: [UTType], _ way: PickedName.Way, _ got: UTType?) -> RawLost? {
        PickedName.rawLost(offered: offered, way: way, got: got, reason: "the picker gave no file")
    }

    func testARenditionInPlaceOfAnOfferedRawIsADowngrade() {
        XCTAssertEqual(lost([dng, .jpeg], .anyImage, .jpeg),
                       RawLost(sentAs: "JPEG", reason: "DNG: the picker gave no file"))
        XCTAssertEqual(lost([dng, .heic], .data, .heic)?.sentAs, "HEIC")
        XCTAssertEqual(lost([dng], .data, nil)?.sentAs, "another format")
    }

    func testARawFileOrNoRawOfferIsNot() {
        XCTAssertNil(lost([dng, .jpeg], .dng, dng))
        XCTAssertNil(lost([dng], .raw, nil))
        XCTAssertNil(lost([dng], .data, dng))
        XCTAssertNil(lost([.jpeg], .anyImage, .jpeg))
        XCTAssertNil(lost([.heic, .jpeg], .heic, .heic))
    }

    func testTheResultSaysWhatWentInItsPlaceAndWhy() {
        let why = RawLost(sentAs: "JPEG", reason: "DNG: the picker gave no file")
        var report = UploadReport(total: 1, received: 1)
        report.imported = .counted(.init(stored: 1))
        report.downgraded = [.init(name: "IMG_1.jpeg", lost: why)]
        XCTAssertEqual(report.detail, "1 sent as JPEG (IMG_1.jpeg): its RAW original could not be read "
            + "(DNG: the picker gave no file).")
        XCTAssertTrue(report.troubled)
        report.downgraded = (1...5).map { .init(name: "\($0).jpeg", lost: why) }
        XCTAssertEqual(report.detail, "5 sent as JPEG (1.jpeg, 2.jpeg, 3.jpeg and 2 more): their RAW originals "
            + "could not be read (DNG: the picker gave no file).")
    }

    func testOnlyWhatWasSentIsSaidToHaveGone() {
        var send = sample(2)
        for index in 1...2 {
            send.prepared(index, name: "\(index).jpeg", bytes: 1, bodyBytes: 2, sha256: "h", boundary: "b",
                          rawLost: RawLost(sentAs: "JPEG", reason: "DNG: no"))
        }
        let one = send.upload(1)
        send.take(one, ack)
        let two = send.upload(2)
        send.take(two, refusal(413))
        XCTAssertEqual(send.report.downgraded.map(\.name), ["1.jpeg"])
    }
}

final class MosaicTests: XCTestCase {
    private func layout(_ count: Int, _ width: CGFloat) -> [CGFloat] {
        let made = MosaicLayout(count: count, width: width)
        XCTAssertLessThanOrEqual(made.height, 300, "\(count) at \(width)")
        XCTAssertLessThanOrEqual(CGFloat(made.columns) * made.side + CGFloat(made.columns - 1) * 2, width)
        XCTAssertGreaterThanOrEqual(made.columns * made.rows, min(count, 300))
        return [CGFloat(made.columns), CGFloat(made.rows), made.side]
    }

    func testColumnsAndTileSizeFollowTheCountAndTheWidth() {
        XCTAssertEqual(layout(1, 353), [6, 1, 56])
        XCTAssertEqual(layout(12, 353), [6, 2, 56])
        XCTAssertEqual(layout(155, 353), [14, 12, 23])
        XCTAssertEqual(layout(300, 353), [19, 16, 16])
        XCTAssertEqual(layout(2000, 353), [19, 16, 16])
        XCTAssertEqual(layout(1, 700), [12, 1, 56])
        XCTAssertEqual(layout(12, 700), [12, 1, 56])
        XCTAssertEqual(layout(155, 700), [20, 8, 33])
        XCTAssertEqual(layout(300, 700), [28, 11, 23])
        XCTAssertEqual(layout(2000, 700), layout(300, 700))
    }

    func testAboveThreeHundredTheLatestAreShownAndTheRestCounted() {
        XCTAssertEqual(MosaicLayout.window(total: 155, answeredThrough: 100, columns: 16), 0..<155)
        XCTAssertEqual(MosaicLayout.window(total: 2000, answeredThrough: 0, columns: 20), 0..<300)
        XCTAssertEqual(MosaicLayout.window(total: 2000, answeredThrough: 240, columns: 20), 0..<300)
        XCTAssertEqual(MosaicLayout.window(total: 2000, answeredThrough: 241, columns: 20), 20..<320)
        XCTAssertEqual(MosaicLayout.window(total: 2000, answeredThrough: 260, columns: 20), 20..<320)
        XCTAssertEqual(MosaicLayout.window(total: 2000, answeredThrough: 2000, columns: 20), 1700..<2000)
        XCTAssertEqual(MosaicLayout.more(total: 2145, locale: Locale(identifier: "en_US")), "and 1,845 more")
        XCTAssertNil(MosaicLayout.more(total: 300))
    }

    func testTheRateNeedsFiveCompletionsSpreadInTime() {
        let at = { (seconds: [Double]) in seconds.map { Date(timeIntervalSince1970: $0) } }
        XCTAssertNil(SendPace.perSecond(at([0, 1, 2, 3])))
        XCTAssertNil(SendPace.perSecond(at([0, 0, 0, 0, 0.5])))
        XCTAssertEqual(SendPace.perSecond(at([0, 1, 2, 3, 4])), 1)
        // Only the last twenty count.
        XCTAssertEqual(SendPace.perSecond(at([-1000] + (0..<20).map { Double($0) / 2 })), 2)
    }

    func testTheWordsForTheRateAndTheTimeLeft() {
        XCTAssertEqual(SendPace.words(rate: 2.4, left: 100), "2.4 photographs a second · under a minute left")
        XCTAssertEqual(SendPace.words(rate: 1, left: 60), "1 photograph a second · about 1 minute left")
        XCTAssertEqual(SendPace.words(rate: 2, left: 360), "2 photographs a second · about 3 minutes left")
        XCTAssertEqual(SendPace.words(rate: 0.5, left: 1800), "0.5 photographs a second · about 1 hour left")
        XCTAssertEqual(SendPace.words(rate: 0.5, left: 5400), "0.5 photographs a second · about 3 hours left")
        XCTAssertEqual(SendPace.words(rate: 12.6, left: 0), "13 photographs a second")
        XCTAssertEqual(SendPace.words(rate: 0.02, left: 1), "under 0.1 photographs a second · under a minute left")
    }

    func testEachItemStateHasItsTile() {
        XCTAssertEqual(TileState.of(.waiting, sending: false), .dim)
        XCTAssertEqual(TileState.of(.prepared, sending: false), .ready)
        XCTAssertEqual(TileState.of(.uploading(1), sending: false), .ready)
        XCTAssertEqual(TileState.of(.uploading(1), sending: true), .sending)
        XCTAssertEqual(TileState.of(.sent("verified"), sending: false), .lit)
        XCTAssertEqual(TileState.of(.sent("duplicate"), sending: false), .lit)
        XCTAssertEqual(TileState.of(.refused(.tooLarge), sending: false), .red)
        XCTAssertEqual(TileState.of(.damaged, sending: false), .red)
        XCTAssertEqual(TileState.of(.failed(.unreadable), sending: false), .red)
        XCTAssertEqual(TileState.of(.failed(.missing), sending: false), .red)
        for why in [UploadReport.Why.cancelled, .stopped, .chooseAgain] {
            XCTAssertEqual(TileState.of(.failed(why), sending: false), .dim)
        }
    }

    func testTheMosaicInWords() {
        var send = sample(155)
        for index in 1...30 {
            let task = send.upload(index)
            send.take(task, ack)
        }
        let refused = send.upload(31)
        send.take(refused, refusal(413))
        XCTAssertEqual(send.spoken, "30 of 155 sent, 1 refused")
        XCTAssertEqual(send.answeredThrough, 31)
        send.items[31].state = .damaged
        send.unreadable(33, why: "x")
        XCTAssertEqual(send.spoken, "30 of 155 sent, 1 refused, 1 damaged, 1 failed")
    }

    func testAThumbnailIsSmallAndKeepsTheShape() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let picture = UIGraphicsImageRenderer(size: CGSize(width: 800, height: 400), format: format)
            .jpegData(withCompressionQuality: 0.8) { $0.fill(CGRect(x: 0, y: 0, width: 400, height: 400)) }
        let source = dir.appendingPathComponent("a.jpg")
        try picture.write(to: source)
        let small = dir.appendingPathComponent("thumb.jpg")
        Thumbnail.write(of: source, to: small)
        let made = try XCTUnwrap(UIImage(contentsOfFile: small.path))
        XCTAssertEqual(made.size, CGSize(width: 96, height: 48))
    }
}

/// Answers the start and the finish; the files are answered by the fake uploader through the same session.
private final class CoordinatorStub: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var log: [String] = []
    nonisolated(unsafe) private static var finishDown = 0

    static var requests: [String] { lock.withLock { log } }
    static func reset(finishFails: Int = 0) { lock.withLock { log = []; finishDown = finishFails } }

    static var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [CoordinatorStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        var path = request.url!.lastPathComponent
        if let query = request.url!.query { path += "?" + query }
        let down = Self.lock.withLock { () -> Bool in
            Self.log.append(path)
            guard path.hasPrefix("finish"), Self.finishDown > 0 else { return false }
            Self.finishDown -= 1
            return true
        }
        if down {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        let body = path == "uploads" ? #"{"run_id": "r1"}"#
            : path == "files" ? #"{"photo_id": "a", "sha256": "0", "bytes": 1, "status": "verified"}"#
            : #"{"photos": 0}"#
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

@MainActor
final class SendCoordinatorTests: XCTestCase {
    private var dir: URL!
    private var harnesses: [SendHarness] = []

    override func setUp() async throws {
        CoordinatorStub.reset()
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: dir)
        harnesses.forEach { $0.remove() }
        harnesses = []
    }

    /// `ahead` bodies at a time; nil for all of them.
    private func harness(ahead: Int? = nil) -> SendHarness {
        var window = PreparationWindow()
        // A body of one of these files is between 300 and 600 bytes.
        if let ahead { window.cap = Int64(ahead - 1) * 600 }
        let made = SendHarness(client: CoordinatorStub.client, window: window)
        harnesses.append(made)
        return made
    }

    private func files(_ count: Int) throws -> [PhotoSource] {
        try (1...count).map { i in
            let url = dir.appendingPathComponent("\(i).jpg")
            try Data([UInt8(i)]).write(to: url)
            return PhotoSource.file(url)
        }
    }

    private func library(_ count: Int) throws -> [PhotoSource] {
        try (1...count).map { i in
            let url = dir.appendingPathComponent("lib-\(i).jpg")
            try Data([UInt8(i)]).write(to: url)
            return PhotoSource(label: "Photograph \(i)", libraryID: "asset-\(i)", offered: ["public.jpeg"]) {
                OutgoingFile(url: url, filename: "lib-\(i).jpg")
            }
        }
    }

    private var finishes: [String] { CoordinatorStub.requests.filter { $0.hasPrefix("finish") } }
    private let took = TransportResult.answer(200, Data(
        #"{"photo_id": "a", "sha256": "0", "bytes": 1, "status": "verified"}"#.utf8))

    func testASendCarriesOnWithTheTasksTheSystemKept() async throws {
        let app = harness()
        await app.start(try files(5))
        await app.answer()
        await app.answer()
        let kept = app.transport.pending.map(\.task)
        XCTAssertEqual(kept.map(\.index), [3, 4, 5])
        await app.relaunch(surviving: kept)
        XCTAssertEqual(app.record?.sent, 2)
        XCTAssertTrue(app.transport.handed.isEmpty, "nothing is handed over twice")
        XCTAssertEqual(finishes, [])
        for task in kept { app.transport.onComplete?(task, took) }
        await app.run()
        XCTAssertEqual(app.record?.sent, 5)
        XCTAssertEqual(app.record?.isDone, true)
        XCTAssertEqual(finishes, ["finish"])
    }

    func testFilesNotYetPreparedArePreparedAgainAfterARelaunch() async throws {
        let app = harness(ahead: 2)
        await app.start(try files(5))
        await app.answer()
        await app.answer()
        XCTAssertEqual(app.record?.held, 2)
        XCTAssertEqual(app.record?.toPrepare, 1)
        // The system kept nothing: the bodies on disk go again, the rest is read through its bookmark.
        await app.relaunch()
        XCTAssertEqual(app.transport.handed.map(\.index), [3, 4])
        await app.run()
        XCTAssertEqual(app.record?.sent, 5)
        XCTAssertEqual(finishes, ["finish"])
    }

    func testLibraryPhotographsNotPreparedBeforeARelaunchAreAskedForAgain() async throws {
        let app = harness(ahead: 2)
        await app.start(try library(5))
        let kept = app.transport.pending.map(\.task)
        XCTAssertEqual(kept.map(\.index), [1, 2])
        XCTAssertEqual(app.record?.item(1)?.libraryID, "asset-1")
        XCTAssertEqual(app.record?.item(1)?.offered, ["public.jpeg"])
        await app.relaunch(surviving: kept)
        XCTAssertEqual(app.record?.items.suffix(3).map(\.state), Array(repeating: .failed(.chooseAgain), count: 3))
        XCTAssertEqual(finishes, [])
        for task in kept { app.transport.onComplete?(task, took) }
        await app.run()
        XCTAssertEqual(finishes, ["finish?partial=true"])
        XCTAssertEqual(app.report.notSent.map(\.why), [.chooseAgain, .chooseAgain, .chooseAgain])
    }

    func testAFileThatCannotBeReadBehindTheFrontWaits() async throws {
        let app = harness()
        app.inFront = false
        let file = try files(1)[0]
        let locked = Locked()
        await app.start([PhotoSource(label: "Photograph 1") {
            if await locked.isLocked { throw URLError(.cannotOpenFile) }
            return try await file.open()
        }])
        XCTAssertEqual(app.record?.item(1)?.state, .waiting)
        await locked.unlock()
        app.inFront = true
        app.coordinator.resume()
        await app.run()
        XCTAssertEqual(app.record?.sent, 1)
    }

    func testADroppedTaskGoesAgainFromTheSameBody() async throws {
        let app = harness()
        await app.start(try files(1))
        let first = app.transport.pending[0]
        app.transport.cancel([first.task])
        app.transport.onComplete?(first.task, .interrupted)
        await app.coordinator.settle()
        XCTAssertEqual(app.transport.handed.map(\.serial), [1, 2])
        XCTAssertEqual(app.transport.handed[1].body, first.job.body)
        XCTAssertTrue(FileManager.default.fileExists(atPath: first.job.body.path))
        await app.run()
        XCTAssertFalse(FileManager.default.fileExists(atPath: first.job.body.path))
    }

    func testAFinishThatDoesNotReachTheStudioIsAskedAgainLater() async throws {
        CoordinatorStub.reset(finishFails: 4)
        let app = harness()
        await app.send(try files(1))
        XCTAssertEqual(app.record?.isDone, false)
        XCTAssertEqual(app.record?.problem?.hasPrefix("The Studio has not closed the upload."), true)
        app.coordinator.resume()
        await app.run()
        XCTAssertEqual(app.record?.isDone, true)
        XCTAssertEqual(finishes.count, 5)
    }

    func testASecondSendIsRefusedUntilTheFirstHasEnded() async throws {
        let app = harness()
        await app.start(try files(1))
        let why = await app.start(try files(1))
        XCTAssertEqual(why, "Photographs are still being sent to Kitchen. Cancel that send first.")
        await app.run()
        let again = await app.send(try files(1))
        XCTAssertNil(again)
    }

    func testAResultSeenIsForgotten() async throws {
        let app = harness()
        await app.send(try files(1))
        app.coordinator.acknowledge()
        XCTAssertNil(app.record)
        await app.relaunch()
        XCTAssertNil(app.record)
    }
}

private actor Locked {
    private(set) var isLocked = true
    func unlock() { isLocked = false }
}
