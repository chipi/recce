import XCTest
@testable import Recce

private func decoded<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
    let decoder = JSONDecoder()
    decoder.keyDecodingStrategy = .convertFromSnakeCase
    return try decoder.decode(type, from: Data(json.utf8))
}

private func summary(_ id: String, name: String = "Kitchen2", count: Int? = 155, updated: String? = nil,
                     pass: Bool? = nil, share: Double? = nil, thumbnail: String? = nil,
                     archived: Bool? = nil) -> ProjectSummary {
    ProjectSummary(id: id, name: name, photoCount: count, updatedAt: updated, archived: archived,
                   hasFullPass: pass, placedShare: share, thumbnail: thumbnail)
}

private func temporaryDefaults() -> UserDefaults {
    let name = "projects-\(UUID().uuidString)"
    let defaults = UserDefaults(suiteName: name)!
    defaults.removePersistentDomain(forName: name)
    return defaults
}

final class RecentProjectsTests: XCTestCase {
    private let home = ProjectScope(studio: "e2e-studio", catalog: "cat-a")

    func testTheLastOpenedComesFirstPerStudioAndCatalog() {
        let recents = RecentProjects(defaults: temporaryDefaults())
        for id in ["a", "b", "c", "a"] { recents.opened(id, in: home) }
        XCTAssertEqual(recents.ids(in: home), ["a", "c", "b"])
        XCTAssertEqual(recents.ids(in: ProjectScope(studio: "e2e-studio", catalog: "cat-b")), [])
        XCTAssertEqual(recents.ids(in: ProjectScope(studio: "other", catalog: "cat-a")), [])
        for n in 0..<20 { recents.opened("p\(n)", in: home) }
        XCTAssertEqual(recents.ids(in: home).count, RecentProjects.kept)
    }

    func testADeletedOrArchivedProjectDropsOutOfTheRow() {
        let all = [summary("a"), summary("b"), summary("c", archived: true)]
        XCTAssertEqual(RecentProjects.row(all, opened: ["gone", "b", "c", "a"]).map(\.id), ["b", "a"])
    }

    func testWithNothingOpenedHereTheStudiosLatestStandIn() {
        let all = [summary("a", updated: "2026-12-23T10:00:00Z"), summary("b", updated: "2026-12-24T10:00:00Z")]
        XCTAssertEqual(RecentProjects.row(all, opened: []).map(\.id), ["b", "a"])
        XCTAssertEqual(RecentProjects.row(all, opened: ["gone"]).map(\.id), ["b", "a"])
    }

    func testTheCachedListIsReadForItsOwnScopeOnly() {
        let cache = ProjectListCache(defaults: temporaryDefaults())
        cache.save([summary("a", share: 0.9, thumbnail: "t")], in: home)
        XCTAssertEqual(cache.load(in: home), [summary("a", share: 0.9, thumbnail: "t")])
        XCTAssertEqual(cache.load(in: ProjectScope(studio: "e2e-studio", catalog: "cat-b")), [])
    }
}

final class OpenProjectTests: XCTestCase {
    func testTheOpenProjectComesBackAfterARelaunch() {
        let defaults = temporaryDefaults()
        XCTAssertEqual(OpenProject.restored(defaults), [])
        OpenProject.save(["prj-a"], defaults)
        XCTAssertEqual(OpenProject.restored(defaults), ["prj-a"])
        OpenProject.save([], defaults)
        XCTAssertEqual(OpenProject.restored(defaults), [])
    }

    func testAProjectThatIsGoneIsLeft() {
        XCTAssertEqual(OpenProject.kept(["a"], listed: ["a", "b"]), ["a"])
        XCTAssertEqual(OpenProject.kept(["a"], listed: ["b"]), [])
        XCTAssertEqual(OpenProject.kept([], listed: []), [])
    }
}

final class ProjectCardTests: XCTestCase {
    func testTheStudiosSummaryCarriesTheShareAndThePicture() throws {
        let p = try decoded(ProjectSummary.self, """
        {"id": "p", "name": "Boat", "photo_count": 3, "has_full_pass": true, "placed_share": 0.89,
         "thumbnail": "2026-12-24T10:00:00Z"}
        """)
        XCTAssertEqual(p.placedShare, 0.89)
        XCTAssertEqual(p.thumbnail, "2026-12-24T10:00:00Z")
    }

