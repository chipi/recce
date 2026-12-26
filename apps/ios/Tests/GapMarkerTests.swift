import SceneKit
import SwiftUI
import XCTest
@testable import Recce

private func gap(_ id: String, x: Double, runs: [String] = ["r"]) -> GapItem {
    GapItem(json: ["id": id, "kind": "not_seen", "status": ["state": "open"],
                   "text": ["title": "Only one photograph saw past this edge: 1.6 m of edge"],
                   "evidence": ["runs": runs], "region": ["centre": [x, 2.0, 0.0], "radius": 0.25]])!
}

/// The phone at `at`, level, looking along ARKit's -z.
private func pose(_ at: SIMD3<Float>) -> simd_float4x4 {
    var t = matrix_identity_float4x4
    t.columns.3 = SIMD4(at, 1)
    return t
}

@MainActor
final class SharedGapStateTests: XCTestCase {
    func testTheStripThePinAndTheMapAdvanceTogether() async throws {
        let guide = GapGuide()
        guide.begin(with: [gap("a", x: 0), gap("b", x: 1)])
        func marks() -> [LiveMapContent.Mark] {
            LiveMapContent.marks(guide.gaps, target: guide.target?.id, closed: guide.closed) { _ in true }
        }
        XCTAssertEqual(marks().map(\.target), [true, false])
        guide.update([gap("b", x: 1)])
        XCTAssertTrue(guide.closed)
        XCTAssertEqual(guide.target?.id, "a", "the closed one is shown as closed first")
        XCTAssertEqual(marks().map(\.id), ["b"])
        try await Task.sleep(nanoseconds: 1_900_000_000)
        XCTAssertEqual(guide.target?.id, "b")
        XCTAssertEqual(marks().map(\.target), [true])
    }

    func testAnOtherWorldsGapIsNotOnTheLiveMap() {
        let marks = LiveMapContent.marks([gap("old", x: 0, runs: ["old"]), gap("new", x: 1)], target: "new", closed: false) {
            GapGeometry.isInRoom($0, runsOfThisWorld: ["r"])
        }
        XCTAssertEqual(marks.map(\.id), ["new"])
    }
}

final class LiveMapTests: XCTestCase {
    func testTheMapCoversNeitherTheStripNorTheAimBox() {
        for screen in [CGSize(width: 320, height: 548), CGSize(width: 390, height: 763), CGSize(width: 430, height: 839)] {
            let aimTop = screen.height / 2 - MiniMapLayout.aimAbove
            for strip in [CGFloat(52), 90, 130, 200, 320] {
                for expanded in [false, true] {
                    guard let f = MiniMapLayout.frame(screen: screen, stripBottom: strip, expanded: expanded) else { continue }
                    XCTAssertGreaterThan(f.minY, strip)
                    XCTAssertLessThan(f.maxY, aimTop)
                    XCTAssertGreaterThanOrEqual(f.height, MiniMapLayout.smallest)
                    XCTAssertTrue(CGRect(origin: .zero, size: screen).contains(f))
                }
            }
        }
        let large = MiniMapLayout.frame(screen: CGSize(width: 390, height: 763), stripBottom: 90, expanded: true)
        XCTAssertEqual(large?.width, 366)
        XCTAssertEqual(large?.height, 235.5)
        XCTAssertNil(MiniMapLayout.frame(screen: CGSize(width: 320, height: 548), stripBottom: 220, expanded: false))
    }

    func testHeadingUpPutsAheadAtTheTop() {
        let turned = LiveMapContent.turned(CGPoint(x: 3, y: 1), about: CGPoint(x: 1, y: 1), heading: CGVector(dx: 1, dy: 0))
        XCTAssertEqual(turned.x, 1, accuracy: 0.001)
        XCTAssertEqual(turned.y, 3, accuracy: 0.001)
    }

    /// What one redraw of the large map costs on the processor, with a long run and a full footprint.
    @MainActor
    func testTheCostOfOneRedraw() {
        let content = LiveMapContent(
            footprint: (0..<600).map { CGPoint(x: Double($0 % 40) * 0.1, y: Double($0 / 40) * 0.2) },
            track: (0..<300).map { CGPoint(x: cos(Double($0) / 30), y: sin(Double($0) / 30)) },
            gaps: (1...12).map { LiveMapContent.Mark(id: "\($0)", number: $0, at: CGPoint(x: Double($0) * 0.3, y: 1),
                                                     target: $0 == 1, closed: false) },
            you: Standing(at: CGPoint(x: 1, y: 1), heading: CGVector(dx: 0, dy: 1)))
        func redraw() -> CGImage? {
            let renderer = ImageRenderer(content: Canvas { gc, size in content.headingUp().draw(gc, size: size, numbered: true) }
                .frame(width: 366, height: 236))
            renderer.scale = 3
            return renderer.cgImage
        }
        XCTAssertNotNil(redraw())
        let start = CACurrentMediaTime()
        for _ in 0..<50 { XCTAssertNotNil(redraw()) }
        let each = (CACurrentMediaTime() - start) / 50 * 1000
        print("FLOORMAP redraw \(String(format: "%.2f", each)) ms (render to an image, simulator)")
        XCTAssertLessThan(each, 50)
    }
}

