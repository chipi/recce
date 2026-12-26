import SceneKit
import SwiftUI

/// The gap and the place to stand as objects in the AR scene. Each is drawn twice: once tested against the
/// depth the room's mesh wrote, and once faintly over everything, so a hidden part fades and does not vanish.
enum MarkerArt {
    static let warn = UIColor(Ink.warn)
    static let truth = UIColor(Ink.truth)
    static let hiddenOpacity: CGFloat = 0.22

    static func material(_ colour: UIColor, opacity: CGFloat = 1) -> SCNMaterial {
        let m = SCNMaterial()
        m.lightingModel = .constant
        m.diffuse.contents = colour
        m.transparency = opacity
        m.isDoubleSided = true
        m.blendMode = .alpha
        m.writesToDepthBuffer = false
        return m
    }

    private static func node(_ geometry: SCNGeometry, _ material: SCNMaterial) -> SCNNode {
        geometry.materials = [material]
        return SCNNode(geometry: geometry)
    }

    static func layered(_ content: SCNNode) -> SCNNode {
        let hidden = content.clone()
        hidden.enumerateHierarchy { n, _ in
            n.renderingOrder = 10
            guard let g = n.geometry?.copy() as? SCNGeometry else { return }
            g.materials = g.materials.map { m in
                let copy = m.copy() as! SCNMaterial
                copy.readsFromDepthBuffer = false
                copy.transparency = m.transparency * hiddenOpacity
                return copy
            }
            n.geometry = g
        }
        content.enumerateHierarchy { n, _ in n.renderingOrder = 20 }
        hidden.name = "hidden"
        content.name = "seen"
        let both = SCNNode()
        both.addChildNode(hidden)
        both.addChildNode(content)
        return both
    }

    /// Corner brackets of a cube around the missing part, with a soft core that breathes.
    /// Corner brackets of a box of `size`.
    static func corners(size: SIMD3<Float>, thickness: Float, colour: UIColor) -> SCNNode {
        let out = SCNNode()
        let half = size / 2, metal = material(colour)
        for x in [-half.x, half.x] {
            for y in [-half.y, half.y] {
                for z in [-half.z, half.z] {
                    for axis in 0..<3 {
                        let arm = size[axis] * 0.28
                        var bar = SIMD3<Float>(repeating: thickness)
                        bar[axis] = arm
                        let box = SCNBox(width: CGFloat(bar.x), height: CGFloat(bar.y), length: CGFloat(bar.z),
                                         chamferRadius: CGFloat(thickness / 2))
                        let n = node(box, metal)
                        var p = SIMD3<Float>(x, y, z)
                        p[axis] -= (p[axis] > 0 ? 1 : -1) * arm / 2
                        n.simdPosition = p
                        out.addChildNode(n)
                    }
                }
            }
        }
        return out
    }

    /// A glowing line along the real boundary, the points taken from the pin's place; a loop is filled softly.
    static func boundary(_ points: [SIMD3<Float>], closes: Bool, thickness: Float, colour: UIColor,
                         pulses: Bool) -> SCNNode {
        let out = SCNNode()
        // Named below the root: a layered copy renames the root.
        let lines = SCNNode()
        lines.name = "outline"
        out.addChildNode(lines)
        var ends = points
        if closes, let first = points.first { ends.append(first) }
        for (a, b) in zip(ends, ends.dropFirst()) where simd_distance(a, b) > 0.001 {
            lines.addChildNode(line(from: a, to: b, thickness: thickness, colour: colour))
            let halo = line(from: a, to: b, thickness: thickness * 3.5, colour: colour)
            halo.opacity = 0.22
            lines.addChildNode(halo)
        }
        if closes, points.count > 2 {
            let middle = points.reduce(SIMD3<Float>.zero, +) / Float(points.count)
            let corners = [middle] + points
            let indices: [Int32] = (0..<points.count).flatMap { i -> [Int32] in
                [0, Int32(i + 1), Int32((i + 1) % points.count + 1)]
            }
            let fan = SCNGeometry(sources: [SCNGeometrySource(vertices: corners.map { SCNVector3($0.x, $0.y, $0.z) })],
                                  elements: [SCNGeometryElement(indices: indices, primitiveType: .triangles)])
            let fill = node(fan, material(colour, opacity: 0.16))
            fill.name = "fill"
            if pulses {
                fill.runAction(.repeatForever(.sequence([.fadeOpacity(to: 0.45, duration: 0.9),
                                                         .fadeOpacity(to: 1, duration: 0.9)])))
            }
            out.addChildNode(fill)
        }
        return out
    }

