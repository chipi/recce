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
    /// Geometry is built on this queue, never on the render thread; the render thread only swaps it in.
    private let paintQueue = DispatchQueue(label: "io.github.chipi.recce.veil", qos: .userInitiated)
    private var pending: [UUID: SCNGeometry] = [:]
    private var queued: Set<UUID> = []
    private var anchorsOf: [Int: Set<UUID>] = [:]
    /// The cells each mesh piece covers, so "done" and "where is the unseen part" count the room found so far.
    private var meshKeys: [UUID: Set<Int64>] = [:]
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

    /// The centre of a cell, back from its key.
    static func centre(of key: Int64) -> SIMD3<Float> {
        func field(_ shift: Int64) -> Float {
            var v = (key >> shift) & 0x1FFFFF
            if v & 0x100000 != 0 { v -= 0x200000 }
            return (Float(v) + 0.5) * cell
        }
        return SIMD3(field(42), field(21), field(0))
    }

    /// The share of the room's mesh cells found so far that two or more photographs have seen.
    func donePercent() -> Int {
        // Copied under the lock, worked out off it: the render thread takes the same lock.
        let (meshes, seen) = lock.withLock { (meshKeys, counts) }
        let all = meshes.values.reduce(into: Set<Int64>()) { $0.formUnion($1) }
        guard !all.isEmpty else { return 0 }
        return Int((100 * Double(all.filter { (seen[$0] ?? 0) >= 2 }.count) / Double(all.count)).rounded())
    }

    /// Up to `limit` cells of the mesh found so far that no photograph has seen, as world points; the
    /// screen projects them to show which way to turn.
    func unseenCells(limit: Int = 400) -> [SIMD3<Float>] {
        let (meshes, seen) = lock.withLock { (meshKeys, counts) }
        let unseen = Array(meshes.values.reduce(into: Set<Int64>()) { $0.formUnion($1) }.filter { (seen[$0] ?? 0) == 0 })
        let step = max(1, unseen.count / limit)
        return stride(from: 0, to: unseen.count, by: step).map { Self.centre(of: unseen[$0]) }
    }

    /// Whether the scanned mesh has a piece at this spot.
    func hasMesh(at spot: SIMD3<Float>) -> Bool {
        let meshes = lock.withLock { meshKeys }
        let around: [Float] = [-Self.cell, 0, Self.cell]
        let keys = around.flatMap { x in around.flatMap { y in around.map { z in Self.key(spot + SIMD3(x, y, z)) } } }
        return meshes.values.contains { cells in keys.contains(where: cells.contains) }
    }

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
        var keys = Set<Int64>(), touched = Set<UUID>()
        for anchor in meshes {
            let g = anchor.geometry, m = anchor.transform
            // A mesh piece is a few metres across at most: one whose origin is over 6 m away cannot hold a
            // vertex within the 3 m limit, so it is not read at all.
            let o = SIMD3<Float>(m.columns.3.x, m.columns.3.y, m.columns.3.z)
            if simd_distance(o, centre) > 6 { continue }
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
                touched.insert(anchor.identifier)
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
            anchorsOf[index] = touched
        }
        // Only the meshes this photograph saw are repainted: now with the orange flash, and once it has faded.
        schedule(touched)
        schedule(touched, after: 0.45)
    }

    func unstamp(index: Int) {
        let touched: Set<UUID> = lock.withLock {
            for key in stampsOf.removeValue(forKey: index) ?? [] {
                if let c = counts[key] { counts[key] = c > 0 ? c - 1 : 0 }
            }
            return anchorsOf.removeValue(forKey: index) ?? []
        }
        schedule(touched)
    }

    func reset() {
        let all: Set<UUID> = lock.withLock {
            counts = [:]; stampsOf = [:]; fresh = [:]; anchorsOf = [:]
            return Set(anchors.keys)
        }
        schedule(all)
    }

    /// Builds the given meshes' geometry off the render thread; a mesh already queued is not queued twice.
    private func schedule(_ ids: Set<UUID>, after delay: Double = 0) {
        guard !ids.isEmpty else { return }
        paintQueue.asyncAfter(deadline: .now() + delay) { [weak self] in
            guard let self else { return }
            let todo: [(UUID, ARMeshAnchor)] = self.lock.withLock {
                let ready = ids.subtracting(self.queued).compactMap { id in self.anchors[id].map { (id, $0) } }
                self.queued.formUnion(ready.map(\.0))
                return ready
            }
            let now = CACurrentMediaTime()
            for (id, mesh) in todo {
                let g = self.geometry(for: mesh, now: now)
                self.lock.withLock { self.pending[id] = g; self.queued.remove(id) }
            }
        }
    }

    // MARK: ARSCNViewDelegate (render thread)

    func renderer(_ renderer: SCNSceneRenderer, nodeFor anchor: ARAnchor) -> SCNNode? {
        guard let mesh = anchor as? ARMeshAnchor else { return nil }
        let node = SCNNode()
        lock.withLock { nodes[anchor.identifier] = node; anchors[anchor.identifier] = mesh }
        schedule([anchor.identifier])
        return node
    }

    func renderer(_ renderer: SCNSceneRenderer, didUpdate node: SCNNode, for anchor: ARAnchor) {
        guard let mesh = anchor as? ARMeshAnchor else { return }
        lock.withLock { anchors[anchor.identifier] = mesh }
        schedule([anchor.identifier])
    }

    func renderer(_ renderer: SCNSceneRenderer, didRemove node: SCNNode, for anchor: ARAnchor) {
        lock.withLock {
            nodes[anchor.identifier] = nil; anchors[anchor.identifier] = nil; pending[anchor.identifier] = nil
            meshKeys[anchor.identifier] = nil
        }
    }

    /// Swaps in whatever geometry the paint queue has finished; the render thread builds nothing.
    func renderer(_ renderer: SCNSceneRenderer, updateAtTime time: TimeInterval) {
        let ready: [(SCNNode, SCNGeometry)] = lock.withLock {
            defer { pending = [:] }
            return pending.compactMap { id, g in nodes[id].map { ($0, g) } }
        }
        for (node, g) in ready { node.geometry = g }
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
            meshKeys[mesh.identifier] = Set(keys)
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
