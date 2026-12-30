import SwiftUI
import XCTest
@testable import Recce

/// A gap as recon.gaps and recon.gaps.words write it now.
private let newShape = """
{"id": "g1", "kind": "not_seen", "status": {"state": "open"}, "severity": {"score": 0.5},
 "region": {"centre": [0.0, 2.0, 0.0], "radius": 0.4},
 "evidence": {"runs": ["run-a"], "photos": ["000003.heic"]},
 "place": {"length_m": 1.6, "height_m": 1.0, "from": {"photo_id": "000019.heic", "run_id": "run-a", "distance_m": 0.4}},
 "text": {"label": "Hidden side", "short": "Shoot it again from two sides", "title": "Shoot behind this from two sides",
          "instruction": "2 more photos, one from a step to the left and one from a step to the right of where photo 19 was taken.",
          "why": "Only one photo shows what is behind this, so it will be a hole.",
          "where": "1.6 m long, 1.0 m above the floor, 0.4 m from where photo 19 was taken"}}
"""

/// The same gap from a Studio before the new words.
private let oldShape = """
{"id": "g1", "kind": "not_seen", "status": {"state": "open"}, "severity": {"score": 0.5},
 "region": {"centre": [0.0, 2.0, 0.0], "radius": 0.4},
 "evidence": {"runs": ["run-a"], "photos": ["000003.heic"]},
 "text": {"title": "Only one photograph saw past this edge: 1.6 m of edge",
          "instruction": "Take 2 more photographs of it, from a step to either side.",
          "why": "The surface keeps a part only once two depth maps agree on it.",
          "where": "1.0 m above the floor, 0.4 m from where 000019.heic was taken"}}
"""

private func item(_ json: String) throws -> GapItem {
    let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any])
    return try XCTUnwrap(GapItem(json: object))
}

private func camera(_ photo: String, at y: Double) -> PreviewData.Camera {
    let h = 0.5.squareRoot()
    return PreviewData.Camera(photoId: photo, runId: "run-a", position: .init(x: 0, y: y, z: 0),
                              orientation: .init(x: -h, y: 0, z: 0, w: h),
                              intrinsics: .init(fx: 100, fy: 100, cx: 160, cy: 120, width: 320, height: 240))
}

final class GapWordingTests: XCTestCase {
    func testTheNewShapeIsReadWhole() throws {
        let gap = try item(newShape)
        XCTAssertEqual(gap.tag, "Hidden side")
        XCTAssertEqual(gap.short, "Shoot it again from two sides")
        XCTAssertEqual(gap.lines.title, "Shoot behind this from two sides")
        XCTAssertEqual(gap.lines.instruction?.hasPrefix("2 more photos, one from a step"), true)
        XCTAssertEqual(gap.lines.place, "1.6 m long, 1.0 m above the floor, 0.4 m from where photo 19 was taken")
        XCTAssertEqual(gap.lines.why, "Only one photo shows what is behind this, so it will be a hole.")
        XCTAssertEqual(gap.from, .init(photoID: "000019.heic", runID: "run-a"))
    }

    func testTheOldShapeIsReadWholeAndItsTitleIsTheShortLine() throws {
        let gap = try item(oldShape)
        XCTAssertEqual(gap.tag, "Hidden side")
        XCTAssertEqual(gap.short, "Only one photograph saw past this edge: 1.6 m of edge")
        XCTAssertEqual(gap.lines.instruction, "Take 2 more photographs of it, from a step to either side.")
        XCTAssertNotNil(gap.lines.place)
        XCTAssertNotNil(gap.lines.why)
        XCTAssertNil(gap.from)
    }

    func testNoSentenceIsSaidTwice() throws {
        let gap = try item("""
        {"id": "g", "kind": "few_photos", "status": {"state": "open"},
         "text": {"title": "Keep shooting", "instruction": "Keep shooting", "why": "Keep shooting"}}
        """)
        XCTAssertNil(gap.lines.instruction)
        XCTAssertNil(gap.lines.why)
    }