    static func bracket(side: Float, thickness: Float, colour: UIColor, pulses: Bool) -> SCNNode {
        let out = corners(size: SIMD3(repeating: side), thickness: thickness, colour: colour)
        let core = glow(radius: side * 0.6, colour: colour)
        core.name = "core"
        if pulses {
            let breathe = SCNAction.sequence([.fadeOpacity(to: 0.35, duration: 0.9), .fadeOpacity(to: 1, duration: 0.9)])
            core.runAction(.repeatForever(breathe))
        }
        out.addChildNode(core)
        return out
    }

    /// A soft light in the middle of the frame, brightest at its centre.
    static func glow(radius: Float, colour: UIColor) -> SCNNode {
        let n = node(SCNPlane(width: CGFloat(radius * 2), height: CGFloat(radius * 2)), material(colour))
        n.geometry?.firstMaterial?.diffuse.contents = radial(colour.withAlphaComponent(0.5))
        let face = SCNBillboardConstraint()
        face.freeAxes = .all
        n.constraints = [face]
        return n
    }

    private static func radial(_ centre: UIColor) -> UIImage {
        UIGraphicsImageRenderer(size: CGSize(width: 128, height: 128)).image { ctx in
            let colours = [centre.cgColor, centre.withAlphaComponent(0).cgColor] as CFArray
            guard let gradient = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: colours, locations: [0, 1])
            else { return }
            ctx.cgContext.drawRadialGradient(gradient, startCenter: CGPoint(x: 64, y: 64), startRadius: 0,
                                             endCenter: CGPoint(x: 64, y: 64), endRadius: 64, options: [])
        }
    }

    static func line(from a: SIMD3<Float>, to b: SIMD3<Float>, thickness: Float, colour: UIColor) -> SCNNode {
        let length = simd_distance(a, b)
        let n = node(SCNCylinder(radius: CGFloat(thickness / 2), height: CGFloat(length)), material(colour, opacity: 0.85))
        n.simdPosition = (a + b) / 2
        if length > 0.001 { n.simdOrientation = simd_quatf(from: SIMD3(0, 1, 0), to: simd_normalize(b - a)) }
        return n
    }

    /// A soft dark disc, so a ring or a pin reads as standing on the floor.
    static func shadow(radius: Float) -> SCNNode {
        let n = node(SCNPlane(width: CGFloat(radius * 2), height: CGFloat(radius * 2)), material(.black))
        n.geometry?.firstMaterial?.diffuse.contents = radial(UIColor.black.withAlphaComponent(0.55))
        n.eulerAngles.x = -.pi / 2
        return n
    }

    /// A flat shape drawn in metres (x right, y forward) laid on the floor, forward being -z.
    private static func flat(_ path: UIBezierPath, colour: UIColor, opacity: CGFloat) -> SCNNode {
        path.flatness = 0.002
        let n = node(SCNShape(path: path, extrusionDepth: 0.004), material(colour, opacity: opacity))
        n.eulerAngles.x = -.pi / 2
        return n
    }

    private static func arc(radius: CGFloat, width: CGFloat, from: CGFloat, to: CGFloat) -> UIBezierPath {
        let p = UIBezierPath(arcCenter: .zero, radius: radius, startAngle: from, endAngle: to, clockwise: true)
        p.addArc(withCenter: .zero, radius: radius - width, startAngle: to, endAngle: from, clockwise: false)
        p.close()
        return p
    }

    static let standRadius: Float = 0.28

    /// The ring to stand in, filling clockwise as the phone gets there, with a wedge toward where to face and
    /// two footprints. `toward` is flat, from the ring to the gap.
    static func stand(progress: Double, toward: SIMD2<Float>, inPosition: Bool) -> SCNNode {
        let colour = inPosition ? truth : warn
        let r = CGFloat(standRadius)
        let out = SCNNode()
        out.addChildNode(shadow(radius: standRadius * 1.6))
        let base = flat(arc(radius: r, width: 0.012, from: 0, to: 2 * .pi - 0.001), colour: colour, opacity: 0.45)
        out.addChildNode(base)
        if progress > 0.01 {
            let fill = flat(arc(radius: r + 0.012, width: 0.04, from: .pi / 2,
                                to: .pi / 2 - 2 * .pi * CGFloat(min(progress, 0.999))), colour: colour, opacity: 1)
            // Clockwise as seen from above: the arc's angles run the other way from the path's.
            fill.name = "fill"
            out.addChildNode(fill)
        }
        let turned = SCNNode()
        turned.name = "wedge"
        turned.eulerAngles.y = atan2(-toward.x, -toward.y)
        let wedge = UIBezierPath()
        wedge.move(to: CGPoint(x: -0.09, y: r + 0.05))
        wedge.addLine(to: CGPoint(x: 0, y: r + 0.19))
        wedge.addLine(to: CGPoint(x: 0.09, y: r + 0.05))
        wedge.addLine(to: CGPoint(x: 0, y: r + 0.09))
        wedge.close()
        turned.addChildNode(flat(wedge, colour: colour, opacity: 1))
        for side in [CGFloat(-0.07), 0.07] {
            let sole = UIBezierPath(ovalIn: CGRect(x: side - 0.04, y: -0.03, width: 0.08, height: 0.14))
            let heel = UIBezierPath(ovalIn: CGRect(x: side - 0.032, y: -0.11, width: 0.064, height: 0.065))
            turned.addChildNode(flat(sole, colour: colour, opacity: inPosition ? 0.9 : 0.55))
            turned.addChildNode(flat(heel, colour: colour, opacity: inPosition ? 0.9 : 0.55))
        }
        out.addChildNode(turned)
        return out
    }

    /// Small chevrons on the floor from where the person is toward the ring.
    static func trail(from: SIMD3<Float>, to: SIMD3<Float>) -> SCNNode {
        let out = SCNNode()
        let flatWay = SIMD2(to.x - from.x, to.z - from.z)
        let length = simd_length(flatWay)
        let count = GapGeometry.trailSteps(length: length)
        guard count > 0 else { return out }
        let way = flatWay / length
        for i in 1...count {
            let d = Float(i) * GapGeometry.trailSpacing
            let p = UIBezierPath()
            p.move(to: CGPoint(x: -0.07, y: -0.03)); p.addLine(to: CGPoint(x: 0, y: 0.05))
            p.addLine(to: CGPoint(x: 0.07, y: -0.03)); p.addLine(to: CGPoint(x: 0.045, y: -0.045))
            p.addLine(to: CGPoint(x: 0, y: 0.008)); p.addLine(to: CGPoint(x: -0.045, y: -0.045))
            p.close()
            let holder = SCNNode()
            holder.addChildNode(flat(p, colour: warn, opacity: CGFloat(0.35 + 0.5 * Float(i) / Float(count))))
            holder.simdPosition = SIMD3(from.x + way.x * d, to.y, from.z + way.y * d)
            holder.eulerAngles.y = atan2(-way.x, -way.y)
            out.addChildNode(holder)
        }
        return out
    }

    static func check(side: Float) -> SCNNode {
        let size = CGSize(width: 128, height: 128)
        let image = UIGraphicsImageRenderer(size: size).image { _ in
            truth.setFill()
            UIBezierPath(ovalIn: CGRect(x: 8, y: 8, width: 112, height: 112)).fill()
            let tick = UIBezierPath()
            tick.move(to: CGPoint(x: 36, y: 66)); tick.addLine(to: CGPoint(x: 56, y: 86)); tick.addLine(to: CGPoint(x: 94, y: 44))
            tick.lineWidth = 12
            tick.lineCapStyle = .round
            tick.lineJoinStyle = .round
            UIColor(white: 0.05, alpha: 1).setStroke()
            tick.stroke()
        }
        let m = material(.white)
        m.diffuse.contents = image
        let n = node(SCNPlane(width: CGFloat(side), height: CGFloat(side)), m)
        let face = SCNBillboardConstraint()
        face.freeAxes = .all
        n.constraints = [face]
        return n
    }
}

