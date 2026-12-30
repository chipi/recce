import CoreVideo
import simd
import XCTest
@testable import Recce

final class GapTests: XCTestCase {
    /// The Studio's world is ARKit's turned z up: (x, -z, y). Its gap centres come back as (x, z, -y).
    func testGapCentreReturnsToArkitsWorld() {
        XCTAssertEqual(GapItem.arkit(fromStudio: [1, 2, 3]), SIMD3<Float>(1, 3, -2))
        XCTAssertNil(GapItem.arkit(fromStudio: [1, 2]))
    }

    func testOnlyOpenGapsWithTextAreKept() {
        let open: [String: Any] = ["id": "gap-1", "kind": "not_seen", "status": ["state": "open"],
                                   "severity": ["score": 0.4], "region": ["centre": [0.5, -2.4, -1.1], "radius": 0.3],
                                   "text": ["title": "The surface stops here", "instruction": "Point past this edge."]]
        let g = GapItem(json: open)
        XCTAssertEqual(g?.title, "The surface stops here")
        XCTAssertEqual(g?.radius, 0.3)
        XCTAssertEqual(g?.centre, SIMD3<Float>(0.5, -1.1, 2.4))
        var closed = open; closed["status"] = ["state": "closed"]
        XCTAssertNil(GapItem(json: closed))
        var untitled = open; untitled["text"] = [:]
        XCTAssertNil(GapItem(json: untitled))
    }

    func testHeldLabelsAreShort() {
        XCTAssertEqual(PhotoStatus.held("no_pairs_matched").label, "held · no match")
        XCTAssertEqual(PhotoStatus.held("component_not_aligned").label, "held · separate piece")
        // A code with no words is never shown.
        XCTAssertEqual(PhotoStatus.held("some_new_reason").label, "held")
        XCTAssertEqual(PhotoStatus.confirmed.label, "confirmed")
    }

    func testTheEndOfARunSaysEveryReasonInWords() {
        let held = ["component_not_aligned": 3, "too_few_tracks": 2, "disagrees_with_device": 1,
                    "a_new_one": 1, "another_new_one": 1]
        XCTAssertEqual(HeldWords.sentence(held),
                       "Held because it is in a separate piece that did not join (3), "
                       + "another reason (2), too few points are shared with the others (2), "
                       + "it disagrees with the phone's pose (1).")
    }
}

@MainActor
final class LiveRunTests: XCTestCase {
    private func placed(_ id: String, run: String = "run-1", confirmed: Bool = false) -> String {
        #"{"camera": {"photo_id": "\#(id)", "run_id": "\#(run)", "confirmed": \#(confirmed)}}"#
    }

    /// The app's uploads are named by index, so their events map at once.
    func testAnIndexNamedPhotographMapsBeforeItsAcknowledgement() {
        let live = LiveRun()
        live.handle("photo_confirmed", placed("000007.heic", confirmed: true), runID: "run-1")
        XCTAssertEqual(live.status[7], .confirmed)
        XCTAssertEqual(LiveRun.index(of: "000042.jpg"), 42)
        XCTAssertNil(LiveRun.index(of: "IMG_1.jpg"))
    }

