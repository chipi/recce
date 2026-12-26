import CoreGraphics
import Foundation
import simd

/// GET /projects/{id}/preview, the part the phone draws: the photographs' cameras, the points and the floor.
/// The world is the Studio's (z up), a camera is camera-to-world with OpenCV axes (x right, y down, z ahead).
struct PreviewData: Decodable, Equatable {
    struct Camera: Decodable, Equatable {
        struct Position: Decodable, Equatable { let x, y, z: Double }
        struct Orientation: Decodable, Equatable { let x, y, z, w: Double }
        struct Intrinsics: Decodable, Equatable { let fx, fy, cx, cy, width, height: Double }

        let photoId: String
        let runId: String
        var position: Position? = nil
        var orientation: Orientation? = nil
        var intrinsics: Intrinsics? = nil
        /// Not a phone's photograph: its thumbnail already stands upright, `turn` clockwise from these pixels.
        var upright: Bool? = nil
        var turn: Int? = nil

        var centre: SIMD3<Double>? { position.map { SIMD3($0.x, $0.y, $0.z) } }
        var rotation: simd_quatd? { orientation.map { simd_quatd(ix: $0.x, iy: $0.y, iz: $0.z, r: $0.w) } }
    }

    struct Points: Decodable, Equatable { let xyz: [Double] }

    var cameras: [Camera] = []
    var points: Points? = nil
    var floorZ: Double? = nil
}

enum GapGeometry {
    /// A point of the Studio's world in a photograph's pixels, and a sphere's radius there; nil when it is
    /// behind the camera or the camera is not placed.
    static func project(_ point: SIMD3<Double>, radius: Double, into camera: PreviewData.Camera)
        -> (pixel: CGPoint, radius: CGFloat, depth: Double)? {
        guard let centre = camera.centre, let rotation = camera.rotation, let k = camera.intrinsics else { return nil }
        let local = rotation.inverse.act(point - centre)
        guard local.z > 0.1 else { return nil }
        return (CGPoint(x: k.fx * local.x / local.z + k.cx, y: k.fy * local.y / local.z + k.cy),
                CGFloat(k.fx * radius / local.z), local.z)
    }

    /// The photograph to recognise the place by: one whose picture holds the point, those the gap's evidence
    /// names before others, then the nearest.
    static func bestCamera(for point: SIMD3<Double>, photos: [String], runs: [String],
                           among cameras: [PreviewData.Camera]) -> PreviewData.Camera? {
        cameras.compactMap { camera -> (PreviewData.Camera, Bool, Double)? in
            guard let k = camera.intrinsics, let seen = project(point, radius: 0, into: camera),
                  seen.pixel.x >= 0, seen.pixel.x <= k.width, seen.pixel.y >= 0, seen.pixel.y <= k.height else { return nil }
            return (camera, photos.contains(camera.photoId) && runs.contains(camera.runId), seen.depth)
        }
        .min { a, b in a.1 != b.1 ? a.1 : a.2 < b.2 }?.0
    }

    /// The photograph for a gap: the one the Studio says it is nearest to, when its picture holds the gap,
    /// else the best of the others.
    static func camera(for gap: GapItem, among cameras: [PreviewData.Camera]) -> PreviewData.Camera? {
        guard let centre = gap.studioCentre else { return nil }
        if let from = gap.from,
           let named = cameras.first(where: { $0.photoId == from.photoID && $0.runId == from.runID }),
           bestCamera(for: centre, photos: [], runs: [], among: [named]) != nil {
            return named
        }
        return bestCamera(for: centre, photos: gap.photos, runs: gap.runs, among: cameras)
    }

    /// As the Studio's `uprightTurn`: how far to turn a phone's frame, clockwise, so it shows as it was held.
    static func uprightTurn(_ camera: PreviewData.Camera) -> Int {
        guard camera.upright != true, let q = camera.orientation else { return 0 }
        let xUp = 2 * (q.x * q.z - q.w * q.y), yUp = 2 * (q.y * q.z + q.w * q.x)
        if abs(yUp) >= abs(xUp) { return yUp < 0 ? 0 : 180 }
        return xUp > 0 ? 270 : 90
    }

