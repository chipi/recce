import SceneKit
import SwiftUI

/// RC-05's meaning colours, dark theme (fill and ink are the same there).
enum Ink {
    static let bg = Color(red: 0.043, green: 0.051, blue: 0.063)
    static let accent = Color(red: 0.486, green: 0.769, blue: 1.0)
    static let new = Color(red: 1.0, green: 0.702, blue: 0.42)
    static let truth = Color(red: 0.369, green: 0.878, blue: 0.627)
    static let warn = Color(red: 1.0, green: 0.812, blue: 0.361)
    static let error = Color(red: 1.0, green: 0.478, blue: 0.478)
    static let faint = Color(red: 0.173, green: 0.204, blue: 0.259)
    static let dim = Color(red: 0.604, green: 0.639, blue: 0.698)
}

/// The splash: a low-poly iceberg fades in from its peak down, then the wordmark and the paired Studio.
struct SplashView: View {
    @EnvironmentObject var app: AppState
    @State private var showBrand = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            RadialGradient(colors: [Color(red: 0.04, green: 0.075, blue: 0.133), Color(red: 0.02, green: 0.031, blue: 0.059)],
                           center: .init(x: 0.5, y: 0.45), startRadius: 0, endRadius: 520)
                .ignoresSafeArea()
            IcebergView(reduceMotion: reduceMotion).ignoresSafeArea()
            VStack(spacing: 10) {
                Spacer()
                Text("Recce").font(.system(size: 40, weight: .semibold, design: .default))
                    .foregroundStyle(.white)
                Text("Photographs in. A model out, with what it does not know.")
                    .font(.footnote).multilineTextAlignment(.center)
                    .foregroundStyle(Color(red: 0.62, green: 0.86, blue: 1.0).opacity(0.6))
                    .frame(maxWidth: 240)
                Spacer().frame(height: 56)
                HStack(spacing: 6) {
                    if let name = app.studioName {
                        Circle().fill(Ink.truth).frame(width: 7, height: 7)
                        Text(name).font(.caption.monospaced()).foregroundStyle(Ink.dim)
                    }
                }
                .frame(height: 16)
                .padding(.bottom, 30)
            }
            .opacity(showBrand ? 1 : 0)
            .offset(y: showBrand ? 0 : 10)
        }
        .contentShape(Rectangle())
        .onTapGesture { app.splashDone() }
        .task {
            try? await Task.sleep(nanoseconds: reduceMotion ? 300_000_000 : 3_300_000_000)
            withAnimation(.easeOut(duration: 0.6)) { showBrand = true }
            try? await Task.sleep(nanoseconds: 1_300_000_000)
            #if DEBUG
            // `-holdSplash` keeps the splash on screen, for screenshots.
            if ProcessInfo.processInfo.arguments.contains("-holdSplash") { return }
            #endif
            app.splashDone()
        }
    }
}

private struct IcebergView: UIViewRepresentable {
    let reduceMotion: Bool

    func makeUIView(context: Context) -> SCNView {
        let view = SCNView()
        view.backgroundColor = .clear
        view.antialiasingMode = .multisampling4X
        view.scene = Iceberg.scene(reveal: !reduceMotion)
        view.isPlaying = true
        return view
    }

    func updateUIView(_ view: SCNView, context: Context) {}
}

/// The iceberg after the owner's references (2026-12-23), as in RC-M8: a craggy peak above the waterline,
/// widest at the water, a fluted mass below tapering to one deep point. Faces are flat and their shading is
/// baked into vertex colours, so the scene needs no lights.
enum Iceberg {
    private static func hash3(_ x: Float, _ y: Float, _ z: Float) -> Float {
        let v = sin(x * 127.1 + y * 311.7 + z * 74.7) * 43758.5453
        return v - floor(v)
    }

    private static func noise(_ x: Float, _ y: Float, _ z: Float) -> Float {
        let xi = floor(x), yi = floor(y), zi = floor(z)
        let f = { (t: Float) in t * t * (3 - 2 * t) }
        let u = f(x - xi), v = f(y - yi), w = f(z - zi)
        var o: Float = 0
        for dx in 0...1 { for dy in 0...1 { for dz in 0...1 {
            o += hash3(xi + Float(dx), yi + Float(dy), zi + Float(dz))
                * (dx == 1 ? u : 1 - u) * (dy == 1 ? v : 1 - v) * (dz == 1 ? w : 1 - w)
        } } }
        return o * 2 - 1
    }

    private static func profile(_ z: Float) -> Float {
        if z >= 0 { return 0.98 * pow(max(0, 1 - z / 1.3), 1.25) }
        return (1.1 - 0.06 * z) * pow(max(0, 1 - (-z) / 3.3), 0.85) * min(1, 0.92 + (-z) * 0.4)
    }

    /// Rings of vertices from the peak down; z is up here and becomes SceneKit's y.
    private static func rings() -> [[SIMD3<Float>]] {
        let segments = 22
        var zs: [Float] = (0...9).map { 1.3 * (1 - Float($0) / 9) }
        zs += (1...8).map { -3.3 * pow(Float($0) / 8, 1.1) }
        return zs.map { z in
            let r = profile(z)
            if r < 0.02 { return [SIMD3(z > 0 ? -0.1 : 0.12, z > 0 ? 0.05 : -0.06, z)] }
            return (0..<segments).map { k in
                let a = Float(k) / Float(segments) * 2 * .pi, c = cos(a), s = sin(a)
                let m = z >= 0
                    ? 1 + 0.32 * noise(c * 2.2 + 5, s * 2.2, z * 3.2) + 0.12 * noise(c * 6, s * 6, z * 7)
                    : 1 + 0.3 * noise(c * 3.4, s * 3.4 + 9, z * 0.4) + 0.05 * noise(c * 9, s * 9, z * 1.5)
                let dz: Float = z == 0 ? 0 : (z > 0 ? 0.1 : 0.12) * noise(c * 4, s * 4, z * 3 + 20)
                return SIMD3(c * r * m * 1.05, s * r * m * 0.86, z + dz)
            }
        }
    }

