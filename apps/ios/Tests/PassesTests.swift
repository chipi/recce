import XCTest
@testable import Recce

private func decoded(_ json: String) throws -> PhoneSummary {
    let decoder = JSONDecoder()
    decoder.keyDecodingStrategy = .convertFromSnakeCase
    return try decoder.decode(PhoneSummary.self, from: Data(json.utf8))
}

private func summary(seen: String? = nil, stop: String? = nil, running: Bool = false, pass: Bool = false) -> PhoneSummary {
    PhoneSummary(pass: pass ? .init(madeAt: nil) : nil, running: running,
                 offers: PhoneOffers(seen: seen, stop: stop))
}

/// Answers each request and each reading in turn; the last answer stands.
private final class Studio: PassCalls, @unchecked Sendable {
    var asks: [Error?] = [nil]
    var reads: [Result<PhoneSummary, Error>] = [.success(summary())]
    private(set) var asked: [PassAsk] = []
    private(set) var read = 0
    var held: (() async -> Void)?

    func askPass(projectID: String, _ ask: PassAsk) async throws {
        asked.append(ask)
        await held?()
        if let error = asks.count > 1 ? asks.removeFirst() : asks[0] { throw error }
    }

    func phoneSummary(projectID: String) async throws -> PhoneSummary {
        read += 1
        return try (reads.count > 1 ? reads.removeFirst() : reads[0]).get()
    }
}

private let lost = StudioError.transport("the network connection was lost")
private let look = PhoneOffers.Offer(id: "first-look", label: "Make a first look",
                                     confirm: "Makes the cameras and their points · runs on x3")

@MainActor
private func sender(clock: @escaping () -> Date = Date.init) -> PassSender {
    PassSender(now: clock, pause: {})
}

final class PassOfferTests: XCTestCase {
    func testTheOffersAreDrawnAsTheStudioSaysThem() throws {
        let phone = try decoded("""
        {"pass": {"made_at": null}, "offers": {"seen": "job-1", "stop": null, "starts": [], "additions": [
         {"id": "dense", "label": "Dense mesh", "confirm": "Build it · runs on x3", "reason": null},
         {"id": "splat", "label": "Make the splat again", "confirm": "Train a splat",
          "reason": "No render node here can train a splat", "failed": "Splat failed: no memory"}]}}
        """)
        let blocks = ProjectBlocks.with(phone)
        XCTAssertEqual(blocks.additions.map(\.label), ["Dense mesh", "Make the splat again"])
        XCTAssertNil(blocks.additions[0].reason)
        XCTAssertEqual(blocks.additions[1].reason, "No render node here can train a splat")
        XCTAssertEqual(blocks.additions[1].failed, "Splat failed: no memory")
        XCTAssertEqual(blocks.seen, "job-1")
        let ask = PassAsk.add(blocks.additions[0], seen: blocks.seen)
        XCTAssertEqual([ask.title, ask.message, ask.yes], ["+ Dense mesh", "Build it · runs on x3", "Start"])
        XCTAssertEqual(ask.what.path, "add/dense")
        XCTAssertEqual(PassAsk.stop("job-2").what.path, "stop/job-2")
        XCTAssertEqual(PassAsk.stop("job-2").yes, "Stop")
    }