    /// A point of a picture turned clockwise by 0, 90, 180 or 270 degrees; `size` is the picture's before.
    static func turned(_ p: CGPoint, in size: CGSize, by degrees: Int) -> (CGPoint, CGSize) {
        switch ((degrees % 360) + 360) % 360 {
        case 90: return (CGPoint(x: size.height - p.y, y: p.x), CGSize(width: size.height, height: size.width))
        case 180: return (CGPoint(x: size.width - p.x, y: size.height - p.y), size)
        case 270: return (CGPoint(x: p.y, y: size.width - p.x), CGSize(width: size.height, height: size.width))
        default: return (p, size)
        }
    }

    /// A gap's place fits this ARKit world only when every run that saw it was begun in it: the Studio puts
    /// each run's photographs at that run's own device poses, so positions from an earlier launch do not fit.
    static func isInRoom(_ gap: GapItem, runsOfThisWorld: Set<String>) -> Bool {
        gap.centre != nil && !gap.runs.isEmpty && runsOfThisWorld.isSuperset(of: gap.runs)
    }

    /// The gap's place on its photograph as shown, `shown` being the picture's size on screen; nil when the
    /// picture does not hold it.
    static func outline(centre: SIMD3<Double>, radius: Double, camera: PreviewData.Camera, shown: CGSize) -> CGRect? {
        guard let k = camera.intrinsics, let seen = project(centre, radius: radius, into: camera) else { return nil }
        let degrees = camera.upright == true ? camera.turn ?? 0 : uprightTurn(camera)
        let (p, size) = turned(seen.pixel, in: CGSize(width: k.width, height: k.height), by: degrees)
        guard p.x >= 0, p.x <= size.width, p.y >= 0, p.y <= size.height else { return nil }
        let scale = shown.width / size.width
        let r = min(max(16, seen.radius * scale), min(shown.width, shown.height) / 2)
        return CGRect(x: p.x * scale - r, y: p.y * scale - r, width: 2 * r, height: 2 * r)
            .intersection(CGRect(origin: .zero, size: shown))
    }

    /// The box around an outline in the room, never thinner than the frame's arms.
    static func extent(_ points: [SIMD3<Float>]) -> (centre: SIMD3<Float>, size: SIMD3<Float>) {
        guard var low = points.first else { return (.zero, SIMD3(repeating: 0.12)) }
        var high = low
        for p in points { low = simd_min(low, p); high = simd_max(high, p) }
        return ((low + high) / 2, simd_max(high - low, SIMD3(repeating: 0.12)))
    }

    /// An outline on its photograph as shown; nil when any of it is behind the camera or none is in the picture.
    static func outlinePoints(_ outline: [SIMD3<Double>], camera: PreviewData.Camera, shown: CGSize) -> [CGPoint]? {
        guard outline.count > 1, let k = camera.intrinsics else { return nil }
        let degrees = camera.upright == true ? camera.turn ?? 0 : uprightTurn(camera)
        let pixels = CGSize(width: k.width, height: k.height)
        var out: [CGPoint] = [], inside = false
        for point in outline {
            guard let seen = project(point, radius: 0, into: camera) else { return nil }
            let (p, size) = turned(seen.pixel, in: pixels, by: degrees)
            if p.x >= 0, p.x <= size.width, p.y >= 0, p.y <= size.height { inside = true }
            out.append(CGPoint(x: p.x * shown.width / size.width, y: p.y * shown.height / size.height))
        }
        return inside ? out : nil
    }

    /// The first viewpoint nothing stands in front of; the first when all are blocked.
    static func viewpoint(count: Int, blocked: (Int) -> Bool) -> Int? {
        guard count > 0 else { return nil }
        return (0..<count).first { !blocked($0) } ?? 0
    }