    func testWithAPassAndWithout() {
        let with = ProjectCard(summary("p", pass: true, share: 0.894))
        XCTAssertEqual(with.photographs, "155 photographs")
        XCTAssertEqual(with.mark, .placed(percent: 89))
        XCTAssertEqual(with.mark?.words, "89% placed")
        XCTAssertEqual(with.spoken, "Kitchen2, 155 photographs, 89 percent placed")
        let without = ProjectCard(summary("p", count: 1, pass: false, share: nil))
        XCTAssertNil(without.mark)
        XCTAssertEqual(without.spoken, "Kitchen2, 1 photograph")
        XCTAssertEqual(ProjectCard(summary("p", pass: true)).mark, .fullPass)
    }

    func testTheMarkFollowsTheStudiosOutcome() throws {
        func card(_ outcome: String) throws -> ProjectCard {
            ProjectCard(try decoded(ProjectSummary.self, """
            {"id": "p", "name": "Boat", "has_full_pass": true, "placed_share": 0.7, "outcome": \(outcome)}
            """))
        }
        let complete = try card(#"{"state": "complete", "poor": false, "reasons": []}"#)
        XCTAssertEqual(complete.mark, .complete)
        XCTAssertEqual(complete.mark?.words, "Photographs placed")
        XCTAssertEqual(complete.spoken, "Boat, photographs placed")
        let partial = try card(#"{"state": "partial", "poor": false, "reasons": ["14 were not placed"]}"#)
        XCTAssertEqual(partial.mark?.words, "Partial result")
        XCTAssertEqual(partial.spoken, "Boat, warning, partial result")
        XCTAssertEqual(try card(#"{"state": "partial", "poor": true}"#).mark?.words, "Poor result")
    }

    func testWithoutAnOutcomeTheShareIsSaidAndNothingIsJudged() throws {
        XCTAssertEqual(ProjectCard(summary("p", pass: true, share: 0.62)).mark, .placed(percent: 62))
        // A state a newer Studio invents is not guessed at.
        var other = summary("p", pass: true, share: 0.62)
        other.outcome = Outcome(state: "splendid")
        XCTAssertEqual(ProjectCard(other).mark, .placed(percent: 62))
        // Nothing to mark without a pass, whatever is said.
        var none = summary("p", pass: false)
        none.outcome = Outcome(state: "complete")
        XCTAssertNil(ProjectCard(none).mark)
    }

    func testWithoutAPictureThereIsAnInitialAndNothingToFetch() {
        let card = ProjectCard(summary("p", name: "  boat"))
        XCTAssertEqual(card.initial, "B")
        XCTAssertNil(card.pictureKey)
    }

    func testWithoutAPictureTheNewestPhotographStandsIn() throws {
        let p = try decoded(ProjectSummary.self, """
        {"id": "p", "name": "Boat", "photo_count": 3, "thumbnail": null,
         "latest_photo": {"run_id": "run-1", "photo_id": "000003.jpg"}}
        """)
        XCTAssertEqual(p.latestPhoto, .init(runId: "run-1", photoId: "000003.jpg"))
        let first = try XCTUnwrap(ThumbnailStore.key(p))
        var newer = p
        newer.latestPhoto = .init(runId: "run-1", photoId: "000004.jpg")
        XCTAssertNotEqual(ThumbnailStore.key(newer), first)
        var own = p
        own.thumbnail = "t1"
        XCTAssertNotEqual(ThumbnailStore.key(own), first)
    }

    func testThePicturesKeyFollowsTheProjectItsChangesAndThePicture() throws {
        let base = summary("p", updated: "u1", thumbnail: "t1")
        let key = try XCTUnwrap(ThumbnailStore.key(base))
        XCTAssertEqual(ThumbnailStore.key(base), key)
        for other in [summary("p", updated: "u2", thumbnail: "t1"), summary("p", updated: "u1", thumbnail: "t2"),
                      summary("q", updated: "u1", thumbnail: "t1")] {
            XCTAssertNotEqual(ThumbnailStore.key(other), key)
        }
        XCTAssertFalse(try XCTUnwrap(ThumbnailStore.key(summary("../x", thumbnail: "t"))).contains("/"))
    }

    @MainActor
    func testAPictureIsReadOnceAndAnOlderOneStandsInWhenTheStudioIsAway() async throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("thumbs-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        let jpeg = UIGraphicsImageRenderer(size: CGSize(width: 4, height: 4)).jpegData(withCompressionQuality: 0.8) {
            UIColor.red.setFill()
            $0.fill(CGRect(x: 0, y: 0, width: 4, height: 4))
        }
        var reads = 0
        let first = summary("p", updated: "u1", thumbnail: "t1")
        for _ in 0..<2 {
            let store = ThumbnailStore(folder: folder)
            let image = await store.image(for: first) { reads += 1; return jpeg }
            XCTAssertNotNil(image)
        }
        XCTAssertEqual(reads, 1)
        let away = await ThumbnailStore(folder: folder).image(for: summary("p", updated: "u2", thumbnail: "t1")) {
            throw StudioError.transport("away")
        }
        XCTAssertNotNil(away)
        _ = await ThumbnailStore(folder: folder).image(for: summary("p", updated: "u3", thumbnail: "t1")) { jpeg }
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: folder.path).count, 1)
    }

    func testTheGridIsNewestFirstSearchedByNameOrTagWithArchivedApart() {
        var tagged = summary("t", name: "Desk", updated: "2026-12-01T00:00:00Z")
        tagged.tags = ["boat"]
        let all = [summary("a", name: "Boat", updated: "2026-12-02T00:00:00Z"), tagged,
                   summary("z", name: "Boat old", updated: "2026-12-03T00:00:00Z", archived: true)]
        XCTAssertEqual(ProjectCard.grid(all, query: "").current.map(\.id), ["a", "t"])
        XCTAssertEqual(ProjectCard.grid(all, query: "BOAT").current.map(\.id), ["a", "t"])
        XCTAssertEqual(ProjectCard.grid(all, query: "boat").archived.map(\.id), ["z"])
        XCTAssertEqual(ProjectCard.grid(all, query: "desk").archived, [])
    }
}

final class ProjectScreenTests: XCTestCase {
    private let utc = TimeZone(identifier: "UTC")!

