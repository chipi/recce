import SwiftUI

enum ArrowWords {
    static let unseen = "Turn here · not shot"

    static func gap(_ gap: GapItem, distance: Float) -> String {
        "\(gap.short) · " + String(format: "%.1f m", distance)
    }
}

/// An arrow's label, beside it on the inboard side, whole at any text size.
struct ArrowLabelLayout: Layout {
    let arrow: CGPoint
    let angle: CGFloat

    static func widest(in width: CGFloat) -> CGFloat { min(240, width * 0.7) }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions()
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard let label = subviews.first else { return }
        let size = label.sizeThatFits(ProposedViewSize(width: Self.widest(in: bounds.width), height: nil))
        let c = GapGeometry.labelCentre(arrow: arrow, angle: angle, label: size, in: bounds.size)
        label.place(at: CGPoint(x: bounds.minX + c.x, y: bounds.minY + c.y), anchor: .center,
                    proposal: ProposedViewSize(size))
    }
}

/// Where the phone was when the capture ended, in the Studio's world: on the floor plan, the way it looked.
struct Standing: Equatable {
    let at: CGPoint
    let heading: CGVector

    /// From ARKit's y-up world to the Studio's z-up one, seen from above.
    init(at: CGPoint, heading: CGVector) {
        self.at = at
        self.heading = heading
    }

    init(position: SIMD3<Float>, forward: SIMD3<Float>) {
        at = CGPoint(x: CGFloat(position.x), y: CGFloat(-position.z))
        heading = CGVector(dx: CGFloat(forward.x), dy: CGFloat(-forward.z))
    }
}

/// The room from above: the model's points, where the phone walked, the gaps by number and where it is.
struct GapMap: View {
    let preview: PreviewData
    let gaps: [(number: Int, gap: GapItem)]
    let you: Standing?
    let selected: String?
    let pick: (String) -> Void

    var body: some View {
        GeometryReader { geo in
            let footprint = TopDownMap.footprint(preview.points?.xyz ?? [])
            let cameras = preview.cameras.filter { $0.centre != nil }
                .sorted { ($0.runId, $0.photoId) < ($1.runId, $1.photoId) }
            let walked = cameras.map { CGPoint(x: $0.centre!.x, y: $0.centre!.y) }
            let marks = gaps.compactMap { entry in
                entry.gap.studioCentre.map { (number: entry.number, id: entry.gap.id, at: CGPoint(x: $0.x, y: $0.y)) }
            }
            if let map = TopDownMap(points: footprint + walked + marks.map(\.at) + (you.map { [$0.at] } ?? []),
                                    size: geo.size) {
                ZStack {
                    Canvas { gc, _ in draw(gc, map: map, footprint: footprint, cameras: cameras) }
                        .accessibilityLabel("The room from above: \(cameras.count) photographs, \(marks.count) gaps")
                    ForEach(marks, id: \.id) { mark in
                        Button { pick(mark.id) } label: {
                            Text("\(mark.number)").font(.system(size: 12, weight: .bold, design: .monospaced))
                                .foregroundStyle(Ink.onAccent)
                                .frame(width: 24, height: 24).background(Ink.warn, in: Circle())
                                .overlay(Circle().stroke(.white, lineWidth: mark.id == selected ? 2.5 : 0))
                                .frame(width: 44, height: 44).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .position(map.place(mark.at))
                        .accessibilityLabel("Gap \(mark.number) on the map")
                        .accessibilityAddTraits(mark.id == selected ? .isSelected : [])
                    }
                }
            }
        }
        .frame(height: 300)
        .background(Ink.panel, in: RoundedRectangle(cornerRadius: 22))
    }

    private func draw(_ gc: GraphicsContext, map: TopDownMap, footprint: [CGPoint], cameras: [PreviewData.Camera]) {
        for p in footprint {
            let at = map.place(p)
            gc.fill(Path(ellipseIn: CGRect(x: at.x - 1, y: at.y - 1, width: 2, height: 2)),
                    with: .color(Ink.dim.opacity(0.5)))
        }
        for run in Set(cameras.map(\.runId)) {
            var path = Path()
            for (i, camera) in cameras.filter({ $0.runId == run }).enumerated() {
                let at = map.place(CGPoint(x: camera.centre!.x, y: camera.centre!.y))
                if i == 0 { path.move(to: at) } else { path.addLine(to: at) }
                gc.fill(Path(ellipseIn: CGRect(x: at.x - 2.5, y: at.y - 2.5, width: 5, height: 5)), with: .color(Ink.accent))
            }
            gc.stroke(path, with: .color(Ink.accent.opacity(0.6)), lineWidth: 2)
        }
        for entry in gaps where entry.gap.outline.count > 1 {
            var edge = Path()
            edge.addLines(entry.gap.outline.map { map.place(CGPoint(x: $0.x, y: $0.y)) })
            gc.stroke(edge, with: .color(Ink.warn), lineWidth: 2.5)
        }
        guard let you else { return }
        let at = map.place(you.at)
        // The screen's y runs down, the room's up.
        let a = atan2(-you.heading.dy, you.heading.dx)
        var cone = Path()
        cone.move(to: at)
        cone.addArc(center: at, radius: 36, startAngle: .radians(a - 0.5), endAngle: .radians(a + 0.5), clockwise: false)
        cone.closeSubpath()
        gc.fill(cone, with: .color(Ink.truth.opacity(0.3)))
        let dot = Path(ellipseIn: CGRect(x: at.x - 7, y: at.y - 7, width: 14, height: 14))
        gc.fill(dot, with: .color(Ink.truth))
        gc.stroke(dot, with: .color(.white), lineWidth: 2)
    }
}

/// The open gaps after a run: the floor map with the chosen gap's card under it, or the cards alone when the
/// Studio has placed no camera.
struct GapSection: View {
    let projectID: String
    let atEndOfRun: [GapItem]
    let you: Standing?
    @EnvironmentObject var app: AppState
    @State private var preview: PreviewData?
    /// The Studio's list now: matching goes on after a run ends.
    @State private var latest: [GapItem]?
    @State private var chosen: String?