    /// The ring under a viewpoint, on the floor, and what to face from it, in ARKit's world.
    static func stand(at view: GapItem.Viewpoint, floor: Float?) -> (place: SIMD3<Float>, aim: SIMD3<Float>)? {
        guard let p = GapItem.arkit(fromStudio: [view.position.x, view.position.y, view.position.z]),
              let aim = GapItem.arkit(fromStudio: [view.lookAt.x, view.lookAt.y, view.lookAt.z]) else { return nil }
        return (SIMD3(p.x, floor ?? p.y - holding, p.z), aim)
    }

    static let standDistance: ClosedRange<Float> = 0.8...1.8
    static let standReach: Float = 0.6
    static let usableDistance: ClosedRange<Float> = 0.5...3
    static let usableAngle: Float = 30
    static let holding: Float = 1.4

    static func bracketSide(radius: Float) -> Float { min(max(radius * 2, 0.2), 1.2) }

    /// Thicker farther off, so the frame still reads; bounded, so it never fills the view near by.
    static func lineThickness(distance: Float) -> Float { 0.007 * min(max(distance, 0.8), 3.5) }

    /// The most of the view the frame may span, in radians.
    static let frameSpan: Float = 0.45

    static func frameScale(side: Float, distance: Float) -> Float { min(1, max(0.2, frameSpan * distance / side)) }

    /// A label standing on a point, kept wholly between `top` and `bottom` and inside the sides.
    static func labelAbove(_ anchor: CGPoint, label: CGSize, width: CGFloat, top: CGFloat, bottom: CGFloat) -> CGPoint {
        let x = min(max(anchor.x, label.width / 2 + 8), max(label.width / 2 + 8, width - label.width / 2 - 8))
        let y = min(max(anchor.y - label.height / 2, top + label.height / 2), max(top + label.height / 2, bottom - label.height / 2))
        return CGPoint(x: x, y: y)
    }

    static let trailSpacing: Float = 0.32

    static func trailSteps(length: Float) -> Int {
        max(0, min(12, Int((length - MarkerArt.standRadius - 0.2) / trailSpacing)))
    }

    /// 0 to 1, how far the phone is into position: 1 exactly when `usable`.
    static func readiness(phone: SIMD3<Float>, forward: SIMD3<Float>, gap: SIMD3<Float>, stand: SIMD3<Float>) -> Double {
        if usable(phone: phone, forward: forward, gap: gap, stand: stand) { return 1 }
        let away = simd_length(SIMD2(phone.x - stand.x, phone.z - stand.z))
        let near = Double(max(0, min(1, 1 - (away - standReach) / 2.5)))
        let to = simd_normalize(gap - phone)
        let angle = acos(max(-1, min(1, simd_dot(simd_normalize(forward), to)))) * 180 / .pi
        let facing = Double(max(0, min(1, 1 - (angle - usableAngle) / 120)))
        return min(0.95, 0.65 * near + 0.35 * facing)
    }

    /// Where to stand, on the floor, in ARKit's y-up world: toward where the gap was seen from, a step to
    /// the side of it, at a distance depth works at. Nil when that was straight above or below.
    static func stand(gap: SIMD3<Float>, seenFrom: SIMD3<Float>, floor: Float?) -> SIMD3<Float>? {
        let flat = SIMD2(seenFrom.x - gap.x, seenFrom.z - gap.z)
        let length = simd_length(flat)
        guard length > 0.1 else { return nil }
        let a: Float = 20 * .pi / 180
        let d = flat / length
        let side = SIMD2(d.x * cos(a) - d.y * sin(a), d.x * sin(a) + d.y * cos(a))
        let away = min(max(length, standDistance.lowerBound), standDistance.upperBound)
        return SIMD3(gap.x + side.x * away, floor ?? seenFrom.y - holding, gap.z + side.y * away)
    }

    /// At a distance depth works at and looking at the gap, wherever that is.
    static func facing(phone: SIMD3<Float>, forward: SIMD3<Float>, gap: SIMD3<Float>) -> Bool {
        let to = gap - phone
        let distance = simd_length(to)
        guard usableDistance.contains(distance), simd_length(forward) > 0 else { return false }
        return acos(max(-1, min(1, simd_dot(simd_normalize(forward), to / distance)))) * 180 / .pi <= usableAngle
    }

