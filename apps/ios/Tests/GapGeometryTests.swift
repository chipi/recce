import simd
import XCTest
@testable import Recce

private let k = PreviewData.Camera.Intrinsics(fx: 100, fy: 100, cx: 160, cy: 120, width: 320, height: 240)

/// A camera at `at`, level, looking along the Studio's +y: its x is the world's x, its y (down) the world's -z.
private func camera(_ photo: String, at: SIMD3<Double>, run: String = "r") -> PreviewData.Camera {
    let h = 0.5.squareRoot()
    return PreviewData.Camera(photoId: photo, runId: run, position: .init(x: at.x, y: at.y, z: at.z),
                              orientation: .init(x: -h, y: 0, z: 0, w: h), intrinsics: k)
}

private func gap(runs: [String], centre: Bool = true, short: String? = nil, id: String = "g") -> GapItem {
    var text: [String: Any] = ["title": "This part is seen only from far away"]
    if let short { text["short"] = short }
    var json: [String: Any] = ["id": id, "kind": "far", "status": ["state": "open"], "text": text,
                               "evidence": ["runs": runs, "photos": ["000001.heic"]]]
    if centre { json["region"] = ["centre": [1.0, 2.0, 3.0], "radius": 0.3] }
    return GapItem(json: json)!
}

final class GapProjectionTests: XCTestCase {
    func testAGapLandsWhereTheCameraSawIt() throws {
        let c = camera("a", at: .zero)
        let straight = try XCTUnwrap(GapGeometry.project(SIMD3(0, 2, 0), radius: 0.4, into: c))
        XCTAssertEqual(straight.pixel.x, 160, accuracy: 0.001)
        XCTAssertEqual(straight.pixel.y, 120, accuracy: 0.001)
        XCTAssertEqual(straight.radius, 20, accuracy: 0.001)
        let upRight = try XCTUnwrap(GapGeometry.project(SIMD3(0.5, 2, 0.5), radius: 0, into: c))
        XCTAssertEqual(upRight.pixel.x, 185, accuracy: 0.001)
        XCTAssertEqual(upRight.pixel.y, 95, accuracy: 0.001)
        XCTAssertNil(GapGeometry.project(SIMD3(0, -2, 0), radius: 0, into: c), "behind the camera")
        XCTAssertNil(GapGeometry.project(SIMD3(0, 2, 0), radius: 0, into: .init(photoId: "a", runId: "r")))
    }

    func testThePictureIsFromTheEvidenceThenTheNearestThatHoldsTheGap() {
        let place = SIMD3<Double>(0, 3, 0)
        let cameras = [camera("near", at: SIMD3(0, 2, 0)), camera("seen", at: .zero), camera("away", at: SIMD3(0, 4, 0))]
        XCTAssertEqual(GapGeometry.bestCamera(for: place, photos: ["seen"], runs: ["r"], among: cameras)?.photoId, "seen")
        XCTAssertEqual(GapGeometry.bestCamera(for: place, photos: [], runs: [], among: cameras)?.photoId, "near")
        XCTAssertNil(GapGeometry.bestCamera(for: SIMD3(0, -3, 0), photos: [], runs: [], among: [cameras[1]]))
    }

    func testPicturesTurnAsThePhoneWasHeld() {
        let size = CGSize(width: 320, height: 240), p = CGPoint(x: 10, y: 20)
        XCTAssertEqual(GapGeometry.turned(p, in: size, by: 0).0, p)
        XCTAssertEqual(GapGeometry.turned(p, in: size, by: 90).0, CGPoint(x: 220, y: 10))
        XCTAssertEqual(GapGeometry.turned(p, in: size, by: 90).1, CGSize(width: 240, height: 320))
        XCTAssertEqual(GapGeometry.turned(p, in: size, by: 180).0, CGPoint(x: 310, y: 220))
        XCTAssertEqual(GapGeometry.turned(p, in: size, by: 270).0, CGPoint(x: 20, y: 310))
        XCTAssertEqual(GapGeometry.uprightTurn(camera("a", at: .zero)), 0)
        var other = camera("a", at: .zero)
        other.upright = true
        other.orientation = .init(x: 0, y: 0, z: 0, w: 1)
        XCTAssertEqual(GapGeometry.uprightTurn(other), 0)
    }