    /// A photograph named otherwise waits for the acknowledgement to name its index.
    func testEventsBeforeTheAcknowledgementAreKept() {
        let live = LiveRun()
        live.handle("photo_placed", placed("a.jpg"), runID: "run-1")
        live.handle("photo_confirmed", placed("b.jpg", confirmed: true), runID: "run-1")
        live.handle("photo_held", #"{"photo_id": "c.jpg", "run_id": "run-1", "reason": "too_few_matches"}"#, runID: "run-1")
        XCTAssertTrue(live.status.isEmpty)
        live.acknowledged(index: 1, photoID: "a.jpg")
        live.acknowledged(index: 2, photoID: "b.jpg")
        live.acknowledged(index: 3, photoID: "c.jpg")
        XCTAssertEqual(live.status[1], .placed)
        XCTAssertEqual(live.status[2], .confirmed)
        XCTAssertEqual(live.status[3], .held("too_few_matches"))
        XCTAssertEqual(live.takeHeld(), [3])
        XCTAssertEqual(live.takeHeld(), [])
    }

    func testAHeldPhotographStaysHeldAndOtherRunsAreIgnored() {
        let live = LiveRun()
        live.acknowledged(index: 1, photoID: "000001.jpg")
        XCTAssertEqual(live.status[1], .sent)
        live.handle("photo_held", #"{"photo_id": "000001.jpg", "run_id": "run-1", "reason": "pose_not_solved"}"#, runID: "run-1")
        live.handle("photo_placed", placed("000001.jpg"), runID: "run-1")
        XCTAssertEqual(live.status[1], .held("pose_not_solved"))
        live.acknowledged(index: 2, photoID: "000002.jpg")
        live.handle("photo_placed", placed("000002.jpg", run: "run-other"), runID: "run-1")
        XCTAssertEqual(live.status[2], .sent)
    }

    func testGapsAreSortedWorstFirst() {
        let live = LiveRun()
        let gap = { (id: String, score: Double) -> String in
            #"{"id": "\#(id)", "status": {"state": "open"}, "severity": {"score": \#(score)}, "text": {"title": "\#(id)"}}"#
        }
        live.handle("gaps_updated", #"{"gaps": [\#(gap("a", 0.2)), \#(gap("b", 0.9)), \#(gap("c", 0.5))]}"#, runID: "run-1")
        XCTAssertEqual(live.gaps.map(\.id), ["b", "c", "a"])
    }
}

@MainActor
final class GuideTests: XCTestCase {
    private func gap(_ id: String, placed: Bool = true) -> GapItem {
        GapItem(json: ["id": id, "status": ["state": "open"], "text": ["title": id],
                       "region": placed ? ["centre": [0.0, 0.0, 0.0], "radius": 0.2] : [:]])!
    }

    func testTheGuideSkipsGapsWithoutAPlaceAndSkippedOnes() {
        let guide = GapGuide()
        guide.begin(with: [gap("a", placed: false), gap("b"), gap("c")])
        XCTAssertEqual(guide.target?.id, "b")
        guide.skip([gap("b"), gap("c")])
        XCTAssertEqual(guide.target?.id, "c")
    }

    func testAGapLeavingTheListIsClosed() {
        let guide = GapGuide()
        guide.begin(with: [gap("b"), gap("c")])
        guide.update([gap("c")])
        XCTAssertTrue(guide.closed)
        XCTAssertEqual(guide.done, 1)
    }
}

final class CaptureMathTests: XCTestCase {
    /// An ARKit camera at the origin looking down -z, y up, is the Studio's camera_to_world
    /// Y2Z · I · G = rows (1,0,0), (0,0,1), (0,-1,0); the replay turns it back into the identity.
    func testReplayPoseReturnsToArkitsConvention() {
        let rs = simd_double3x3(rows: [SIMD3(1, 0, 0), SIMD3(0, 0, 1), SIMD3(0, -1, 0)])
        let t = ReplayFeeder.arkitTransform(position: SIMD3(1, 2, 3), orientation: simd_quatd(rs))
        for c in 0..<3 { for r in 0..<3 { XCTAssertEqual(t[c][r], c == r ? 1 : 0, accuracy: 1e-6) } }
        XCTAssertEqual(t.columns.3, SIMD4<Float>(1, 3, -2, 1))
    }

    func testCentreDepthIsTheMedianOfTheCentreAndSkipsHoles() throws {
        var pb: CVPixelBuffer?
        CVPixelBufferCreate(nil, 16, 12, kCVPixelFormatType_DepthFloat32, nil, &pb)
        let map = try XCTUnwrap(pb)
        CVPixelBufferLockBaseAddress(map, [])
        let base = CVPixelBufferGetBaseAddress(map)!, row = CVPixelBufferGetBytesPerRow(map)
        for y in 0..<12 {
            let line = base.advanced(by: y * row).assumingMemoryBound(to: Float32.self)
            for x in 0..<16 { line[x] = (x + y) % 3 == 0 ? 0 : 1.5 }
        }
        CVPixelBufferUnlockBaseAddress(map, [])
        XCTAssertEqual(CaptureController.centre(of: map), 1.5)
    }

    func testVeilCellsAreTwelveCentimetres() {
        XCTAssertEqual(CoverageVeil.key(SIMD3(0.01, 0.01, 0.01)), CoverageVeil.key(SIMD3(0.11, 0.11, 0.11)))
        XCTAssertNotEqual(CoverageVeil.key(SIMD3(0.01, 0, 0)), CoverageVeil.key(SIMD3(0.13, 0, 0)))
        XCTAssertNotEqual(CoverageVeil.key(SIMD3(-0.01, 0, 0)), CoverageVeil.key(SIMD3(0.01, 0, 0)))
    }
}

final class EventParserTests: XCTestCase {
    func testTheStudiosFramingAndItsVariants() {
        var p = EventParser()
        XCTAssertNil(p.feed(": connected"))
        XCTAssertNil(p.feed("id: 7"))
        XCTAssertNil(p.feed("event: photo_held"))
        XCTAssertEqual(p.feed("data: {\"a\": 1}").map { [$0.0, $0.1] }, ["photo_held", "{\"a\": 1}"])
        XCTAssertNil(p.feed(": keepalive"))
        XCTAssertEqual(p.feed("data:{}").map { [$0.0, $0.1] }, ["message", "{}"])
        XCTAssertNil(p.feed("event: gaps_updated"))
        XCTAssertEqual(p.feed("data: {}").map { $0.0 }, "gaps_updated")
    }
}

@MainActor
final class LiveRunResetTests: XCTestCase {
    func testANewRunStartsEmpty() {
        let live = LiveRun()
        live.acknowledged(index: 1, photoID: "000001.jpg")
        live.handle("photo_placed", #"{"camera": {"photo_id": "000001.jpg", "run_id": "run-1"}}"#, runID: "run-1")
        XCTAssertEqual(live.status[1], .placed)
        live.start(client: StudioClient(base: URL(string: "https://127.0.0.1:9/api/v1")!), projectID: "p", runID: "run-2")
        live.stop()
        XCTAssertTrue(live.status.isEmpty)
        live.acknowledged(index: 1, photoID: "000001.jpg")
        XCTAssertEqual(live.status[1], .sent)
    }
}

@MainActor
final class GuideLatestTests: XCTestCase {
    func testTheNextGapComesFromTheLatestList() async throws {
        let g = { (id: String) in GapItem(json: ["id": id, "status": ["state": "open"], "text": ["title": id],
                                                 "region": ["centre": [0.0, 0.0, 0.0], "radius": 0.2]])! }
        let guide = GapGuide()
        guide.begin(with: [g("a"), g("b")])
        guide.update([g("b")])
        guide.update([g("c")])
        try await Task.sleep(nanoseconds: 1_800_000_000)
        XCTAssertEqual(guide.target?.id, "c")
    }
}

final class VideoPacingTests: XCTestCase {
    private func pose(x: Float = 0, yawDegrees: Float = 0) -> simd_float4x4 {
        var m = simd_float4x4(simd_quatf(angle: yawDegrees * .pi / 180, axis: SIMD3(0, 1, 0)))
        m.columns.3 = SIMD4(x, 0, 0, 1)
        return m
    }

    /// Video keeps a frame after 15 cm of movement or 10 degrees of turn, not before.
    func testAFrameIsKeptAfterMovingOrTurning() {
        XCTAssertFalse(CaptureController.moved(from: pose(), to: pose(x: 0.1, yawDegrees: 5)))
        XCTAssertTrue(CaptureController.moved(from: pose(), to: pose(x: 0.16)))
        XCTAssertTrue(CaptureController.moved(from: pose(), to: pose(yawDegrees: 11)))
    }
}

@MainActor
final class QueueStorageTests: XCTestCase {
    func testARunRecordRoundTripsAndStoredReportsIt() throws {
        let id = "run-test-\(UUID().uuidString.prefix(6))"
        defer { try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
        var r = RunRecord(projectID: "prj-t", projectName: "Test", runID: id, startedAt: Date())
        r.acknowledged = ["a", "b"]
        r.save()
        XCTAssertEqual(RunRecord.load(runID: id)?.acknowledged, ["a", "b"])
        let dir = QueuedPhoto.dir(runID: id, index: 1)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try Data(repeating: 1, count: 1000).write(to: dir.appendingPathComponent("image.jpg"))
        let q = UploadQueue()
        q.load(client: nil)
        let mine = try XCTUnwrap(q.stored().first { $0.id == id })
        XCTAssertEqual(mine.waiting, 1)
        XCTAssertGreaterThanOrEqual(mine.bytes, 1000)
        q.dropWaiting(runID: id)
        XCTAssertEqual(q.stored().first { $0.id == id }?.waiting, 0)
        XCTAssertFalse(FileManager.default.fileExists(atPath: dir.path))
    }
}

final class AdviceTests: XCTestCase {
    /// The Studio's GET /projects/{id}/advice, as recon.advice writes it.
    func testAdviceDecodesAndKeepsTheStudiosOrder() throws {
        let json = """
        {"kind": "phone", "summary": "2 things to change in the next phone capture; the first matters most.",
         "photos": 529,
         "items": [
          {"id": "unmatched", "priority": 1, "title": "Photographs 45 to 49 matched nothing",
           "do": "Walk that stretch again slowly.", "why": "Blank surfaces give nothing to hold.",
           "evidence": {"runs": [[45, 49]], "photos": 5}},
          {"id": "height", "priority": 2, "title": "The capture stayed at about one height",
           "do": "Walk it again at a second height.", "why": "Tops are missing.",
           "evidence": {"middle_half_m": 0.2}}
         ]}
        """
        let advice = try JSONDecoder().decode(Advice.self, from: Data(json.utf8))
        XCTAssertEqual(advice.kind, "phone")
        XCTAssertEqual(advice.items.map(\.id), ["unmatched", "height"])
        XCTAssertEqual(advice.items.first?.do, "Walk that stretch again slowly.")
    }
}

final class ProjectListTests: XCTestCase {
    /// The picker offers the few projects changed last; archived ones only under Other projects.
    func testRecentAreTheLastChangedAndNotArchived() throws {
        let json = """
        [{"id": "a", "name": "Desk", "photo_count": 89, "updated_at": "2026-12-23T10:00:00Z"},
         {"id": "b", "name": "Living room", "photo_count": 529, "updated_at": "2026-12-24T09:00:00Z"},
         {"id": "c", "name": "Old test", "photo_count": 3, "updated_at": "2026-12-24T11:00:00Z", "archived": true},
         {"id": "d", "name": "Bedroom", "photo_count": 0}]
        """
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let all = try decoder.decode([ProjectSummary].self, from: Data(json.utf8))
        XCTAssertEqual(ProjectSummary.recent(all, count: 2).map(\.id), ["b", "a"])
        XCTAssertFalse(ProjectSummary.recent(all).contains { $0.id == "c" })
    }
}