    func testAnOlderStudioOrTheSwitchOffShowsNoButtons() throws {
        let blocks = ProjectBlocks.with(try decoded(#"{"pass": null, "running": false}"#))
        XCTAssertTrue(blocks.starts.isEmpty && blocks.additions.isEmpty)
        XCTAssertNil(blocks.stop)
        XCTAssertEqual(blocks.noPass, ProjectBlocks.noPassWords)
    }

    func testWithStartsTheStudioIsNotNamedAsThePlaceToStart() {
        var phone = summary()
        phone.offers?.starts = [look]
        XCTAssertEqual(ProjectBlocks.with(phone).noPass, "No full pass yet.")
    }

    func testNothingCanBeAskedWhileTheStudioDoesNotAnswer() {
        XCTAssertFalse(ProjectBlocks.with(summary(), reachable: false).canStart)
    }
}

private extension ProjectBlocks {
    static func with(_ phone: PhoneSummary, reachable: Bool = true) -> ProjectBlocks {
        ProjectBlocks(project: ProjectSummary(id: "p", name: "Boat", photoCount: 3), detail: nil, phone: phone,
                      size: nil, send: nil, waiting: [], keptVideos: (0, 0), reachable: reachable)
    }
}

@MainActor
final class PassSenderTests: XCTestCase {
    private let ask = PassAsk.start(look, seen: nil)

    func testAStartIsSentOnceAndTheProjectIsReadAgain() async {
        let studio = Studio()
        studio.reads = [.success(summary(seen: "job-1", stop: "job-1", running: true))]
        let passes = sender()
        let read = await passes.send(ask, projectID: "p", to: studio)
        XCTAssertEqual(studio.asked.count, 1)
        XCTAssertEqual(read?.offers?.stop, "job-1")
        XCTAssertNil(passes.message)
        XCTAssertFalse(passes.sending)
    }

    func testASecondTapWhileTheFirstIsOnItsWaySendsNothing() async {
        let studio = Studio()
        let passes = sender()
        var second: PhoneSummary?
        studio.held = { second = await passes.send(self.ask, projectID: "p", to: studio) }
        _ = await passes.send(ask, projectID: "p", to: studio)
        XCTAssertEqual(studio.asked.count, 1)
        XCTAssertNil(second)
    }

    func testARefusalIsSaidInTheStudiosWords() async {
        let studio = Studio()
        studio.asks = [StudioError.http(409, "a job is already running for this project")]
        let passes = sender()
        _ = await passes.send(ask, projectID: "p", to: studio)
        XCTAssertEqual(passes.message, "a job is already running for this project")
        XCTAssertEqual(studio.asked.count, 1)
    }

    func testALostAnswerIsAskedAgainAndTheRefusalOfTheSecondSaysItStarted() async {
        let studio = Studio()
        studio.asks = [lost, StudioError.http(409, "A pass was started since this screen was read")]
        studio.reads = [.success(summary(seen: "job-1", stop: "job-1", running: true))]
        let passes = sender()
        let read = await passes.send(ask, projectID: "p", to: studio)
        XCTAssertEqual(studio.asked, [ask, ask])
        XCTAssertEqual(read?.offers?.seen, "job-1")
        XCTAssertNil(passes.message)
    }

    func testARequestThatNeverArrivedIsSentAgain() async {
        let studio = Studio()
        studio.asks = [lost, nil]
        studio.reads = [.success(summary(seen: "job-1", running: true))]
        let passes = sender()
        _ = await passes.send(ask, projectID: "p", to: studio)
        XCTAssertEqual(studio.asked.count, 2)
        XCTAssertNil(passes.message)
    }

    func testLongAfterTheTapNothingIsSentAndTheStudioIsReadUntilItAnswers() async {
        for (answer, said) in [(summary(seen: nil), "Nothing was started: the Studio did not get the request."),
                               (summary(seen: "job-1", running: true), nil)] {
            var time = Date(timeIntervalSince1970: 0)
            let studio = Studio()
            studio.asks = [lost]
            studio.reads = [.failure(lost), .failure(lost), .success(answer)]
            let passes = sender { defer { time += PassSender.resendFor + 1 }; return time }
            _ = await passes.send(ask, projectID: "p", to: studio)
            XCTAssertEqual(studio.asked.count, 1)
            XCTAssertEqual(studio.read, 3)
            XCTAssertEqual(passes.message, said)
        }
    }

    func testAStopIsDoneWhenThatPassIsNoLongerTheOneToStop() {
        let stop = PassAsk.stop("job-1")
        XCTAssertTrue(stop.done(summary(seen: "job-1", stop: nil)))
        XCTAssertFalse(stop.done(summary(seen: "job-1", stop: "job-1", running: true)))
    }
}

@MainActor
final class PassSenderEndTests: XCTestCase {
    private let ask = PassAsk.start(look, seen: nil)

    private func away() -> Studio {
        let studio = Studio()
        studio.asks = [lost]
        studio.reads = [.failure(lost)]
        return studio
    }

    func testWhileTheStudioStaysAwayTheAskingEndsAfterFiveMinutesAndSaysSo() async {
        for (wanted, said) in [(ask, "Could not tell whether it started. Look again when the Studio is back."),
                               (PassAsk.stop("job-1"),
                                "Could not tell whether the pass stopped. Look again when the Studio is back.")] {
            var time = Date(timeIntervalSince1970: 0)
            let studio = away()
            let passes = sender { defer { time += 100 }; return time }
            let read = await passes.send(wanted, projectID: "p", to: studio)
            XCTAssertNil(read)
            XCTAssertEqual(passes.message, said)
            XCTAssertFalse(passes.sending)
            XCTAssertLessThan(studio.read, 4)
        }
    }

    func testTheAskingEndsWithTheScreen() async {
        let studio = away()
        let passes = PassSender(pause: { try? await Task.sleep(for: .milliseconds(5)) })
        var answered = false
        passes.begin(ask, projectID: "p", to: studio) { _ in answered = true }
        let running = passes.task
        while studio.asked.count < 2 { try? await Task.sleep(for: .milliseconds(5)) }
        passes.cancel()
        await running?.value
        let asked = studio.asked.count
        try? await Task.sleep(for: .milliseconds(40))
        XCTAssertEqual(studio.asked.count, asked)
        XCTAssertFalse(answered)
        XCTAssertFalse(passes.sending)
        XCTAssertNil(passes.message)
    }

    func testWhatWasReadIsHandedToTheScreen() async {
        let studio = Studio()
        studio.reads = [.success(summary(seen: "job-1"))]
        let passes = sender()
        var read: PhoneSummary?
        passes.begin(ask, projectID: "p", to: studio) { read = $0 }
        passes.begin(ask, projectID: "p", to: studio) { _ in XCTFail("a second tap") }
        await passes.task?.value
        XCTAssertEqual(studio.asked.count, 1)
        XCTAssertEqual(read?.offers?.seen, "job-1")
        XCTAssertNil(passes.task)
    }
}