    private func blocks(_ project: ProjectSummary, detail: ProjectDetail? = nil, phone: PhoneSummary? = nil,
                        size: SizeState? = nil, send: SendState? = nil, waiting: [PhoneWaiting] = [],
                        videos: (count: Int, bytes: Int64) = (0, 0), reachable: Bool = true) -> ProjectBlocks {
        ProjectBlocks(project: project, detail: detail, phone: phone, size: size, send: send, waiting: waiting,
                      keptVideos: videos, reachable: reachable, timeZone: utc)
    }

    func testAPassShowsItsLineAndDate() throws {
        let phone = try decoded(PhoneSummary.self, """
        {"name": "Kitchen2", "running": false, "products": [], "warnings": [],
         "pass": {"reconstruction": "rec-1", "made_at": "2026-12-24T14:03:05.123456+00:00"},
         "photographs": {"sent": 155, "placed": 139, "added": 0, "removed": 0}}
        """)
        let detail = try decoded(ProjectDetail.self, """
        {"runs": [{"run_id": "a", "started_at": "2026-12-23T09:00:00Z"}, {"run_id": "b", "started_at": "2026-12-24T11:00:00Z"}]}
        """)
        let got = blocks(summary("p", pass: true), detail: detail, phone: phone,
                         size: SizeState(state: "relative", checked: false))
        XCTAssertEqual(got.header, "155 photographs · 2 runs · last capture 24 Dec")
        XCTAssertEqual(got.results, .view(line: "139 of 155 photographs placed · size unknown",
                                          made: "24 Dec 14:03", outOfDate: nil))
        XCTAssertEqual(got.onThisPhone, [])
        XCTAssertTrue(got.canStart)
    }

    func testAPassThatIsOutOfDateSaysSo() {
        let phone = PhoneSummary(pass: .init(madeAt: nil),
                                 photographs: .init(sent: 10, placed: 10, added: 1, removed: 2))
        XCTAssertEqual(blocks(summary("p", pass: true), phone: phone).results,
                       .view(line: "10 of 10 photographs placed", made: nil,
                             outOfDate: "Out of date: 1 photograph added, 2 deleted or rejected since"))
    }

    func testWithoutAPassThereIsOneLine() {
        XCTAssertEqual(blocks(summary("p", pass: false)).results, .noFullPass)
        XCTAssertEqual(blocks(summary("p", pass: true), phone: PhoneSummary(pass: nil)).results, .noFullPass)
        XCTAssertEqual(blocks(summary("p", pass: true)).results, .view(line: nil, made: nil, outOfDate: nil))
    }

    func testTheSizeWordsAreTheResultsPages() {
        XCTAssertEqual(SizeState(state: "scaled-by-markers").words, "sized from markers")
        XCTAssertEqual(SizeState(state: "scaled-by-markers", checked: true).words, "sized from markers")
        XCTAssertEqual(SizeState(state: "from-reference").words, "size from a given distance")
        XCTAssertEqual(SizeState(state: "from-bars").words, "size from scale bars")
        XCTAssertEqual(SizeState(state: "from-bars", checked: true).words, "size checked")
        XCTAssertEqual(SizeState(state: "metric-from-priors").words, "size from the phone's positions")
        XCTAssertEqual(SizeState(state: "relative", checked: true).words, "size checked")
        XCTAssertEqual(SizeState().words, "size unknown")
    }