    static let onMap = 6
    static let listed = 4

    /// The gaps with a place, numbered in list order: those the map shows.
    static func mapped(_ gaps: [GapItem]) -> [(number: Int, gap: GapItem)] {
        gaps.filter { $0.studioCentre != nil }.prefix(onMap).enumerated().map { (number: $0.offset + 1, gap: $0.element) }
    }

    var body: some View {
        let all = latest ?? atEndOfRun
        let marks = Self.mapped(all)
        VStack(alignment: .leading, spacing: 12) {
            Text("\(all.count) GAPS OPEN").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
            if let preview, preview.cameras.contains(where: { $0.centre != nil }), !marks.isEmpty {
                let shown = marks.first { $0.gap.id == chosen } ?? marks[0]
                GapMap(preview: preview, gaps: marks, you: you, selected: shown.gap.id) { chosen = $0 }
                legend(shown: marks.count, of: all.count)
                card(shown.number, shown.gap)
            } else {
                ForEach(Array(all.prefix(Self.listed).enumerated()), id: \.element.id) { card($0.offset + 1, $0.element) }
            }
        }
        .task { await load() }
    }

    private func legend(shown: Int, of total: Int) -> some View {
        var line = Text("")
        if you != nil { line = line + Text("● ").foregroundColor(Ink.truth) + Text("you, at End   ") }
        line = line + Text("● ").foregroundColor(Ink.accent) + Text("photos taken   ")
            + Text("● ").foregroundColor(Ink.warn) + Text(shown < total ? "gaps (\(shown) of \(total) shown)" : "gaps")
        return line.font(.caption).foregroundStyle(Ink.dim)
    }

    private func load() async {
        guard let client = app.client else { return }
        if let got = try? await client.previewData(projectID: projectID) { preview = got }
        if let got = try? await client.gapList(projectID: projectID) { latest = got }
    }

    private func card(_ number: Int, _ g: GapItem) -> some View {
        GapCard(projectID: projectID, number: number, gap: g, preview: preview, you: you)
    }
}

/// One open gap with the photograph it was seen in and "Show me".
struct GapCard: View {
    let projectID: String
    let number: Int
    let gap: GapItem
    let preview: PreviewData?
    var you: Standing? = nil
    /// False while nothing can start: "Show me" is then dimmed.
    var canShow = true
    @EnvironmentObject var app: AppState

    var body: some View {
        let g = gap
        let away = you.flatMap { here in
            g.studioCentre.map { hypot($0.x - here.at.x, $0.y - here.at.y) }
        }
        let camera = preview.flatMap { GapGeometry.camera(for: g, among: $0.cameras) }
        GapCardText(number: number, gap: g, away: away) {
            if let camera, let centre = g.studioCentre {
                GapPicture(projectID: projectID, camera: camera, centre: centre, radius: Double(g.radius),
                           outline: g.outline, closes: g.outlineCloses)
                if let caption = g.caption(for: camera.photoId) {
                    Text(caption).font(.caption).foregroundStyle(Ink.dim)
                }
            }
        } action: {
            if g.studioCentre == nil {
                Text("Place not known.").font(.caption).foregroundStyle(Ink.dim)
            } else if projectID == app.project?.id {
                Button { Task { await app.startCapture(guided: true, gap: g.id) } } label: {
                    Label("Show me", systemImage: "scope").font(.footnote.weight(.semibold)).frame(minHeight: 44)
                }
                .disabled(!canShow)
            }
        }
    }
}

/// The project screen's "Next capture": the first few things to photograph, and where that comes from.
struct NextCapture: Equatable {
    static let few = 2

    let advice: [Advice.Item]
    let gaps: [GapItem]
    /// Everything there is to show, shown or not.
    let total: Int
    let cut: Bool
    let source: String