    func testThePreviewDecodesAsTheStudioWritesIt() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let got = try decoder.decode(PreviewData.self, from: Data("""
        {"cameras": [{"photo_id": "000001.heic", "run_id": "run-1", "position": null, "orientation": null,
          "intrinsics": {"fx": 1, "fy": 1, "cx": 1, "cy": 1, "width": 2, "height": 2}, "turn": 90, "upright": true}],
         "points": {"count": 1, "xyz": [1, 2, 3], "rgb": [0, 0, 0]}, "floor_z": -1.3, "held": [], "seq": 4}
        """.utf8))
        XCTAssertEqual(got.floorZ, -1.3)
        XCTAssertEqual(got.cameras.first?.turn, 90)
        XCTAssertNil(got.cameras.first?.centre)
    }
}

final class GapWordsAndRoomTests: XCTestCase {
    func testAPlaceFitsTheRoomOnlyWhenEveryRunThatSawItIsOfThisWorld() {
        XCTAssertTrue(GapGeometry.isInRoom(gap(runs: ["a"]), runsOfThisWorld: ["a", "b"]))
        XCTAssertFalse(GapGeometry.isInRoom(gap(runs: ["a", "old"]), runsOfThisWorld: ["a"]))
        XCTAssertFalse(GapGeometry.isInRoom(gap(runs: []), runsOfThisWorld: ["a"]))
        XCTAssertFalse(GapGeometry.isInRoom(gap(runs: ["a"], centre: false), runsOfThisWorld: ["a"]))
        XCTAssertEqual(gap(runs: ["a"]).centre, SIMD3(1, 3, -2))
        XCTAssertEqual(gap(runs: ["a"]).studioCentre, SIMD3(1, 2, 3))
    }

    func testTheStudiosShortWordsComeFirst() {
        XCTAssertEqual(gap(runs: [], short: "Move closer: 2 photographs").short, "Move closer: 2 photographs")
        XCTAssertEqual(gap(runs: [], short: "").short, "This part is seen only from far away")
        XCTAssertEqual(ArrowWords.gap(gap(runs: []), distance: 1.44), "This part is seen only from far away · 1.4 m")
        XCTAssertEqual(ArrowWords.gap(gap(runs: [], short: "Move closer"), distance: 2), "Move closer · 2.0 m")
        XCTAssertEqual(ArrowWords.unseen, "Turn here · not shot")
    }

    func testTheMapNumbersTheFirstGapsThatHaveAPlace() {
        let gaps = [gap(runs: [], id: "a"), gap(runs: [], centre: false, id: "b")]
            + (0..<8).map { gap(runs: [], id: "n\($0)") }
        let marks = GapSection.mapped(gaps)
        XCTAssertEqual(marks.map(\.gap.id), ["a", "n0", "n1", "n2", "n3", "n4"])
        XCTAssertEqual(marks.map(\.number), [1, 2, 3, 4, 5, 6])
    }
}

final class GapPlaceTests: XCTestCase {
    func testTheStandingPlaceIsTowardTheSeerAtAUsableDistanceOnTheFloor() throws {
        let place = SIMD3<Float>(0, 1, 0)
        let far = try XCTUnwrap(GapGeometry.stand(gap: place, seenFrom: SIMD3(0, 1.4, 4), floor: -0.2))
        XCTAssertEqual(far.y, -0.2)
        XCTAssertEqual(simd_length(SIMD2(far.x, far.z)), 1.8, accuracy: 0.001)
        XCTAssertGreaterThan(far.z, 1.6)
        XCTAssertNotEqual(far.x, 0, "a step to the side")
        let near = try XCTUnwrap(GapGeometry.stand(gap: place, seenFrom: SIMD3(0.3, 1.4, 0), floor: nil))
        XCTAssertEqual(simd_length(SIMD2(near.x, near.z)), 0.8, accuracy: 0.001)
        XCTAssertEqual(near.y, 0, accuracy: 0.001)
        XCTAssertNil(GapGeometry.stand(gap: place, seenFrom: SIMD3(0, 3, 0), floor: 0))
    }

