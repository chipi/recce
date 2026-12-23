import ARKit
import SceneKit

/// The coverage veil: ARKit's LiDAR mesh drawn over the camera view, shaded where no photograph has seen it,
/// lighter where one has, clear where two or more have. Each photograph stamps the mesh cells it saw, under
/// the Studio's own limits (0.3 to 3 m, in the frame, facing within 75 degrees); a photograph the Studio holds
/// takes its stamps back. Cells are 12 cm, so the paint survives ARKit re-meshing.
final class CoverageVeil: NSObject, ARSCNViewDelegate, @unchecked Sendable {
    private let lock = NSLock()
    private var counts: [Int64: UInt8] = [:]
    private var stampsOf: [Int: [Int64]] = [:]
    private var fresh: [Int64: CFTimeInterval] = [:]
    private var nodes: [UUID: SCNNode] = [:]
    private var anchors: [UUID: ARMeshAnchor] = [:]
    private var lastPaint: CFTimeInterval = 0
    private var changedAt: CFTimeInterval = 0
    /// One material for every mesh, so a repaint swaps colours, not pipelines.
    private let material: SCNMaterial = {
        let m = SCNMaterial()
        m.lightingModel = .constant
        m.diffuse.contents = UIColor.white
        m.isDoubleSided = true
        m.blendMode = .alpha
        m.writesToDepthBuffer = true
        m.transparencyMode = .singleLayer
        return m
    }()

    static let supported = ARWorldTrackingConfiguration.supportsSceneReconstruction(.mesh)
    private static let cell: Float = 0.12

    static func key(_ p: SIMD3<Float>) -> Int64 {
        let q = (p / cell).rounded(.down)
        return (Int64(q.x) & 0x1FFFFF) << 42 | (Int64(q.y) & 0x1FFFFF) << 21 | (Int64(q.z) & 0x1FFFFF)
    }

    // MARK: Stamps

    /// The cells photograph `index` saw, from its camera and the mesh anchors of its frame.
    func stamp(index: Int, camera: ARCamera, imageSize: CGSize, anchors: [ARAnchor]) {
        let meshes = anchors.compactMap { $0 as? ARMeshAnchor }
        guard !meshes.isEmpty else { return }
        let worldToCam = camera.transform.inverse
        let k = camera.intrinsics
        let centre = SIMD3<Float>(camera.transform.columns.3.x, camera.transform.columns.3.y, camera.transform.columns.3.z)
        var keys = Set<Int64>()
        for anchor in meshes {
            let g = anchor.geometry, m = anchor.transform
            for i in 0..<g.vertices.count {
                let local = g.vertex(i)
                let w4 = m * SIMD4<Float>(local, 1)
                let p = SIMD3<Float>(w4.x, w4.y, w4.z)
                let d = centre - p, dist = simd_length(d)
                guard dist > 0.3, dist < 3 else { continue }
                // ARKit's camera looks down -z with y up; the intrinsics are OpenCV's (x right, y down).
                let c = worldToCam * SIMD4<Float>(p, 1)
                guard c.z < 0 else { continue }
                let u = k[0][0] * c.x / -c.z + k[2][0], v = k[1][1] * -c.y / -c.z + k[2][1]
                guard u >= 0, v >= 0, u < Float(imageSize.width), v < Float(imageSize.height) else { continue }
                let n4 = m * SIMD4<Float>(g.normal(i), 0)
                guard abs(simd_dot(SIMD3(n4.x, n4.y, n4.z), d)) / dist > 0.2588 else { continue }
                keys.insert(Self.key(p))
            }
        }
        let now = CACurrentMediaTime()
        lock.withLock {
            for key in keys {
                let c = counts[key, default: 0]
                counts[key] = c == .max ? c : c + 1
                fresh[key] = now
            }
            stampsOf[index] = Array(keys)
            changedAt = now
        }
    }

    func unstamp(index: Int) {
        lock.withLock {
            for key in stampsOf.removeValue(forKey: index) ?? [] {
                if let c = counts[key] { counts[key] = c > 0 ? c - 1 : 0 }
            }
            changedAt = CACurrentMediaTime()
        }
    }

    func reset() { lock.withLock { counts = [:]; stampsOf = [:]; fresh = [:]; changedAt = CACurrentMediaTime() } }

    // MARK: ARSCNViewDelegate (render thread)