    func testASizeFromGPSSaysSo() throws {
        let sized = try decoded(SizeState.self, #"{"state": "metric-from-priors", "checked": false, "gps": true}"#)
        XCTAssertEqual(sized.words, "size from the photographs' GPS")
        XCTAssertEqual(SizeState(state: "metric-from-priors", gps: false).words, "size from the phone's positions")
        XCTAssertEqual(SizeState(state: "scaled-by-markers", gps: true).words, "sized from markers")
        XCTAssertEqual(SizeState(state: "from-reference", gps: true).words, "size from a given distance")
        XCTAssertEqual(SizeState(state: "metric-checked", gps: true).words, "size checked")
        XCTAssertEqual(SizeState(state: "arbitrary", gps: true).words, "size unknown")
    }

    private func answer(_ more: String, pass: String = "null") throws -> PhoneSummary {
        try decoded(PhoneSummary.self, """
        {"name": "Boat", "products": [], "warnings": [], "pass": \(pass)\(more)}
        """)
    }

    func testARunningPassIsSaidWithItsProgress() throws {
        let running = try answer(#", "running": true, "latest_job": {"state": "running", "progress": 0.404}"#)
        XCTAssertEqual(blocks(summary("p"), phone: running).job, .init(text: "A full pass is running · 40%", failed: false))
        let queued = try answer(#", "running": true, "latest_job": {"state": "queued", "progress": 0}"#)
        XCTAssertEqual(blocks(summary("p"), phone: queued).job?.text, "A full pass is waiting to start.")
        // A Studio that sends `running` alone.
        XCTAssertEqual(blocks(summary("p"), phone: try answer(#", "running": true"#)).job?.text, "A full pass is running.")
        XCTAssertNil(blocks(summary("p"), phone: try answer(#", "running": false"#)).job)
        XCTAssertNil(blocks(summary("p"), phone: try answer("")).job)
        XCTAssertNil(blocks(summary("p")).job)
    }

    func testAFailedPassIsSaidInTheStudiosWords() throws {
        let failed = try answer(#", "running": false, "latest_job": {"state": "failed", "error": "No node can run it"}"#)
        let got = blocks(summary("p"), phone: failed)
        XCTAssertEqual(got.results, .noFullPass)
        XCTAssertEqual(got.job, .init(text: "The last full pass failed: No node can run it", failed: true))
        let silent = try answer(#", "latest_job": {"state": "failed", "error": ""}"#,
                                pass: #"{"reconstruction": "rec-1", "made_at": null}"#)
        XCTAssertEqual(blocks(summary("p", pass: true), phone: silent).job?.text,
                       "The last full pass failed: no reason given")
    }

    func testTheProjectScreensMarkIsTheCards() throws {
        let pass = #"{"reconstruction": "rec-1", "made_at": null}"#
        let poor = try answer(#", "outcome": {"state": "partial", "poor": true, "reasons": []}"#, pass: pass)
        XCTAssertEqual(blocks(summary("p", pass: true), phone: poor).mark, .poor)
        var listed = summary("p", pass: true, share: 0.5)
        listed.outcome = Outcome(state: "partial")
        XCTAssertEqual(blocks(listed).mark, .partial)
        XCTAssertEqual(blocks(listed, phone: try answer(#", "outcome": {"state": "complete"}"#, pass: pass)).mark, .complete)
        XCTAssertNil(blocks(summary("p", pass: true, share: 0.5), phone: try answer("", pass: pass)).mark)
        XCTAssertNil(blocks(listed, phone: try answer("")).mark)
    }

    func testASendAndWaitingPhotographsOfThisProject() {
        let send = SendState(projectID: "p", projectName: "Kitchen2", line: "Sending 31 of 155 to Kitchen2")
        let waiting = [PhoneWaiting(projectID: "p", projectName: "Kitchen2", waiting: 12, rejected: 1),
                       PhoneWaiting(projectID: "q", projectName: "Desk", waiting: 3)]
        let got = blocks(summary("p"), send: send, waiting: waiting, videos: (1, 1_000_000))
        XCTAssertEqual(got.onThisPhone.map(\.id), ["send", "captures", "videos"])
        XCTAssertEqual(got.onThisPhone[0].opens, .send)
        XCTAssertEqual(got.onThisPhone[1].text, "12 photographs to send · 1 rejected")
        XCTAssertEqual(got.onThisPhone[1].opens, .settings)
        XCTAssertEqual(blocks(summary("z"), send: send, waiting: waiting).onThisPhone, [])
    }

    func testNothingStartsWhileTheStudioIsAway() {
        XCTAssertFalse(blocks(summary("p"), reachable: false).canStart)
    }
}

final class WorkBannerTests: XCTestCase {
    func testWorkOfOtherProjectsIsReachableFromTheList() {
        let send = SendState(projectID: "p", projectName: "Kitchen2", line: "Sending 31 of 155 to Kitchen2")
        let waiting = [PhoneWaiting(projectID: "q", projectName: "Desk", waiting: 1, held: "waits: the Studio does not find it"),
                       PhoneWaiting(projectID: "gone", projectName: "Old", rejected: 2)]
        let got = WorkBanner.all(send: send, waiting: waiting, listed: ["p", "q"])
        XCTAssertEqual(got.map(\.line), ["Sending 31 of 155 to Kitchen2",
                                         "Desk: 1 photograph to send · waits: the Studio does not find it",
                                         "Old: 2 rejected"])
        XCTAssertEqual(got.map(\.opens), [.send, .project("q"), .settings])
        XCTAssertEqual(WorkBanner.all(send: nil, waiting: [], listed: []), [])
        let ended = SendState(projectID: "p", projectName: "Kitchen2", line: "No photographs were sent")
        XCTAssertEqual(WorkBanner.all(send: ended, waiting: [], listed: []).map(\.line),
                       ["Kitchen2: No photographs were sent"])
    }
}

final class NextCaptureTests: XCTestCase {
    private let utc = TimeZone(identifier: "UTC")!

    private func advice(_ count: Int, photos: Int = 12) -> Advice {
        let items = (0..<count).map {
            Advice.Item(id: "a\($0)", priority: $0 + 1, short: nil, title: "Title \($0)", do: "Do", why: "Why")
        }
        return Advice(kind: "camera", summary: "", items: items, photos: photos)
    }

    private func gaps(_ count: Int) -> [GapItem] {
        (0..<count).compactMap {
            GapItem(json: ["id": "g\($0)", "status": ["state": "open"], "text": ["title": "Gap \($0)"]])
        }
    }

    func testNothingToSayIsNoBlock() {
        XCTAssertNil(NextCapture(advice: nil, gaps: [], hasPass: true, lastAdded: nil, all: false))
        XCTAssertNil(NextCapture(advice: advice(0), gaps: [], hasPass: false, lastAdded: nil, all: false))
    }

    func testTheFirstFewAndThenAll() throws {
        let few = try XCTUnwrap(NextCapture(advice: advice(3), gaps: gaps(5), hasPass: false, lastAdded: nil, all: false))
        XCTAssertEqual(few.advice.map(\.id), ["a0", "a1"])
        XCTAssertEqual(few.gaps.map(\.id), ["g0", "g1"])
        XCTAssertEqual(few.total, 8)
        XCTAssertTrue(few.cut)
        let all = try XCTUnwrap(NextCapture(advice: advice(3), gaps: gaps(5), hasPass: false, lastAdded: nil, all: true))
        XCTAssertEqual(all.advice.count, 3)
        XCTAssertEqual(all.gaps.count, 5)
        XCTAssertFalse(try XCTUnwrap(NextCapture(advice: advice(2), gaps: gaps(1), hasPass: false,
                                                 lastAdded: nil, all: false)).cut)
    }

    func testItSaysWhereItComesFromAndHowOldItIs() throws {
        let added = try XCTUnwrap(ProjectBlocks.date("2026-12-29T14:05:00Z"))
        func source(_ a: Advice?, gaps count: Int = 0, pass: Bool, _ when: Date?) -> String? {
            NextCapture(advice: a, gaps: gaps(count), hasPass: pass, lastAdded: when, all: false, timeZone: utc)?.source
        }
        XCTAssertEqual(source(advice(1), pass: false, added), "From the preview · photographs last added 29 Dec 14:05")
        XCTAssertEqual(source(advice(1), pass: true, added),
                       "From the preview, not the full pass · photographs last added 29 Dec 14:05")
        XCTAssertEqual(source(nil, gaps: 1, pass: false, nil), "From the preview")
        // No preview placed a photograph: what is left to say comes from the full pass.
        XCTAssertEqual(source(advice(1, photos: 0), pass: true, nil), "From the full pass")
    }
}
