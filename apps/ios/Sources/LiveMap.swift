import SwiftUI

/// Where the small map may stand on the capture screen: between the NEXT strip and the aim box, so it covers
/// neither them nor the shutter. Coordinates are the screen's safe area, whose middle the aim box is in.
enum MiniMapLayout {
    static let inset: CGFloat = 104
    static let smallest: CGFloat = 64
    static let smallestExpanded: CGFloat = 130
    /// How far above the middle the aim box begins.
    static let aimAbove: CGFloat = 40

    /// Nil when there is no room for even the corner inset (a long NEXT text open on a small screen).
    static func frame(screen: CGSize, stripBottom: CGFloat, expanded: Bool) -> CGRect? {
        let top = stripBottom + 8
        let room = screen.height / 2 - aimAbove - 8 - top
        if expanded, room >= smallestExpanded {
            return CGRect(x: 12, y: top, width: screen.width - 24, height: min(room, 320))
        }
        let side = min(inset, room)
        guard side >= smallest else { return nil }
        return CGRect(x: screen.width - 12 - side, y: top, width: side, height: side)
    }
}

/// What the small map shows, in the Studio's plan: x right, y up.
struct LiveMapContent: Equatable {
    var footprint: [CGPoint] = []
    var earlier: [[CGPoint]] = []
    var track: [CGPoint] = []
    var gaps: [Mark] = []
    var you: Standing?

    struct Mark: Equatable {
        let id: String
        let number: Int
        let at: CGPoint
        let target: Bool
        let closed: Bool
        /// The gap's boundary from above.
        var outline: [CGPoint] = []
    }

    /// The gaps the guide holds that have a place in this room, the target marked: the same state the NEXT
    /// strip and the pin read.
    static func marks(_ gaps: [GapItem], target: String?, closed: Bool, inRoom: (GapItem) -> Bool) -> [Mark] {
        gaps.filter(inRoom).enumerated().compactMap { n, g in
            g.studioCentre.map {
                Mark(id: g.id, number: n + 1, at: CGPoint(x: $0.x, y: $0.y), target: g.id == target,
                     closed: closed && g.id == target, outline: g.outline.map { CGPoint(x: $0.x, y: $0.y) })
            }
        }
    }

    /// A point turned about `centre` so that `heading` points up the map.
    static func turned(_ p: CGPoint, about centre: CGPoint, heading: CGVector) -> CGPoint {
        let a = .pi / 2 - atan2(heading.dy, heading.dx)
        let dx = p.x - centre.x, dy = p.y - centre.y
        return CGPoint(x: centre.x + dx * cos(a) - dy * sin(a), y: centre.y + dx * sin(a) + dy * cos(a))
    }

    func headingUp() -> LiveMapContent {
        guard let you else { return self }
        func turn(_ p: CGPoint) -> CGPoint { Self.turned(p, about: you.at, heading: you.heading) }
        var out = self
        out.footprint = footprint.map(turn)
        out.earlier = earlier.map { $0.map(turn) }
        out.track = track.map(turn)
        out.gaps = gaps.map {
            Mark(id: $0.id, number: $0.number, at: turn($0.at), target: $0.target, closed: $0.closed,
                 outline: $0.outline.map(turn))
        }
        out.you = Standing(at: you.at, heading: CGVector(dx: 0, dy: 1))
        return out
    }