    /// Near the standing place, at a distance depth works at, and looking at the gap.
    static func usable(phone: SIMD3<Float>, forward: SIMD3<Float>, gap: SIMD3<Float>, stand: SIMD3<Float>) -> Bool {
        let to = gap - phone
        let distance = simd_length(to)
        guard usableDistance.contains(distance), simd_length(forward) > 0 else { return false }
        let cosine = simd_dot(simd_normalize(forward), to / distance)
        let angle = acos(max(-1, min(1, cosine))) * 180 / .pi
        return angle <= usableAngle && simd_length(SIMD2(phone.x - stand.x, phone.z - stand.z)) <= standReach
    }

    /// The point on the screen's edge toward something out of view, and the way it points. A point behind the
    /// phone projects mirrored.
    static func edge(toward projected: CGPoint, behind: Bool, in size: CGSize, inset: CGSize) -> (point: CGPoint, angle: CGFloat) {
        var dx = projected.x - size.width / 2, dy = projected.y - size.height / 2
        if behind { dx = -dx; dy = -dy }
        if abs(dx) < 1 && abs(dy) < 1 { dx = 1 }
        let a = atan2(dy, dx)
        let k = min((size.width / 2 - inset.width) / max(1e-3, abs(cos(a))),
                    (size.height / 2 - inset.height) / max(1e-3, abs(sin(a))))
        return (CGPoint(x: size.width / 2 + cos(a) * k, y: size.height / 2 + sin(a) * k), a)
    }

    /// Where an arrow's label goes: inboard of the arrow, on its side, and always wholly on the screen.
    static func labelCentre(arrow: CGPoint, angle: CGFloat, label: CGSize, in size: CGSize, margin: CGFloat = 8) -> CGPoint {
        let dx = cos(angle), dy = sin(angle)
        // Far enough in that the label's own half stands clear of the arrow.
        let reach = 24 + abs(dx) * label.width / 2 + abs(dy) * label.height / 2
        func keep(_ v: CGFloat, _ half: CGFloat, _ most: CGFloat) -> CGFloat {
            min(max(v, half + margin), max(half + margin, most - half - margin))
        }
        return CGPoint(x: keep(arrow.x - dx * reach, label.width / 2, size.width),
                       y: keep(arrow.y - dy * reach, label.height / 2, size.height))
    }
}

/// The room seen from above, fitted into a box: the Studio's x to the right, its y up.
struct TopDownMap {
    let scale: CGFloat
    private let low: CGPoint
    private let origin: CGPoint

    init?(points: [CGPoint], size: CGSize, padding: CGFloat = 18) {
        guard let first = points.first else { return nil }
        var low = first, high = first
        for p in points {
            low = CGPoint(x: min(low.x, p.x), y: min(low.y, p.y))
            high = CGPoint(x: max(high.x, p.x), y: max(high.y, p.y))
        }
        // At least a metre across, so one photograph is not blown up to the whole box.
        let w = max(1, high.x - low.x), h = max(1, high.y - low.y)
        scale = min((size.width - 2 * padding) / w, (size.height - 2 * padding) / h)
        self.low = CGPoint(x: (low.x + high.x) / 2, y: (low.y + high.y) / 2)
        origin = CGPoint(x: size.width / 2, y: size.height / 2)
    }

    func place(_ p: CGPoint) -> CGPoint {
        CGPoint(x: origin.x + (p.x - low.x) * scale, y: origin.y - (p.y - low.y) * scale)
    }

    /// The model's points from above, thinned; a few strays far out do not set the map's size.
    static func footprint(_ xyz: [Double], most: Int = 1500) -> [CGPoint] {
        let count = xyz.count / 3
        guard count > 0 else { return [] }
        let step = max(1, count / most)
        let points = stride(from: 0, to: count, by: step).map { CGPoint(x: xyz[$0 * 3], y: xyz[$0 * 3 + 1]) }
        guard points.count > 20 else { return points }
        let xs = points.map(\.x).sorted(), ys = points.map(\.y).sorted()
        let cut = points.count / 50
        let x = xs[cut]...xs[points.count - 1 - cut], y = ys[cut]...ys[points.count - 1 - cut]
        return points.filter { x.contains($0.x) && y.contains($0.y) }
    }
}