    private static func shade(_ a: SIMD3<Float>, _ b: SIMD3<Float>, _ c: SIMD3<Float>, tint: Float) -> SIMD4<Float> {
        let n = simd_normalize(simd_cross(b - a, c - a))
        let d = 0.3 + 0.7 * max(simd_dot(n, simd_normalize(SIMD3<Float>(-0.45, 0.35, 0.82))), 0)
        let z = (a.z + b.z + c.z) / 3
        if z >= 0 {
            let ice = simd_mix(SIMD3<Float>(0.55, 0.72, 0.86), SIMD3<Float>(0.93, 0.97, 1.0), SIMD3(repeating: d))
            return SIMD4(ice * tint, 1)
        }
        let depth = min(1, -z / 3.2)
        var sea = simd_mix(SIMD3<Float>(0.05, 0.14, 0.3), SIMD3<Float>(0.3, 0.58, 0.86), SIMD3(repeating: d)) * (1 - 0.55 * depth)
        sea += SIMD3<Float>(0.5, 0.8, 1.0) * pow(1 - abs(n.z), 3) * 0.12
        // Opaque, with the water's translucency baked in against the background, so SceneKit sorts nothing.
        let a = 0.86 - 0.3 * depth, bg = SIMD3<Float>(0.025, 0.04, 0.075)
        return SIMD4(simd_mix(bg, sea * tint, SIMD3(repeating: a)), 1)
    }

    /// One node per band of faces, so the reveal can run from the peak down.
    static func scene(reveal: Bool) -> SCNScene {
        let scene = SCNScene()
        let berg = SCNNode()
        let r = rings()
        var seed: UInt64 = 11
        let rnd = { () -> Float in seed = seed &* 6364136223846793005 &+ 1442695040888963407; return Float(seed >> 40) / Float(1 << 24) }
        for ri in 0..<(r.count - 1) {
            let A = r[ri], B = r[ri + 1], S = max(A.count, B.count)
            var verts: [SIMD3<Float>] = [], cols: [SIMD4<Float>] = []
            func face(_ a: SIMD3<Float>, _ b: SIMD3<Float>, _ c: SIMD3<Float>) {
                // SceneKit reads vertex colours as linear: the sRGB values baked here are converted first.
                let srgb = shade(a, b, c, tint: 0.88 + 0.24 * rnd())
                let col = SIMD4(pow(srgb.x, 2.2), pow(srgb.y, 2.2), pow(srgb.z, 2.2), srgb.w)
                for p in [a, b, c] { verts.append(SIMD3(p.x, p.z, -p.y)); cols.append(col) }
            }
            for k in 0..<S {
                let k1 = (k + 1) % S
                if A.count == 1 { face(A[0], B[k1], B[k]) }
                else if B.count == 1 { face(A[k], A[k1], B[0]) }
                else if (k + ri) % 2 == 1 { face(A[k], A[k1], B[k1]); face(A[k], B[k1], B[k]) }
                else { face(A[k], A[k1], B[k]); face(A[k1], B[k1], B[k]) }
            }
            let vs = SCNGeometrySource(data: verts.withUnsafeBufferPointer { Data(buffer: $0) }, semantic: .vertex,
                                       vectorCount: verts.count, usesFloatComponents: true, componentsPerVector: 3,
                                       bytesPerComponent: 4, dataOffset: 0, dataStride: MemoryLayout<SIMD3<Float>>.stride)
            let cs = SCNGeometrySource(data: cols.withUnsafeBufferPointer { Data(buffer: $0) }, semantic: .color,
                                       vectorCount: cols.count, usesFloatComponents: true, componentsPerVector: 4,
                                       bytesPerComponent: 4, dataOffset: 0, dataStride: 16)
            let idx = (0..<Int32(verts.count)).map { $0 }
            let el = SCNGeometryElement(indices: idx, primitiveType: .triangles)
            let g = SCNGeometry(sources: [vs, cs], elements: [el])
            let m = SCNMaterial()
            m.lightingModel = .constant
            m.diffuse.contents = UIColor.white
            g.materials = [m]
            let node = SCNNode(geometry: g)
            if reveal {
                node.opacity = 0
                node.runAction(.sequence([.wait(duration: 0.15 + Double(ri) * 0.16), .fadeIn(duration: 0.45)]))
            }
            berg.addChildNode(node)
        }
        berg.runAction(.repeatForever(.rotateBy(x: 0, y: .pi * 2, z: 0, duration: 44)))
        scene.rootNode.addChildNode(berg)
        let cam = SCNCamera()
        cam.fieldOfView = 34
        cam.projectionDirection = .vertical
        let camNode = SCNNode()
        camNode.camera = cam
        camNode.position = SCNVector3(0, 0.7, 13.5)
        camNode.look(at: SCNVector3(0, -1.6, 0))
        scene.rootNode.addChildNode(camNode)
        return scene
    }
}