@MainActor
final class GapMarkerSceneTests: XCTestCase {
    private func names(_ node: SCNNode) -> Set<String> {
        var out: Set<String> = []
        node.enumerateHierarchy { n, _ in if let name = n.name { out.insert(name) } }
        return out
    }

    func testReadinessFillsAsThePhoneGetsThereAndIsFullOnlyWhenUsable() {
        let g = SIMD3<Float>(0, 1, -2), s = SIMD3<Float>(0, 0, 0)
        func at(_ p: SIMD3<Float>, _ forward: SIMD3<Float>) -> Double {
            GapGeometry.readiness(phone: p, forward: forward, gap: g, stand: s)
        }
        let far = at(SIMD3(0, 1.2, 2.5), SIMD3(0, 0, -1))
        let near = at(SIMD3(0, 1.2, 1.0), SIMD3(0, 0, -1))
        let turnedAway = at(SIMD3(0, 1.2, 0.2), SIMD3(0, 0, 1))
        XCTAssertLessThan(far, near)
        XCTAssertLessThan(turnedAway, 1)
        XCTAssertEqual(at(SIMD3(0, 1.2, 0.2), SIMD3(0, 0, -1)), 1)
    }

    func testMarkersKeepTheirSizeWithinBounds() {
        XCTAssertEqual(GapGeometry.bracketSide(radius: 0.01), 0.2)
        XCTAssertEqual(GapGeometry.bracketSide(radius: 4), 1.2)
        XCTAssertEqual(GapGeometry.frameScale(side: 0.5, distance: 3), 1)
        XCTAssertEqual(GapGeometry.frameScale(side: 0.5, distance: 0.6), 0.54, accuracy: 0.001)
        XCTAssertEqual(GapGeometry.lineThickness(distance: 0.1), GapGeometry.lineThickness(distance: 0.8))
        let label = CGSize(width: 200, height: 60)
        for anchor in [CGPoint(x: -400, y: -900), CGPoint(x: 900, y: 2000), CGPoint(x: 195, y: 300)] {
            let c = GapGeometry.labelAbove(anchor, label: label, width: 390, top: 150, bottom: 600)
            XCTAssertTrue(CGRect(x: 0, y: 150, width: 390, height: 450)
                .contains(CGRect(x: c.x - 100, y: c.y - 30, width: 200, height: 60)), "\(anchor)")
        }
        XCTAssertEqual(GapGeometry.trailSteps(length: 0.3), 0)
        XCTAssertEqual(GapGeometry.trailSteps(length: 100), 12)
    }

    func testTheSceneHoldsThePinThePlaceAndThePathThenTheTick() {
        let markers = GapMarkers()
        let place = SIMD3<Float>(0, -1.2, -0.6)
        markers.update(gap: gap("a", x: 0), closed: false, place: place, pathClear: true, camera: pose(SIMD3(1.5, 0, 1)), reduceMotion: false)
        XCTAssertTrue(names(markers.root).isSuperset(of: ["pin", "frame", "stand", "trail", "wedge", "core", "hidden", "seen"]))
        XCTAssertFalse(markers.inPosition)
        // ARKit's place of the Studio's (0, 2, 0) is (0, 0, -2); stand in the ring and look at it.
        markers.update(gap: gap("a", x: 0), closed: false, place: place, pathClear: true, camera: pose(SIMD3(0, 0, -0.6)), reduceMotion: false)
        XCTAssertTrue(markers.inPosition)
        markers.update(gap: gap("a", x: 0), closed: true, place: place, pathClear: true, camera: pose(SIMD3(0, 0, -0.6)), reduceMotion: true)
        XCTAssertTrue(names(markers.root).contains("check"))
        XCTAssertFalse(names(markers.root).contains("stand"))
        XCTAssertFalse(markers.inPosition)
        markers.update(gap: nil, closed: false, place: nil, camera: pose(.zero), reduceMotion: false)
        XCTAssertTrue(markers.root.childNodes.isEmpty)
    }

    /// What one update costs on the processor, walking and standing still.
    func testTheCostOfAMarkerUpdate() {
        let markers = GapMarkers()
        let place = SIMD3<Float>(0, -1.2, -0.6)
        func each(_ step: Float) -> Double {
            let start = CACurrentMediaTime()
            for i in 0..<60 {
                markers.update(gap: gap("a", x: 0), closed: false, place: place,
                               camera: pose(SIMD3(1.5, 0, 4 - Float(i) * step)), reduceMotion: false)
            }
            return (CACurrentMediaTime() - start) / 60 * 1000
        }
        let walking = each(0.05), still = each(0)
        print("MARKERS update walking \(String(format: "%.2f", walking)) ms, still \(String(format: "%.2f", still)) ms (simulator)")
        XCTAssertLessThan(walking, 50)
    }