    func testUsableMeansThereAndLookingAtIt() {
        let place = SIMD3<Float>(0, 1, 0), stand = SIMD3<Float>(0, 0, 1.5), phone = SIMD3<Float>(0.2, 1.4, 1.5)
        XCTAssertTrue(GapGeometry.usable(phone: phone, forward: place - phone, gap: place, stand: stand))
        XCTAssertFalse(GapGeometry.usable(phone: phone, forward: SIMD3(1, 0, 0), gap: place, stand: stand), "looking away")
        let aside = SIMD3<Float>(1.2, 1.4, 1.5)
        XCTAssertFalse(GapGeometry.usable(phone: aside, forward: place - aside, gap: place, stand: stand), "not there yet")
        XCTAssertFalse(GapGeometry.usable(phone: SIMD3(0, 1, 0.2), forward: SIMD3(0, 0, -1), gap: place,
                                          stand: SIMD3(0, 0, 0.2)), "too near for depth")
    }

    func testTheEdgeArrowPointsTheWayAndIsMirroredBehind() {
        let size = CGSize(width: 400, height: 800), inset = CGSize(width: 40, height: 200)
        let right = GapGeometry.edge(toward: CGPoint(x: 900, y: 400), behind: false, in: size, inset: inset)
        XCTAssertEqual(right.point.x, 360, accuracy: 0.001)
        XCTAssertEqual(right.angle, 0, accuracy: 0.001)
        let behind = GapGeometry.edge(toward: CGPoint(x: 900, y: 400), behind: true, in: size, inset: inset)
        XCTAssertEqual(behind.point.x, 40, accuracy: 0.001)
        let down = GapGeometry.edge(toward: CGPoint(x: 200, y: 2000), behind: false, in: size, inset: inset)
        XCTAssertEqual(down.point.y, 600, accuracy: 0.001)
    }

    func testAnArrowsLabelSitsInboardAndStaysOnTheScreen() {
        let size = CGSize(width: 390, height: 844), label = CGSize(width: 240, height: 90)
        for (arrow, angle) in [(CGPoint(x: 370, y: 400), CGFloat(0)), (CGPoint(x: 20, y: 400), .pi),
                               (CGPoint(x: 195, y: 120), -.pi / 2), (CGPoint(x: 385, y: 830), .pi / 4),
                               (CGPoint(x: 5, y: 5), -3 * .pi / 4)] {
            let c = GapGeometry.labelCentre(arrow: arrow, angle: angle, label: label, in: size)
            let box = CGRect(x: c.x - 120, y: c.y - 45, width: 240, height: 90)
            XCTAssertTrue(CGRect(origin: .zero, size: size).contains(box), "\(arrow)")
        }
        XCTAssertLessThan(GapGeometry.labelCentre(arrow: CGPoint(x: 370, y: 400), angle: 0, label: label, in: size).x, 250)
        XCTAssertGreaterThan(GapGeometry.labelCentre(arrow: CGPoint(x: 20, y: 400), angle: .pi, label: label, in: size).x, 140)
    }

    func testTheMapFitsTheRoomWithNorthUp() throws {
        let map = try XCTUnwrap(TopDownMap(points: [CGPoint(x: 0, y: 0), CGPoint(x: 4, y: 2)],
                                           size: CGSize(width: 236, height: 236)))
        XCTAssertEqual(map.scale, 50, accuracy: 0.001)
        XCTAssertEqual(map.place(CGPoint(x: 0, y: 0)), CGPoint(x: 18, y: 168))
        XCTAssertEqual(map.place(CGPoint(x: 4, y: 2)), CGPoint(x: 218, y: 68))
        XCTAssertNil(TopDownMap(points: [], size: CGSize(width: 10, height: 10)))
        var xyz: [Double] = (0..<6000).flatMap { (i: Int) -> [Double] in [Double(i % 10) * 0.1, Double(i % 7) * 0.1, 0] }
        xyz += [900, 900, 0]
        let footprint = TopDownMap.footprint(xyz)
        XCTAssertLessThanOrEqual(footprint.count, 1600)
        XCTAssertFalse(footprint.contains { $0.x > 100 })
    }

    func testWhereYouStandIsSeenFromAbove() {
        // ARKit's -z (ahead at the start) is the Studio's +y.
        let here = Standing(position: SIMD3(1, 1.4, -2), forward: SIMD3(0, 0, -1))
        XCTAssertEqual(here.at, CGPoint(x: 1, y: 2))
        XCTAssertEqual(here.heading.dx, 0, accuracy: 0.001)
        XCTAssertEqual(here.heading.dy, 1, accuracy: 0.001)
    }
}