    func testAPhotographIsNamedByItsNumberAndOnlyOnce() throws {
        XCTAssertEqual(GapItem.photoName("000019.heic"), "photo 19")
        XCTAssertEqual(GapItem.photoName("DSC_0042.NEF"), "DSC_0042.NEF")
        let gap = try item(newShape)
        XCTAssertNil(gap.caption(for: "000019.heic"), "the place line has said it")
        XCTAssertEqual(gap.caption(for: "000001.heic"), "photo 1", "photo 19 does not say photo 1")
        XCTAssertEqual(try item(oldShape).caption(for: "000019.heic"), "photo 19")
    }

    func testThePictureIsFromTheNamedPhotographWhenItHoldsTheGap() throws {
        let gap = try item(newShape)
        let cameras = [camera("000003.heic", at: 1), camera("000019.heic", at: 0)]
        XCTAssertEqual(GapGeometry.camera(for: gap, among: cameras)?.photoId, "000019.heic")
        // Past the gap and facing on, it does not show it.
        let behind = [camera("000003.heic", at: 1), camera("000019.heic", at: 3)]
        XCTAssertEqual(GapGeometry.camera(for: gap, among: behind)?.photoId, "000003.heic")
        XCTAssertEqual(GapGeometry.camera(for: try item(oldShape), among: cameras)?.photoId, "000003.heic")
    }

    func testAdviceWithAndWithoutItsShortLine() throws {
        func advice(_ extra: String) throws -> Advice {
            let json = """
            {"kind": "phone", "summary": "s", "items": [{"id": "height", "priority": 2, \(extra)
             "title": "Go round again, lower and higher", "do": "Walk it again.", "why": "Holes."}]}
            """
            return try JSONDecoder().decode(Advice.self, from: Data(json.utf8))
        }
        XCTAssertEqual(try advice(#""short": "Shoot again, lower and higher","#).items[0].short,
                       "Shoot again, lower and higher")
        XCTAssertNil(try advice("").items[0].short)
    }

    /// The cards of both shapes drawn to pictures, for a look. Written only when GAP_RENDER_DIR is set.
    @MainActor
    func testRenderTheCards() throws {
        for (name, json) in [("card-new", newShape), ("card-old", oldShape)] {
            let gap = try item(json)
            for (size, type) in [("", DynamicTypeSize.large), ("-ax", .accessibility3)] {
                let card = GapCardText(number: 1, gap: gap, away: 2.3) { EmptyView() } action: { EmptyView() }
                    .frame(width: 358)
                    .foregroundStyle(.white)
                    .background(Ink.bg)
                    .environment(\.dynamicTypeSize, type)
                let renderer = ImageRenderer(content: card)
                renderer.scale = 2
                let image = try XCTUnwrap(renderer.uiImage)
                if let dir = ProcessInfo.processInfo.environment["GAP_RENDER_DIR"] {
                    try image.pngData()?.write(to: URL(fileURLWithPath: dir).appendingPathComponent("\(name)\(size).png"))
                }
            }
        }
    }
}

final class PhoneLineTests: XCTestCase {
    /// The Studio's own summary line stands in place of the phone's.
    func testTheStudiosResultsLineIsShownAsItIs() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let phone = try decoder.decode(PhoneSummary.self, from: Data("""
        {"pass": {"made_at": null}, "photographs": {"sent": 10, "placed": 9, "added": 0, "removed": 0},
         "line": "9 of 10 photos used · size from the phone"}
        """.utf8))
        let project = ProjectSummary(id: "p", name: "n", photoCount: 10, hasFullPass: true)
        let blocks = ProjectBlocks(project: project, detail: nil, phone: phone, size: SizeState(), send: nil,
                                   waiting: [], keptVideos: (0, 0), reachable: true)
        XCTAssertEqual(blocks.results, .view(line: "9 of 10 photos used · size from the phone", made: nil, outOfDate: nil))
    }
}