/// Keeps the scene's markers in step with the one gap the guide shows.
@MainActor
final class GapMarkers: ObservableObject {
    /// The phone is where the gap asks it to be: the shutter echoes it.
    @Published private(set) var inPosition = false

    let root = SCNNode()
    private var pin = SCNNode()
    /// The frame and its leader, which turn green in position.
    private var frameNode = SCNNode()
    private var framed: Bool?
    /// The top of the leader, in the world: the screen hangs the label there, whole whatever the distance.
    private(set) var labelAnchor: SIMD3<Float>?
    private var stand = SCNNode()
    private var trail = SCNNode()
    private var shown: String?
    private var closing = false
    private var standDrawn = ""
    private var choice: (gap: String, index: Int, at: TimeInterval)?

    /// Which of the Studio's viewpoints to use, looked at again every two seconds: the mesh grows.
    func viewpoint(of gap: GapItem, now: TimeInterval, blocked: (Int) -> Bool) -> Int? {
        if let choice, choice.gap == gap.id, now - choice.at < 2, choice.index < gap.viewpoints.count {
            return choice.index
        }
        let found = GapGeometry.viewpoint(count: gap.viewpoints.count, blocked: blocked)
        choice = found.map { (gap.id, $0, now) }
        return found
    }
    private var trailDrawn = ""

