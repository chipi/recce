import SceneKit
import SwiftUI

/// The sample's mesh: flat arrays of positions (metres, y up), one colour per vertex and triangle indices.
struct SampleModel: Decodable, Sendable {
    let vertices: [Float]
    let colors: [UInt8]
    let triangles: [Int32]

    private static let centre = SCNVector3(0, 0.65, 0)

    /// The arrays agree with each other: an index past the end would crash the renderer.
    var isWhole: Bool {
        let count = vertices.count / 3
        return count > 0 && vertices.count == count * 3 && colors.count == vertices.count
            && !triangles.isEmpty && triangles.count % 3 == 0 && triangles.allSatisfy { $0 >= 0 && $0 < count }
    }

    func scene() -> SCNScene {
        let count = vertices.count / 3
        let points = (0..<count).map { SIMD3(vertices[$0 * 3], vertices[$0 * 3 + 1], vertices[$0 * 3 + 2]) }
        var normals = [SIMD3<Float>](repeating: .zero, count: count)
        for t in stride(from: 0, to: triangles.count, by: 3) {
            let (a, b, c) = (Int(triangles[t]), Int(triangles[t + 1]), Int(triangles[t + 2]))
            let n = simd_cross(points[b] - points[a], points[c] - points[a])
            normals[a] += n
            normals[b] += n
            normals[c] += n
        }
        let shades = colors.map { Float($0) / 255 }
        let colour = SCNGeometrySource(
            data: shades.withUnsafeBytes { Data($0) }, semantic: .color, vectorCount: count, usesFloatComponents: true,
            componentsPerVector: 3, bytesPerComponent: 4, dataOffset: 0, dataStride: 12)
        let geometry = SCNGeometry(
            sources: [SCNGeometrySource(vertices: points.map { SCNVector3($0) }),
                      SCNGeometrySource(normals: normals.map {
                          SCNVector3(simd_length($0) > 0 ? simd_normalize($0) : SIMD3(0, 1, 0))
                      }),
                      colour],
            elements: [SCNGeometryElement(indices: triangles, primitiveType: .triangles)])
        let material = SCNMaterial()
        material.lightingModel = .lambert
        material.isDoubleSided = true
        geometry.materials = [material]

        let scene = SCNScene()
        scene.background.contents = UIColor(Ink.bg)
        scene.rootNode.addChildNode(SCNNode(geometry: geometry))
        let ambient = SCNNode()
        ambient.light = SCNLight()
        ambient.light?.type = .ambient
        ambient.light?.intensity = 450
        scene.rootNode.addChildNode(ambient)
        let sun = SCNNode()
        sun.light = SCNLight()
        sun.light?.type = .directional
        sun.light?.intensity = 750
        sun.eulerAngles = SCNVector3(-0.8, 0.7, 0)
        scene.rootNode.addChildNode(sun)
        return scene
    }

    /// Where the model is first seen from.
    static func camera() -> SCNNode {
        let node = SCNNode()
        node.camera = SCNCamera()
        node.camera?.fieldOfView = 42
        node.camera?.zNear = 0.05
        node.position = SCNVector3(1.9, 1.8, 2.5)
        node.look(at: centre)
        return node
    }

    /// The card's picture, drawn from the model: no image file is bundled.
    func picture() throws -> Data {
        let renderer = SCNRenderer(device: MTLCreateSystemDefaultDevice())
        renderer.scene = scene()
        renderer.pointOfView = Self.camera()
        let image = renderer.snapshot(atTime: 0, with: CGSize(width: 800, height: 600), antialiasingMode: .multisampling4X)
        guard let data = image.jpegData(compressionQuality: 0.85) else {
            throw StudioError.transport("the sample's picture could not be drawn")
        }
        return data
    }

    static var target: SCNVector3 { centre }
}

/// The model in a view that turns it by hand; a change of `fit` puts the camera back.
struct SampleModelView: UIViewRepresentable {
    let model: SampleModel
    let fit: Int

    final class Coordinator {
        var fit = 0
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> SCNView {
        let view = SCNView()
        view.scene = model.scene()
        view.antialiasingMode = .multisampling4X
        view.allowsCameraControl = true
        view.defaultCameraController.interactionMode = .orbitTurntable
        view.backgroundColor = UIColor(Ink.bg)
        frame(view)
        return view
    }

    func updateUIView(_ view: SCNView, context: Context) {
        guard context.coordinator.fit != fit else { return }
        context.coordinator.fit = fit
        frame(view)
    }

    private func frame(_ view: SCNView) {
        view.pointOfView?.removeFromParentNode()
        let camera = SampleModel.camera()
        view.scene?.rootNode.addChildNode(camera)
        view.pointOfView = camera
        view.defaultCameraController.target = SampleModel.target
    }
}