    func renderer(_ renderer: SCNSceneRenderer, nodeFor anchor: ARAnchor) -> SCNNode? {
        guard let mesh = anchor as? ARMeshAnchor else { return nil }
        let node = SCNNode()
        node.geometry = geometry(for: mesh, now: CACurrentMediaTime())
        lock.withLock { nodes[anchor.identifier] = node; anchors[anchor.identifier] = mesh }
        return node
    }

    func renderer(_ renderer: SCNSceneRenderer, didUpdate node: SCNNode, for anchor: ARAnchor) {
        guard let mesh = anchor as? ARMeshAnchor else { return }
        lock.withLock { anchors[anchor.identifier] = mesh }
        node.geometry = geometry(for: mesh, now: CACurrentMediaTime())
    }

    func renderer(_ renderer: SCNSceneRenderer, didRemove node: SCNNode, for anchor: ARAnchor) {
        lock.withLock { nodes[anchor.identifier] = nil; anchors[anchor.identifier] = nil }
    }

    /// Repaints the meshes about four times a second while stamps are new or have changed, so a photograph's
    /// cover shows without waiting for ARKit to update the mesh; idle, it does nothing.
    func renderer(_ renderer: SCNSceneRenderer, updateAtTime time: TimeInterval) {
        let now = CACurrentMediaTime()
        guard now - lastPaint > 0.25 else { return }
        let (current, dirty) = lock.withLock { (nodes.compactMap { id, n in anchors[id].map { (n, $0) } }, now - changedAt < 0.6) }
        guard dirty else { return }
        lastPaint = now
        for (node, anchor) in current { node.geometry = geometry(for: anchor, now: now) }
    }

    private func geometry(for mesh: ARMeshAnchor, now: CFTimeInterval) -> SCNGeometry {
        let g = mesh.geometry, m = mesh.transform
        var colors = [SIMD4<Float>](repeating: .zero, count: g.vertices.count)
        var keys = [Int64](repeating: 0, count: g.vertices.count)
        for i in 0..<g.vertices.count {
            let w = m * SIMD4<Float>(g.vertex(i), 1)
            keys[i] = Self.key(SIMD3(w.x, w.y, w.z))
        }
        lock.withLock {
            for i in 0..<keys.count {
                let key = keys[i]
                if let t = fresh[key], now - t < 0.4 { colors[i] = SIMD4(1, 0.702, 0.42, 0.38); continue }
                switch counts[key] ?? 0 {
                case 0: colors[i] = SIMD4(0.02, 0.02, 0.03, 0.55)
                case 1: colors[i] = SIMD4(0.02, 0.02, 0.03, 0.30)
                default: colors[i] = .zero
                }
            }
        }
        let vertices = SCNGeometrySource(buffer: g.vertices.buffer, vertexFormat: .float3, semantic: .vertex,
                                         vertexCount: g.vertices.count, dataOffset: g.vertices.offset,
                                         dataStride: g.vertices.stride)
        let colorData = colors.withUnsafeBufferPointer { Data(buffer: $0) }
        let colorSource = SCNGeometrySource(data: colorData, semantic: .color, vectorCount: colors.count,
                                            usesFloatComponents: true, componentsPerVector: 4,
                                            bytesPerComponent: 4, dataOffset: 0, dataStride: 16)
        let faces = g.faces
        let faceData = Data(bytes: faces.buffer.contents(), count: faces.count * faces.indexCountPerPrimitive * faces.bytesPerIndex)
        let element = SCNGeometryElement(data: faceData, primitiveType: .triangles, primitiveCount: faces.count,
                                         bytesPerIndex: faces.bytesPerIndex)
        let geometry = SCNGeometry(sources: [vertices, colorSource], elements: [element])
        geometry.materials = [material]
        return geometry
    }
}

private extension ARMeshGeometry {
    // The buffers hold packed float3 (12 bytes), so they are read as three floats, not as a SIMD3.
    private static func read(_ source: ARGeometrySource, _ i: Int) -> SIMD3<Float> {
        let p = source.buffer.contents().advanced(by: source.offset + source.stride * i).assumingMemoryBound(to: Float.self)
        return SIMD3(p[0], p[1], p[2])
    }

    func vertex(_ i: Int) -> SIMD3<Float> { Self.read(vertices, i) }
    func normal(_ i: Int) -> SIMD3<Float> { Self.read(normals, i) }
}