    func holds(_ node: SCNNode) -> Bool {
        var at: SCNNode? = node
        while let n = at {
            if n === root { return true }
            at = n.parent
        }
        return false
    }

    func clear() {
        root.childNodes.forEach { $0.removeFromParentNode() }
        shown = nil
        closing = false
        framed = nil
        labelAnchor = nil
        standDrawn = ""
        trailDrawn = ""
        if inPosition { inPosition = false }
    }

    /// `camera` is the phone's pose; `place` is where to stand, on the floor, when it is known.
    func update(gap: GapItem?, closed: Bool, place: SIMD3<Float>?, aim: SIMD3<Float>? = nil,
                pathClear: Bool = false, camera: simd_float4x4, reduceMotion: Bool) {
        guard let gap, let centre = gap.centre else { return clear() }
        let phone = SIMD3<Float>(camera.columns.3.x, camera.columns.3.y, camera.columns.3.z)
        let distance = simd_distance(phone, centre)
        let side = GapGeometry.bracketSide(radius: gap.radius)
        if shown != gap.id {
            clear()
            shown = gap.id
            pin = SCNNode()
            pin.name = "pin"
            pin.simdPosition = centre
            frameNode = SCNNode()
            frameNode.name = "frame"
            pin.addChildNode(frameNode)
            stand = SCNNode()
            stand.name = "stand"
            trail = SCNNode()
            trail.name = "trail"
            for node in [pin, stand, trail] {
                root.addChildNode(node)
                if !reduceMotion {
                    node.opacity = 0
                    node.runAction(.fadeIn(duration: 0.45))
                }
            }
        }
        if closed {
            if !closing { resolve(side: side, reduceMotion: reduceMotion) }
            return
        }
        // Near by the cube shrinks, so it never fills the view; a real boundary stays where it is.
        let outline = gap.outlineInRoom
        let fit = outline.count > 1 ? 1 : GapGeometry.frameScale(side: side, distance: distance)
        let box = GapGeometry.extent(outline)
        let top = outline.count > 1 ? box.centre - centre + SIMD3(0, box.size.y / 2, 0) : SIMD3(0, side / 2, 0)
        labelAnchor = centre + top * fit + SIMD3(0, 0.16, 0)
        defer { draw(gap, side: side, fit: fit, distance: distance, reduceMotion: reduceMotion) }
        let forward = -SIMD3<Float>(camera.columns.2.x, camera.columns.2.y, camera.columns.2.z)
        guard let place else {
            // No safe place to name: in position is the gap seen well from wherever the person chose to be.
            let there = GapGeometry.facing(phone: phone, forward: forward, gap: centre)
            if there != inPosition {
                inPosition = there
                if there { UIImpactFeedbackGenerator(style: .medium).impactOccurred() }
            }
            stand.childNodes.forEach { $0.removeFromParentNode() }
            trail.childNodes.forEach { $0.removeFromParentNode() }
            standDrawn = ""
            trailDrawn = ""
            return
        }
        let faced = aim ?? centre
        let progress = GapGeometry.readiness(phone: phone, forward: forward, gap: faced, stand: place)
        let there = progress >= 1
        if there != inPosition {
            inPosition = there
            if there { UIImpactFeedbackGenerator(style: .medium).impactOccurred() }
        }
        // Redrawn only when what it shows has changed: the fill in twentieths.
        let drawn = "\(Int(progress * 20)) \(there) \(place)"
        if drawn != standDrawn {
            standDrawn = drawn
            stand.childNodes.forEach { $0.removeFromParentNode() }
            stand.simdPosition = place
            stand.addChildNode(MarkerArt.layered(MarkerArt.stand(
                progress: progress, toward: SIMD2(faced.x - place.x, faced.z - place.z), inPosition: there)))
        }
        // Built again only after a step of 10 cm: standing still costs nothing.
        let walked = "\(there) \(pathClear) \(Int(phone.x * 10)) \(Int(phone.z * 10)) \(place)"
        guard walked != trailDrawn else { return }
        trailDrawn = walked
        trail.childNodes.forEach { $0.removeFromParentNode() }
        // No path is the safe answer: it is never routed around anything.
        if !there, pathClear { trail.addChildNode(MarkerArt.layered(MarkerArt.trail(from: SIMD3(phone.x, place.y, phone.z), to: place))) }
    }