    func testWithReduceMotionNothingPulses() {
        let still = MarkerArt.bracket(side: 0.5, thickness: 0.01, colour: MarkerArt.warn, pulses: false)
        XCTAssertFalse(still.childNode(withName: "core", recursively: true)!.hasActions)
        let breathing = MarkerArt.bracket(side: 0.5, thickness: 0.01, colour: MarkerArt.warn, pulses: true)
        XCTAssertTrue(breathing.childNode(withName: "core", recursively: true)!.hasActions)
    }

    func testAHiddenCopyIgnoresDepthAndIsFaint() {
        let both = MarkerArt.layered(MarkerArt.bracket(side: 0.5, thickness: 0.01, colour: MarkerArt.warn, pulses: false))
        let hidden = both.childNode(withName: "hidden", recursively: false)!.childNodes[0].geometry!.firstMaterial!
        let seen = both.childNode(withName: "seen", recursively: false)!.childNodes[0].geometry?.firstMaterial
        XCTAssertFalse(hidden.readsFromDepthBuffer)
        XCTAssertLessThan(hidden.transparency, 0.3)
        XCTAssertTrue(seen?.readsFromDepthBuffer ?? true)
    }

    func testTheOutlineSitsOnTheGapInThePicture() {
        let h = 0.5.squareRoot()
        let camera = PreviewData.Camera(photoId: "a", runId: "r", position: .init(x: 0, y: 0, z: 0),
                                        orientation: .init(x: -h, y: 0, z: 0, w: h),
                                        intrinsics: .init(fx: 100, fy: 100, cx: 160, cy: 120, width: 320, height: 240))
        let box = GapGeometry.outline(centre: SIMD3(0, 2, 0), radius: 0.8, camera: camera, shown: CGSize(width: 640, height: 480))
        XCTAssertEqual(box, CGRect(x: 240, y: 160, width: 160, height: 160))
        XCTAssertNil(GapGeometry.outline(centre: SIMD3(9, 2, 0), radius: 0.1, camera: camera, shown: CGSize(width: 320, height: 240)))
    }

    /// The markers drawn off screen over a plain floor and a box in front of part of the gap, for a look at
    /// them without a camera. Written only when GAP_RENDER_DIR is set.
    func testRenderTheMarkers() throws {
        guard let dir = ProcessInfo.processInfo.environment["GAP_RENDER_DIR"],
              let device = MTLCreateSystemDefaultDevice() else { return }
        let gapItem = gap("a", x: 0)
        let place = SIMD3<Float>(0.35, -1.2, -0.7)
        for (name, phone) in [("approach", SIMD3<Float>(0.9, 0.25, 1.4)), ("in-position", SIMD3<Float>(0.35, 0.25, -0.15)),
                              ("closed", SIMD3<Float>(0.9, 0.25, 1.4))] {
            let scene = SCNScene()
            scene.background.contents = UIColor(white: 0.16, alpha: 1)
            let floor = SCNNode(geometry: SCNPlane(width: 8, height: 8))
            floor.geometry?.materials = [MarkerArt.material(UIColor(white: 0.28, alpha: 1))]
            floor.eulerAngles.x = -.pi / 2
            floor.position.y = -1.21
            let wall = SCNNode(geometry: SCNBox(width: 0.35, height: 1.6, length: 0.1, chamferRadius: 0))
            let solid = MarkerArt.material(UIColor(white: 0.42, alpha: 1))
            solid.writesToDepthBuffer = true
            wall.geometry?.materials = [solid]
            wall.position = SCNVector3(-0.22, -0.4, -1.6)
            scene.rootNode.addChildNode(floor)
            scene.rootNode.addChildNode(wall)
            let markers = GapMarkers()
            scene.rootNode.addChildNode(markers.root)
            markers.update(gap: gapItem, closed: false, place: place, camera: pose(phone), reduceMotion: true)
            if name == "closed" {
                markers.update(gap: gapItem, closed: true, place: place, camera: pose(phone), reduceMotion: true)
            }
            let camera = SCNNode()
            camera.camera = SCNCamera()
            camera.camera?.fieldOfView = 65
            camera.camera?.zNear = 0.05
            camera.simdPosition = phone
            camera.look(at: SCNVector3(0.1, name == "in-position" ? -0.75 : -0.4, -1.7))
            scene.rootNode.addChildNode(camera)
            let renderer = SCNRenderer(device: device)
            renderer.scene = scene
            renderer.pointOfView = camera
            let image = renderer.snapshot(atTime: 0, with: CGSize(width: 780, height: 1688), antialiasingMode: .multisampling4X)
            try image.pngData()?.write(to: URL(fileURLWithPath: dir).appendingPathComponent("marker-\(name).png"))
        }
    }
}
