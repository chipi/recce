import simd
import XCTest
@testable import Recce

/// Where the phone may tell a person to stand: they walk there looking at the screen.
@MainActor
final class StandingPlaceTests: XCTestCase {
    private func gap(_ extra: String) throws -> GapItem {
        let json = """
        {"id": "g", "kind": "not_seen", "status": {"state": "open"}, "region": {"centre": [0.0, 2.0, 0.0], "radius": 0.3},
         "text": {"title": "t"}\(extra)}
        """
        return try XCTUnwrap(GapItem(json: XCTUnwrap(JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any])))
    }

    /// A 4 m square of floor 1.4 m under a phone at height 0.
    private func floor(y: Float = -1.4, half: Float = 4, classified: Bool = true) -> FloorPlane {
        var transform = matrix_identity_float4x4
        transform.columns.3 = SIMD4(0, y, 0, 1)
        return FloorPlane(transform: transform, boundary: [SIMD3(-half, 0, -half), SIMD3(half, 0, -half),
                                                           SIMD3(half, 0, half), SIMD3(-half, 0, half)],
                          isFloor: classified, isUnclassified: !classified)
    }

    private func place(_ gap: GapItem, planes: [FloorPlane], scanned: Bool = true, index: Int? = nil) -> SIMD3<Float>? {
        StandingPlace.of(gap: gap, viewpoint: index, floor: -1.4, seenFrom: SIMD3(0, 0, 0.5), phoneY: 0,
                         planes: planes, scanned: { _ in scanned })?.place
    }

    func testAStudioThatSendsAnEmptyListGivesNoStandingPlace() throws {
        let new = try gap(#", "viewpoints": []"#)
        XCTAssertTrue(new.sendsViewpoints)
        XCTAssertNil(place(new, planes: [floor()]))
    }

    func testOldDataOnADetectedFloorGivesOne() throws {
        let old = try gap("")
        XCTAssertFalse(old.sendsViewpoints)
        XCTAssertEqual(try XCTUnwrap(place(old, planes: [floor()])).y, -1.4, accuracy: 0.001)
        XCTAssertNotNil(place(old, planes: [floor(classified: false)]))
    }

    func testOldDataWithoutAFloorUnderTheSpotGivesNone() throws {
        let old = try gap("")
        XCTAssertNil(place(old, planes: []))
        XCTAssertNil(place(old, planes: [floor(half: 0.2)]), "the floor does not reach the spot")
        XCTAssertNil(place(old, planes: [floor()], scanned: false), "outside what was scanned")
        XCTAssertNil(place(old, planes: [floor(y: -4.4)]), "the floor below an edge")
        XCTAssertNil(place(old, planes: [floor(y: -0.5, classified: false)]), "a table")
    }

    func testTheStudiosViewpointIsUsedAsItIs() throws {
        let new = try gap(#", "viewpoints": [{"position": [0.0, 0.5, 0.0], "look_at": [0.0, 2.0, 0.0]}]"#)
        XCTAssertNotNil(place(new, planes: [], scanned: false, index: 0))
    }

    func testInPositionWithoutAPlaceIsJudgedByDistanceAndAngle() throws {
        let markers = GapMarkers()
        let target = try gap(#", "viewpoints": []"#)
        var camera = matrix_identity_float4x4
        markers.update(gap: target, closed: false, place: nil, camera: camera, reduceMotion: true)
        XCTAssertTrue(markers.inPosition, "2 m from the gap, looking at it")
        XCTAssertNil(markers.root.childNode(withName: "stand", recursively: true)?.childNodes.first)
        XCTAssertNil(markers.root.childNode(withName: "trail", recursively: true)?.childNodes.first)
        camera.columns.3 = SIMD4(0, 0, 5, 1)
        markers.update(gap: target, closed: false, place: nil, camera: camera, reduceMotion: true)
        XCTAssertFalse(markers.inPosition)
    }

    func testTheSafetyLineIsOnTheLegend() {
        XCTAssertEqual(CaptureLegend.safety,
                       "Look where you walk: the markers do not know about steps, edges or obstacles.")
    }
}
