import SceneKit
import XCTest
@testable import Recce

private func gap(_ extra: String, kind: String = "not_seen") throws -> GapItem {
    let json = """
    {"id": "g", "kind": "\(kind)", "status": {"state": "open"}, "region": {"centre": [0.0, 2.0, 0.0], "radius": 0.4},
     "text": {"title": "t"}\(extra)}
    """
    return try XCTUnwrap(GapItem(json: XCTUnwrap(JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any])))
}

private let edge = #", "outline": [[-0.6, 2.0, -0.2], [0.0, 2.0, 0.1], [0.6, 2.0, 0.2]]"#
private let loop = #", "outline": [[-0.3, 2.0, -0.3], [0.3, 2.0, -0.3], [0.3, 2.0, 0.3], [-0.3, 2.0, 0.3]]"#
private let views = #"""
, "viewpoints": [{"position": [0.0, 0.5, 0.3], "look_at": [0.0, 2.0, 0.0], "distance_m": 1.5},
                 {"position": [1.2, 0.8, 0.3], "look_at": [0.0, 2.0, 0.0], "distance_m": 1.7}]
"""#

final class GapOutlineTests: XCTestCase {
    func testAnOutlineAndViewpointsAreReadAndOldDataHasNeither() throws {
        let new = try gap(edge + views)
        XCTAssertEqual(new.outline.count, 3)
        XCTAssertEqual(new.viewpoints.count, 2)
        XCTAssertEqual(new.viewpoints[0].lookAt, SIMD3(0, 2, 0))
        let old = try gap(#", "viewpoints": []"#)
        XCTAssertTrue(old.outline.isEmpty)
        XCTAssertTrue(old.viewpoints.isEmpty)
    }

    func testAnEdgeStaysOpenAndARegionCloses() throws {
        XCTAssertFalse(try gap(edge).outlineCloses)
        XCTAssertTrue(try gap(loop, kind: "grazing").outlineCloses)
        let shut = #", "outline": [[0.0, 2.0, 0.0], [0.5, 2.0, 0.0], [0.5, 2.0, 0.5], [0.0, 2.0, 0.02]]"#
        XCTAssertTrue(try gap(shut).outlineCloses, "an edge that meets itself is a loop")
        let spaced = #", "outline": [[0.0, 2.0, 0.0], [0.5, 2.0, 0.0], [0.5, 2.0, 0.5], [0.0, 2.0, 0.149]]"#
        XCTAssertTrue(try gap(spaced).outlineCloses, "as far apart as the Studio chains its points")
    }

    func testTheOutlineInTheRoomAndItsExtent() throws {
        let points = try gap(edge).outlineInRoom
        XCTAssertEqual(points.first, SIMD3(-0.6, -0.2, -2))
        let box = GapGeometry.extent(points)
        XCTAssertEqual(box.centre.x, 0, accuracy: 0.001)
        XCTAssertEqual(box.size.x, 1.2, accuracy: 0.001)
        XCTAssertEqual(box.size.y, 0.4, accuracy: 0.001)
        XCTAssertEqual(box.size.z, 0.12, accuracy: 0.001, "never thinner than the frame's arms")
    }

    func testTheOutlineLandsOnThePhotograph() throws {
        let h = 0.5.squareRoot()
        let camera = PreviewData.Camera(photoId: "a", runId: "r", position: .init(x: 0, y: 0, z: 0),
                                        orientation: .init(x: -h, y: 0, z: 0, w: h),
                                        intrinsics: .init(fx: 100, fy: 100, cx: 160, cy: 120, width: 320, height: 240))
        let points = try XCTUnwrap(GapGeometry.outlinePoints(try gap(edge).outline, camera: camera,
                                                            shown: CGSize(width: 640, height: 480)))
        XCTAssertEqual(points[1].x, 320, accuracy: 0.001)
        XCTAssertEqual(points[1].y, 230, accuracy: 0.001)
        XCTAssertNil(GapGeometry.outlinePoints([SIMD3(0, -2, 0), SIMD3(1, -2, 0)], camera: camera,
                                               shown: CGSize(width: 320, height: 240)), "behind the camera")
    }

    func testTheFirstViewpointThatIsNotBlocked() {
        XCTAssertEqual(GapGeometry.viewpoint(count: 2) { _ in false }, 0)
        XCTAssertEqual(GapGeometry.viewpoint(count: 2) { $0 == 0 }, 1)
        XCTAssertEqual(GapGeometry.viewpoint(count: 2) { _ in true }, 0)
        XCTAssertNil(GapGeometry.viewpoint(count: 0) { _ in false })
    }

    func testAViewpointPutsTheRingOnTheFloor() throws {
        let view = try gap(views).viewpoints[0]
        let ring = try XCTUnwrap(GapGeometry.stand(at: view, floor: -1.2))
        XCTAssertEqual(ring.place, SIMD3(0, -1.2, -0.5))
        XCTAssertEqual(ring.aim, SIMD3(0, 0, -2))
        XCTAssertEqual(try XCTUnwrap(GapGeometry.stand(at: view, floor: nil)).place.y, 0.3 - 1.4, accuracy: 0.001)
    }

    func testTheMapCarriesTheOutline() throws {
        let mark = try XCTUnwrap(LiveMapContent.marks([try gap(edge)], target: "g", closed: false) { _ in true }.first)
        XCTAssertEqual(mark.outline, [CGPoint(x: -0.6, y: 2), CGPoint(x: 0, y: 2), CGPoint(x: 0.6, y: 2)])
    }

    /// The marker over a plain floor, drawn off screen. Written only when GAP_RENDER_DIR is set.
    @MainActor
    func testRenderTheOutlineMarkers() throws {
        guard let dir = ProcessInfo.processInfo.environment["GAP_RENDER_DIR"],
              let device = MTLCreateSystemDefaultDevice() else { return }
        let region = #", "outline": [[-0.45, 2.0, -0.25], [0.1, 2.0, -0.4], [0.5, 2.0, -0.05], [0.3, 2.0, 0.35], [-0.35, 2.0, 0.3]]"#
        let line = #", "outline": [[-0.7, 2.0, -0.15], [-0.3, 2.0, 0.05], [0.1, 2.0, 0.0], [0.45, 2.0, 0.2], [0.75, 2.0, 0.18]]"#
        for (name, item) in [("outline-loop", try gap(region, kind: "grazing")), ("outline-edge", try gap(line))] {
            let scene = SCNScene()
            scene.background.contents = UIColor(white: 0.16, alpha: 1)
            let floor = SCNNode(geometry: SCNPlane(width: 8, height: 8))
            floor.geometry?.materials = [MarkerArt.material(UIColor(white: 0.28, alpha: 1))]
            floor.eulerAngles.x = -.pi / 2
            floor.position.y = -1.21
            scene.rootNode.addChildNode(floor)
            let markers = GapMarkers()
            scene.rootNode.addChildNode(markers.root)
            var pose = matrix_identity_float4x4
            pose.columns.3 = SIMD4(0.6, 0.2, 0.4, 1)
            markers.update(gap: item, closed: false, place: SIMD3(0.2, -1.2, -0.7), camera: pose, reduceMotion: true)
            let camera = SCNNode()
            camera.camera = SCNCamera()
            camera.camera?.fieldOfView = 65
            camera.simdPosition = SIMD3(0.6, 0.2, 0.4)
            camera.look(at: SCNVector3(0, -0.35, -2))
            scene.rootNode.addChildNode(camera)
            let renderer = SCNRenderer(device: device)
            renderer.scene = scene
            renderer.pointOfView = camera
            let image = renderer.snapshot(atTime: 0, with: CGSize(width: 780, height: 1100), antialiasingMode: .multisampling4X)
            try image.pngData()?.write(to: URL(fileURLWithPath: dir).appendingPathComponent("marker-\(name).png"))
        }
    }

    @MainActor
    func testTheMarkerIsDrawnAlongTheOutline() throws {
        func names(_ node: SCNNode) -> Set<String> {
            var out: Set<String> = []
            node.enumerateHierarchy { n, _ in if let name = n.name { out.insert(name) } }
            return out
        }
        let markers = GapMarkers()
        let camera = matrix_identity_float4x4
        markers.update(gap: try gap(edge), closed: false, place: nil, camera: camera, reduceMotion: true)
        XCTAssertTrue(names(markers.root).contains("outline"))
        XCTAssertFalse(names(markers.root).contains("fill"), "an edge has no inside")
        markers.clear()
        markers.update(gap: try gap(loop, kind: "grazing"), closed: false, place: nil, camera: camera, reduceMotion: true)
        XCTAssertTrue(names(markers.root).isSuperset(of: ["outline", "fill"]))
        markers.clear()
        markers.update(gap: try gap(""), closed: false, place: nil, camera: camera, reduceMotion: true)
        XCTAssertFalse(names(markers.root).contains("outline"))
    }
}
