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
