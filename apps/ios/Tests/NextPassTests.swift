import SwiftUI
import XCTest
@testable import Recce

final class NextPassTests: XCTestCase {
    private func decoded(_ json: String) throws -> NextPass {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(NextPass.self, from: Data(json.utf8))
    }

    private func ready(_ count: Int) throws -> NextPass {
        let things = (1...count).map {
            #"{"id": "t\#($0)", "number": \#($0), "state": "new", "do": "Do.", "why": "Why.", "where": "", "picture": null, "gap_id": null}"#
        }.joined(separator: ",")
        return try decoded(#"{"state": "ready", "top": 3, "things": [\#(things)], "cannot_tell": ["A pass cannot tell what you never photographed."]}"#)
    }

    func testTheStudiosAnswerIsReadWithThePictureAndItsMark() throws {
        let block = try decoded(#"""
        {"state": "ready", "change": "Since the pass before: +14 placed.", "top": 3, "fixed": [{"id": "a", "number": 1, "do": "Did.", "why": "w", "state": "fixed"}],
         "things": [{"id": "thin:r/1", "number": 2, "state": "open", "do": "Take 6.", "why": "Few.", "where": "Circle.", "gap_id": null,
                     "picture": {"run_id": "r", "photo_id": "1.jpg", "turn": 90, "mark": {"x": 0.25, "y": 0.5}},
                     "place": {"centre": [1, 2, 3], "radius": 0.5}, "seen_by": [], "stand": [], "source": "pass"}]}
        """#)
        let thing = try XCTUnwrap(block.all.first)
        XCTAssertEqual(thing.picture?.mark, .init(x: 0.25, y: 0.5))
        XCTAssertEqual(thing.picture?.turn, 90)
        XCTAssertEqual(block.fixed?.first?.number, 1)
    }

    func testThreeThingsAreShownAndAllOnAsking() throws {
        let block = try ready(5)
        XCTAssertEqual(block.shown(all: false).map(\.id), ["t1", "t2", "t3"])
        XCTAssertEqual(block.shown(all: true).count, 5)
        XCTAssertTrue(block.cut)
        XCTAssertFalse(try ready(3).cut)
    }

    func testTheBlockReplacesNextCaptureOnlyWhenAPassStandsAndTheStudioSaysIt() throws {
        let block = try ready(1)
        XCTAssertEqual(NextBlock(block, hasPass: true), .beforeNextPass(block))
        XCTAssertEqual(NextBlock(block, hasPass: false), .capture)
        XCTAssertEqual(NextBlock(nil, hasPass: true), .capture, "an older Studio")
        XCTAssertEqual(NextBlock(try decoded(#"{"state": "none"}"#), hasPass: true), .capture)
        XCTAssertEqual(NextBlock(try decoded(#"{"state": "computing", "retry_after_s": 10}"#), hasPass: true), .reading)
    }

    func testTheBlockEndsWithAFullPassOnlyWhereOneIsOffered() {
        let full = PhoneOffers.Offer(id: "full-pass", label: "Full pass", confirm: "c")
        XCTAssertEqual(NextBlock.fullPass([.init(id: "first-look", label: "l", confirm: "c"), full]), full)
        XCTAssertNil(NextBlock.fullPass([]))
    }

    func testAPictureIsStoodUpright() {
        let wide = UIGraphicsImageRenderer(size: CGSize(width: 40, height: 30)).image { _ in }
        let stood = MarkedPhotograph.stood(wide, turn: 90)
        XCTAssertGreaterThan(stood.size.height, stood.size.width)
        XCTAssertEqual(MarkedPhotograph.stood(wide, turn: 0).size, wide.size)
    }

    private let planned = #"""
    {"state": "ready", "top": 3, "plan_page": true, "map": {"cameras": [[0, -4], [1, -4]], "points": [[-2, 0, 90, 90, 90], [2, 1, 90, 90, 90]]},
     "things": [{"id": "t1", "number": 1, "do": "Do.", "why": "Why.", "places": [
                   {"place": {"centre": [1, 0, 0], "radius": 0.5}, "stand": [{"position": [1, -3, 0], "toward": [1, 0, 0], "suggested": true}]}, {"place": null}]},
                {"id": "side", "kind": "side", "number": 2, "do": "Go round.", "why": "Why.", "places": [],
                 "arc": {"centre": [0, 0, 0], "radius": 3, "from_deg": 0, "to_deg": 180, "mid": 90},
                 "stand": [{"position": [0, 3, 0], "toward": [0, 0, 0], "suggested": true}]}],
     "fixed": [{"id": "a", "number": 3, "do": "Did.", "places": [{"place": {"centre": [-1, 0, 0], "radius": 0.5}}]}]}
    """#

    func testThePlanFromAboveMarksThePlacesTheSideAndWhatWasFixed() throws {
        let plan = try XCTUnwrap(PlanFromAbove(try decoded(planned)))
        XCTAssertEqual(plan.marks.map(\.number), [1, 2, 3])
        XCTAssertEqual(plan.marks.map(\.fixed), [false, false, true])
        XCTAssertNil(plan.marks[1].radius, "a side is an arc, not a region")
        XCTAssertEqual(plan.marks[1].at[1], 3, accuracy: 1e-9)
        XCTAssertEqual(plan.focus, 1)
        XCTAssertEqual(plan.stands.map(\.position), [[1, -3, 0]], "where to stand is drawn for the first task alone")
        XCTAssertEqual(plan.arcs.first?.last?[0] ?? 0, -3, accuracy: 1e-9)
        let size = CGSize(width: 400, height: 300)
        for at in plan.photographs + plan.marks.map(\.at) + plan.arcs.flatMap({ $0 }) {
            let spot = plan.spot(at, in: size)
            XCTAssertTrue(CGRect(origin: .zero, size: size).contains(spot), "\(at)")
        }
        for mark in plan.marks {
            let spot = plan.spot(mark.at, in: size), r = CGFloat(mark.radius ?? 0) * plan.scale(in: size)
            XCTAssertTrue(CGRect(origin: .zero, size: size).contains(CGRect(x: spot.x - r, y: spot.y - r, width: 2 * r, height: 2 * r)), "a region is whole")
        }
        let placed = PlanFromAbove.apart([CGPoint(x: 10, y: 100), CGPoint(x: 10, y: 100), CGPoint(x: 12, y: 101), CGPoint(x: 200, y: 100)])
        XCTAssertEqual(placed[0], CGPoint(x: 10, y: 100))
        XCTAssertEqual(placed[3], CGPoint(x: 200, y: 100))
        XCTAssertGreaterThanOrEqual(abs(placed[1].y - placed[2].y), 31.9)
        XCTAssertLessThan(plan.spot([0, 1], in: size).y, plan.spot([0, 0], in: size).y, "north is up")
    }

    func testOnlyAStudioThatServesThePlanOffersIt() throws {
        XCTAssertEqual(PlanEntry(try ready(2)), .none, "an older Studio")
        XCTAssertEqual(PlanEntry(try decoded(#"{"state": "ready", "plan_page": true, "map": null, "things": []}"#)), .button, "up is unknown")
        guard case .picture = PlanEntry(try decoded(planned)) else { return XCTFail("no picture") }
    }

    /// Draws the block with made-up data into `NEXT_RENDER_DIR`, to look at.
    @MainActor func testDrawsTheBlock() throws {
        guard let folder = ProcessInfo.processInfo.environment["NEXT_RENDER_DIR"],
              let data = FileManager.default.contents(atPath: folder + "/blocks.json") else { return }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        for (name, block) in try decoder.decode([String: NextPass].self, from: data) {
            let view = BeforeNextPass(
                block: block, canStart: true,
                fullPass: block.added == nil ? nil : .init(id: "full-pass", label: "Full pass", confirm: ""),
                capture: {}, photographs: {}, start: {}, show: { _ in }
            ) { MarkedPhotograph(image: Self.scene(), mark: $0.mark).frame(maxHeight: 240) }
            .padding(16).frame(width: 393).background(Ink.bg).foregroundStyle(.white).environment(\.colorScheme, .dark)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 2
            try XCTUnwrap(renderer.uiImage?.pngData()).write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
        }
    }

    /// A drawn stand-in for a photograph.
    private static func scene() -> UIImage {
        UIGraphicsImageRenderer(size: CGSize(width: 400, height: 300)).image { gc in
            UIColor(red: 0.55, green: 0.68, blue: 0.80, alpha: 1).setFill()
            gc.fill(CGRect(x: 0, y: 0, width: 400, height: 300))
            UIColor(red: 0.42, green: 0.36, blue: 0.29, alpha: 1).setFill()
            gc.fill(CGRect(x: 0, y: 190, width: 400, height: 110))
            UIColor(red: 0.63, green: 0.60, blue: 0.55, alpha: 1).setFill()
            for (x, w, h) in [(30.0, 90.0, 80.0), (150.0, 110.0, 120.0), (290.0, 70.0, 60.0)] {
                gc.cgContext.fillEllipse(in: CGRect(x: x, y: 210 - h, width: w, height: h))
            }
        }
    }
}