    /// Nil when there is nothing to say.
    init?(advice: Advice?, gaps: [GapItem], hasPass: Bool, lastAdded: Date?, all: Bool,
          timeZone: TimeZone = .current) {
        let items = advice?.items ?? []
        guard !items.isEmpty || !gaps.isEmpty else { return nil }
        self.advice = all ? items : Array(items.prefix(Self.few))
        self.gaps = all ? gaps : Array(gaps.prefix(Self.few))
        total = items.count + gaps.count
        cut = items.count > Self.few || gaps.count > Self.few
        // As the Studio's Live page: the advice and the gaps are the preview's, also beside a full pass.
        var from = hasPass ? "From the preview, not the full pass" : "From the preview"
        if gaps.isEmpty, advice?.photos == 0 {
            from = "From the full pass"
        } else if let lastAdded {
            from += " · photographs last added " + ProjectBlocks.words(lastAdded, "d MMM HH:mm", timeZone)
        }
        source = from
    }
}

/// A gap's card: its number and tag, what to do, how many photographs and from where, the picture, the
/// measured place and, quietly, why.
struct GapCardText<Picture: View, Action: View>: View {
    let number: Int
    let gap: GapItem
    var away: Double? = nil
    @ViewBuilder let picture: () -> Picture
    @ViewBuilder let action: () -> Action

    var body: some View {
        let lines = gap.lines
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\(number)").font(.footnote.monospaced().weight(.bold)).foregroundStyle(Ink.onAccent)
                    .padding(.horizontal, 7).padding(.vertical, 2).background(Ink.warn, in: Capsule())
                Text(gap.tag.uppercased()).font(.caption2.monospaced().weight(.semibold)).tracking(1.5)
                    .foregroundStyle(Ink.warn)
            }
            Text(lines.title).font(.headline)
            if let instruction = lines.instruction { Text(instruction).font(.subheadline) }
            picture()
            if let place = lines.place { Text(place).font(.caption).foregroundStyle(Ink.dim) }
            if let away { Text(String(format: "%.1f m from you", away)).font(.caption).foregroundStyle(Ink.dim) }
            if let why = lines.why { Text(why).font(.caption).foregroundStyle(Ink.dim) }
            action()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(Ink.panel, in: RoundedRectangle(cornerRadius: 18))
    }
}

/// The photograph that shows the gap's place, turned as it was held, with the place outlined on it.
struct GapPicture: View {
    let projectID: String
    let camera: PreviewData.Camera
    let centre: SIMD3<Double>
    let radius: Double
    var height: CGFloat = 220
    /// The gap's boundary in the Studio's world; the box around its sphere when there is none.
    var outline: [SIMD3<Double>] = []
    var closes = false
    @EnvironmentObject var app: AppState
    @State private var image: UIImage?

    var body: some View {
        Group {
            if let image {
                Image(uiImage: image).resizable().scaledToFit()
                    .overlay { GeometryReader { geo in outlined(in: geo.size) } }
                    .clipShape(RoundedRectangle(cornerRadius: 14))
            } else {
                RoundedRectangle(cornerRadius: 14).fill(Ink.faint).aspectRatio(4 / 3, contentMode: .fit)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: height)
        .accessibilityLabel("The nearest photograph, with the gap's place outlined")
        .task(id: "\(camera.runId)/\(camera.photoId)") { await load() }
    }

    /// The place bright, the rest of the picture dimmed.
    @ViewBuilder private func outlined(in size: CGSize) -> some View {
        if let points = GapGeometry.outlinePoints(outline, camera: camera, shown: size) {
            let edge = Path { p in
                p.addLines(points)
                if closes { p.closeSubpath() }
            }
            ZStack {
                if closes {
                    Path { p in
                        p.addRect(CGRect(origin: .zero, size: size))
                        p.addPath(edge)
                    }
                    .fill(.black.opacity(0.35), style: FillStyle(eoFill: true))
                }
                edge.stroke(.black.opacity(0.5), style: StrokeStyle(lineWidth: 6, lineCap: .round, lineJoin: .round))
                edge.stroke(Ink.warn, style: StrokeStyle(lineWidth: 3, lineCap: .round, lineJoin: .round))
            }
        } else if let place = GapGeometry.outline(centre: centre, radius: radius, camera: camera, shown: size) {
            ZStack {
                Path { p in
                    p.addRect(CGRect(origin: .zero, size: size))
                    p.addRoundedRect(in: place, cornerSize: CGSize(width: 10, height: 10))
                }
                .fill(.black.opacity(0.35), style: FillStyle(eoFill: true))
                RoundedRectangle(cornerRadius: 10).stroke(Ink.warn, lineWidth: 2.5)
                    .frame(width: place.width, height: place.height)
                    .position(x: place.midX, y: place.midY)
            }
        }
    }

    private func load() async {
        guard let client = app.client,
              let data = try? await client.thumb(projectID: projectID,
                                                 photo: .init(runId: camera.runId, photoId: camera.photoId), size: 512),
              let plain = UIImage(data: data), let cg = plain.cgImage else { return }
        // A phone's thumbnail is in the sensor's frame.
        let turns: [Int: UIImage.Orientation] = [90: .right, 180: .down, 270: .left]
        let held = camera.upright == true ? nil : turns[GapGeometry.uprightTurn(camera)]
        image = held.map { UIImage(cgImage: cg, scale: 1, orientation: $0) } ?? plain
    }
}