    private func draw(_ gap: GapItem, side: Float, fit: Float, distance: Float, reduceMotion: Bool) {
        if framed != inPosition {
            framed = inPosition
            let colour = inPosition ? MarkerArt.truth : MarkerArt.warn
            let thickness = GapGeometry.lineThickness(distance: distance)
            frameNode.childNodes.forEach { $0.removeFromParentNode() }
            let outline = gap.outlineInRoom
            var top = SIMD3<Float>(0, side / 2, 0)
            if outline.count > 1, let centre = gap.centre {
                let points = outline.map { $0 - centre }
                let box = GapGeometry.extent(points)
                frameNode.addChildNode(MarkerArt.layered(MarkerArt.boundary(
                    points, closes: gap.outlineCloses, thickness: thickness, colour: colour, pulses: !reduceMotion)))
                let corners = MarkerArt.corners(size: box.size, thickness: thickness, colour: colour)
                corners.simdPosition = box.centre
                frameNode.addChildNode(MarkerArt.layered(corners))
                top = box.centre + SIMD3(0, box.size.y / 2, 0)
            } else {
                frameNode.addChildNode(MarkerArt.layered(MarkerArt.bracket(side: side, thickness: thickness,
                                                                           colour: colour, pulses: !reduceMotion)))
            }
            frameNode.addChildNode(MarkerArt.layered(MarkerArt.line(
                from: top, to: top + SIMD3(0, 0.16, 0), thickness: thickness * 0.6, colour: colour)))
        }
        frameNode.simdScale = SIMD3(repeating: fit)
    }

    /// The brackets draw in and give way to a tick, which fades.
    private func resolve(side: Float, reduceMotion: Bool) {
        closing = true
        labelAnchor = nil
        if inPosition { inPosition = false }
        stand.removeFromParentNode()
        trail.removeFromParentNode()
        let tick = MarkerArt.check(side: max(0.16, side * 0.6))
        tick.name = "check"
        tick.renderingOrder = 30
        if reduceMotion {
            pin.childNodes.forEach { $0.removeFromParentNode() }
            pin.addChildNode(tick)
            return
        }
        pin.childNodes.forEach { child in
            child.runAction(.sequence([.group([.scale(to: 0.3, duration: 0.35), .fadeOut(duration: 0.35)]),
                                       .removeFromParentNode()]))
        }
        tick.scale = SCNVector3(0.3, 0.3, 0.3)
        tick.opacity = 0
        pin.addChildNode(tick)
        tick.runAction(.sequence([.wait(duration: 0.25), .group([.fadeIn(duration: 0.2), .scale(to: 1, duration: 0.25)]),
                                  .wait(duration: 0.6), .fadeOut(duration: 0.45)]))
    }
}