/// A level surface ARKit has found: its transform and its outline in its own x and z.
struct FloorPlane {
    let transform: simd_float4x4
    let boundary: [SIMD3<Float>]
    let isFloor: Bool
    let isUnclassified: Bool

    /// How far under the phone a floor the person can walk to lies: lower is past an edge.
    static let under: ClosedRange<Float> = 0.8...1.9

    /// The floor's height at this spot, when it reaches it and is the floor the person stands on.
    func height(at spot: SIMD3<Float>, phoneY: Float) -> Float? {
        let y = transform.columns.3.y
        guard isFloor || (isUnclassified && phoneY - y >= 1), Self.under.contains(phoneY - y) else { return nil }
        return reach(SIMD2(spot.x, spot.z))
    }

    /// Its height when its outline holds the spot.
    func reach(_ spot: SIMD2<Float>) -> Float? {
        let y = transform.columns.3.y
        let local = transform.inverse * SIMD4(spot.x, y, spot.y, 1)
        var inside = false
        for (i, a) in boundary.enumerated() {
            let b = boundary[(i + 1) % boundary.count]
            if (a.z > local.z) != (b.z > local.z), local.x < (b.x - a.x) * (local.z - a.z) / (b.z - a.z) + a.x {
                inside.toggle()
            }
        }
        return inside ? y : nil
    }
}

/// Where to stand and what to face: the Studio's viewpoint. Only for a Studio that sends no list at all does
/// the phone work one out, and then only on floor it has both detected and scanned.
enum StandingPlace {
    static func of(gap: GapItem, viewpoint: Int?, floor: Float?, seenFrom: SIMD3<Float>?, phoneY: Float,
                   planes: [FloorPlane], scanned: (SIMD3<Float>) -> Bool) -> (place: SIMD3<Float>, aim: SIMD3<Float>)? {
        if gap.sendsViewpoints {
            guard let viewpoint, gap.viewpoints.indices.contains(viewpoint) else { return nil }
            return GapGeometry.stand(at: gap.viewpoints[viewpoint], floor: floor)
        }
        guard let centre = gap.centre, let seenFrom,
              var spot = GapGeometry.stand(gap: centre, seenFrom: seenFrom, floor: floor),
              let y = planes.lazy.compactMap({ $0.height(at: spot, phoneY: phoneY) }).first else { return nil }
        spot.y = y
        guard scanned(spot) else { return nil }
        return (spot, centre)
    }
}

/// Whether the straight line from under the phone to the ring is floor all the way.
enum FloorPath {
    static func clear(from start: SIMD2<Float>, to end: SIMD3<Float>, phoneY: Float,
                      floors: (SIMD2<Float>) -> [Float]) -> Bool {
        let target = SIMD2(end.x, end.z)
        let samples = max(1, Int((simd_distance(start, target) / spacing).rounded(.up)))
        // Under the phone it must be the floor the person stands on.
        guard var last = floors(start).filter({ FloorPlane.under.contains(phoneY - $0) }).max() else { return false }
        for i in 1...samples {
            let at = start + (target - start) * (Float(i) / Float(samples))
            guard let next = floors(at).min(by: { abs($0 - last) < abs($1 - last) }), abs(next - last) <= step
            else { return false }
            last = next
        }
        return abs(end.y - last) <= step
    }

    static let spacing: Float = 0.25
    static let step: Float = 0.3

    /// The floors ARKit has detected that reach this spot; an unclassified surface does not count.
    static func heights(at spot: SIMD2<Float>, planes: [FloorPlane]) -> [Float] {
        planes.compactMap { $0.isFloor ? $0.reach(spot) : nil }
    }
}