    func draw(_ gc: GraphicsContext, size: CGSize, numbered: Bool) {
        let all = footprint + track + earlier.flatMap { $0 } + gaps.map(\.at) + (you.map { [$0.at] } ?? [])
        guard let map = TopDownMap(points: all, size: size, padding: numbered ? 20 : 10) else { return }
        for p in footprint {
            let at = map.place(p)
            gc.fill(Path(ellipseIn: CGRect(x: at.x - 1, y: at.y - 1, width: 2, height: 2)), with: .color(Ink.dim.opacity(0.45)))
        }
        for (path, strength) in earlier.map({ ($0, 0.3) }) + [(track, 1.0)] {
            var line = Path()
            for (i, p) in path.enumerated() {
                let at = map.place(p)
                if i == 0 { line.move(to: at) } else { line.addLine(to: at) }
                gc.fill(Path(ellipseIn: CGRect(x: at.x - 2, y: at.y - 2, width: 4, height: 4)),
                        with: .color(Ink.accent.opacity(strength)))
            }
            gc.stroke(line, with: .color(Ink.accent.opacity(0.6 * strength)), lineWidth: 1.5)
        }
        let radius: CGFloat = numbered ? 10 : 4
        for mark in gaps {
            if mark.outline.count > 1 {
                var edge = Path()
                edge.addLines(mark.outline.map(map.place))
                gc.stroke(edge, with: .color(mark.closed ? Ink.truth : Ink.warn.opacity(mark.target ? 1 : 0.5)), lineWidth: 2)
            }
            let at = map.place(mark.at)
            let dot = Path(ellipseIn: CGRect(x: at.x - radius, y: at.y - radius, width: 2 * radius, height: 2 * radius))
            gc.fill(dot, with: .color(mark.closed ? Ink.truth : Ink.warn.opacity(mark.target ? 1 : 0.6)))
            if mark.target {
                let halo = dot.boundingRect.insetBy(dx: -3.5, dy: -3.5)
                gc.stroke(Path(ellipseIn: halo), with: .color(.white), lineWidth: 2)
            }
            if numbered {
                gc.draw(Text(mark.closed ? "✓" : "\(mark.number)").font(.system(size: 11, weight: .bold, design: .monospaced))
                    .foregroundColor(Ink.onAccent), at: at)
            }
        }
        guard let you else { return }
        let at = map.place(you.at)
        let a = atan2(-you.heading.dy, you.heading.dx)
        var cone = Path()
        cone.move(to: at)
        cone.addArc(center: at, radius: numbered ? 30 : 16, startAngle: .radians(a - 0.5), endAngle: .radians(a + 0.5),
                    clockwise: false)
        cone.closeSubpath()
        gc.fill(cone, with: .color(Ink.truth.opacity(0.35)))
        let r: CGFloat = numbered ? 6 : 4
        let dot = Path(ellipseIn: CGRect(x: at.x - r, y: at.y - r, width: 2 * r, height: 2 * r))
        gc.fill(dot, with: .color(Ink.truth))
        gc.stroke(dot, with: .color(.white), lineWidth: 1.5)
    }
}

/// The map over the camera: a corner inset, or wide under the NEXT strip; redrawn ten times a second.
struct LiveMapView: View {
    let content: () -> LiveMapContent
    let large: Bool
    let tap: () -> Void
    @Binding var headingUp: Bool

    static let interval = 0.1

    var body: some View {
        TimelineView(.periodic(from: .now, by: Self.interval)) { _ in
            let now = content()
            let shown = headingUp ? now.headingUp() : now
            Canvas { gc, size in shown.draw(gc, size: size, numbered: large) }
        }
        .background(.black.opacity(0.62), in: RoundedRectangle(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).stroke(.white.opacity(0.14)))
        .contentShape(RoundedRectangle(cornerRadius: 18))
        .onTapGesture(perform: tap)
        .accessibilityElement()
        .accessibilityLabel("Floor map")
        .accessibilityHint(large ? "Tap to shrink" : "Tap to enlarge")
        .accessibilityAddTraits(.isButton)
        .overlay(alignment: .topTrailing) {
            if large {
                Button { headingUp.toggle() } label: {
                    Image(systemName: headingUp ? "location.north.line.fill" : "safari")
                        .font(.footnote.weight(.bold)).foregroundStyle(.white)
                        .frame(width: 44, height: 44)
                }
                .accessibilityLabel(headingUp ? "Map follows your heading. Keep north up" : "North is up. Follow your heading")
            }
        }
    }
}
