import SwiftUI

/// "Before the next pass" (GET /projects/{id}/next-pass). The Studio chooses, ranks and words it; the app
/// draws it.
struct NextPass: Decodable, Equatable {
    struct Picture: Decodable, Equatable {
        struct Mark: Decodable, Equatable {
            let x: Double
            let y: Double
        }
        let runId: String
        let photoId: String
        /// Degrees clockwise that stand the picture upright; the mark is on the upright picture.
        var turn: Int? = nil
        var mark: Mark? = nil
    }

    struct Thing: Decodable, Equatable, Identifiable {
        let id: String
        let number: Int
        var state: String? = nil
        let `do`: String
        let why: String
        var `where`: String? = nil
        var picture: Picture? = nil
        /// A gap of the live preview, which the capture screen can guide to.
        var gapId: String? = nil
        var places: [Placed]? = nil
        var stand: [Stand]? = nil
        var arc: Arc? = nil
    }

    struct Region: Decodable, Equatable {
        let centre: [Double]
        let radius: Double
    }

    struct Stand: Decodable, Equatable {
        let position: [Double]
        let toward: [Double]
    }

    struct Placed: Decodable, Equatable {
        var place: Region? = nil
        var stand: [Stand]? = nil
    }

    /// A side never photographed: degrees counter-clockwise from the frame's x axis, seen from above.
    struct Arc: Decodable, Equatable {
        let centre: [Double]
        let radius: Double
        let fromDeg: Double
        let toDeg: Double
        let mid: Double

        func point(_ degrees: Double) -> [Double] {
            [centre[0] + radius * cos(degrees * .pi / 180), centre[1] + radius * sin(degrees * .pi / 180)]
        }

        var points: [[Double]] {
            let span = (toDeg - fromDeg).truncatingRemainder(dividingBy: 360)
            let open = span < 0 ? span + 360 : span
            let steps = max(1, Int((open / 5).rounded(.up)))
            return (0...steps).map { point(fromDeg + open * Double($0) / Double(steps)) }
        }
    }

    /// The photographs and a thinned set of the points, seen from above; only where up is known.
    struct Map: Decodable, Equatable {
        let cameras: [[Double]]
        /// x, y, red, green, blue.
        let points: [[Double]]
    }

    /// "none" without a finished pass, "computing" while the Studio reads it, else "ready".
    let state: String
    var retryAfterS: Double? = nil
    var title: String? = nil
    var change: String? = nil
    var added: String? = nil
    var headline: String? = nil
    var things: [Thing]? = nil
    var fixed: [Thing.Fixed]? = nil
    var top: Int? = nil
    var note: String? = nil
    var cannotTell: [String]? = nil
    var map: Map? = nil
    /// This Studio serves the plan's page.
    var planPage: Bool? = nil

    var all: [Thing] { things ?? [] }

    func shown(all showAll: Bool) -> [Thing] { showAll ? all : Array(all.prefix(top ?? 3)) }

    var cut: Bool { all.count > (top ?? 3) }
}

extension NextPass.Thing {
    struct Fixed: Decodable, Equatable, Identifiable {
        let id: String
        let number: Int
        let `do`: String
        var places: [NextPass.Placed]? = nil
    }
}

/// What the block shows of the plan: nothing from a Studio that serves no page for it.
enum PlanEntry: Equatable {
    case none
    /// Up is unknown: there is no view from above, only the way into the model.
    case button
    case picture(PlanFromAbove)

    init(_ block: NextPass) {
        guard block.planPage == true else { self = .none; return }
        if let plan = PlanFromAbove(block) { self = .picture(plan) } else { self = .button }
    }
}

/// The plan from above: what is drawn and where, in the pass's x and y.
struct PlanFromAbove: Equatable {
    struct Mark: Equatable {
        let number: Int
        let fixed: Bool
        let at: [Double]
        /// Nil for a side, which is an arc and no region.
        var radius: Double? = nil
    }

    let points: [[Double]]
    let photographs: [[Double]]
    let marks: [Mark]
    let stands: [NextPass.Stand]
    let arcs: [[[Double]]]
    /// The first task, drawn in full; the others are their number and a faint outline.
    let focus: Int?
    let sideFirst: Bool
    /// The smallest and largest x and y drawn.
    let low: [Double]
    let high: [Double]

    init?(_ block: NextPass) {
        guard let map = block.map else { return nil }
        points = map.points.filter { $0.count >= 5 }
        photographs = map.cameras
        let shown = block.shown(all: false)
        var marks: [Mark] = []
        var stands: [NextPass.Stand] = []
        focus = shown.first?.number
        sideFirst = shown.first?.arc != nil
        for thing in shown {
            let first = thing.number == shown.first?.number
            if let arc = thing.arc {
                marks.append(.init(number: thing.number, fixed: false, at: arc.point(arc.mid)))
                if first { stands += thing.stand ?? [] }
                continue
            }
            for placed in thing.places ?? [] {
                if first { stands += placed.stand ?? [] }
                if let region = placed.place {
                    marks.append(.init(number: thing.number, fixed: false, at: region.centre, radius: region.radius))
                }
            }
        }
        for thing in block.fixed ?? [] {
            for case let region? in (thing.places ?? []).map(\.place) {
                marks.append(.init(number: thing.number, fixed: true, at: region.centre, radius: region.radius))
            }
        }
        self.marks = marks
        self.stands = stands
        arcs = shown.compactMap { $0.arc?.points }
        // The points' strays would leave the subject a speck: the middle of them, and all that is marked.
        let kept: [[Double]] = photographs + marks.map(\.at) + stands.map(\.position) + arcs.flatMap { $0 }
        var low: [Double] = [], high: [Double] = []
        // A region is drawn whole.
        let rims = marks.flatMap { mark -> [[Double]] in
            guard let r = mark.radius else { return [] }
            return [[mark.at[0] - r, mark.at[1] - r], [mark.at[0] + r, mark.at[1] + r]]
        }
        for axis in 0..<2 {
            let sorted = points.map { $0[axis] }.sorted()
            var values = (kept + rims).map { $0[axis] }
            if !sorted.isEmpty {
                let last = Double(sorted.count - 1)
                values += [sorted[Int(last * 0.03)], sorted[Int(last * 0.97)]]
            }
            guard let least = values.min(), let most = values.max() else { return nil }
            low.append(least)
            high.append(most)
        }
        self.low = low
        self.high = high
    }

    /// Where the numbers are written: a later one that would cover an earlier one is moved up.
    static func apart(_ spots: [CGPoint], by gap: CGFloat = 32) -> [CGPoint] {
        var done: [CGPoint] = []
        for var spot in spots {
            while let taken = done.first(where: { hypot($0.x - spot.x, $0.y - spot.y) < gap - 0.01 }) {
                spot.y = taken.y - gap
            }
            done.append(spot)
        }
        return done
    }

    /// Where a point lies in a view of this size, x to the right and y up.
    func spot(_ at: [Double], in size: CGSize, margin: CGFloat = 24) -> CGPoint {
        let scale = scale(in: size, margin: margin)
        return CGPoint(x: size.width / 2 + CGFloat(at[0] - (low[0] + high[0]) / 2) * scale,
                       y: size.height / 2 - CGFloat(at[1] - (low[1] + high[1]) / 2) * scale)
    }

    func scale(in size: CGSize, margin: CGFloat = 24) -> CGFloat {
        let wide = CGFloat(max(high[0] - low[0], 1e-6)), tall = CGFloat(max(high[1] - low[1], 1e-6))
        return min((size.width - 2 * margin) / wide, (size.height - 2 * margin) / tall)
    }
}

/// The plan from above on the block, large enough to be read outdoors.
struct PlanFromAboveView: View {
    let plan: PlanFromAbove

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Canvas { context, size in draw(context, size) }
                .aspectRatio(4 / 3, contentMode: .fit)
                .background(Ink.panel, in: RoundedRectangle(cornerRadius: 18))
                .accessibilityElement()
                .accessibilityLabel(spoken)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 14) { keys }
                VStack(alignment: .leading, spacing: 4) { keys }
            }
            .font(.caption).foregroundStyle(Ink.dim)
        }
    }

    @ViewBuilder private var keys: some View {
        key(Ink.accent, "your photographs")
        key(Ink.warn, "needs more (measured)")
        if !plan.stands.isEmpty { key(Ink.truth, "stand here (suggested)") }
    }

    private var spoken: String {
        let open = Set(plan.marks.filter { !$0.fixed }.map(\.number)).sorted().map(String.init)
        return "The plan from above" + (open.isEmpty ? "" : ", with places " + open.joined(separator: ", "))
    }

    private func key(_ colour: Color, _ words: String) -> some View {
        HStack(spacing: 4) {
            Circle().fill(colour).frame(width: 9, height: 9)
            Text(words).fixedSize()
        }
    }

    private func draw(_ context: GraphicsContext, _ size: CGSize) {
        func dot(_ centre: CGPoint, _ radius: CGFloat, _ colour: Color) {
            context.fill(Path(ellipseIn: CGRect(x: centre.x - radius, y: centre.y - radius,
                                                width: 2 * radius, height: 2 * radius)), with: .color(colour))
        }
        for p in plan.points {
            dot(plan.spot(p, in: size), 1.4, Color(red: p[2] / 255, green: p[3] / 255, blue: p[4] / 255))
        }
        for mark in plan.marks {
            guard let radius = mark.radius else { continue }
            let centre = plan.spot(mark.at, in: size)
            let r = max(14, CGFloat(radius) * plan.scale(in: size))
            let ring = Path(ellipseIn: CGRect(x: centre.x - r, y: centre.y - r, width: 2 * r, height: 2 * r))
            let full = mark.fixed || mark.number == plan.focus
            let colour = (mark.fixed ? Ink.truth : Ink.warn).opacity(full ? 1 : 0.35)
            if full { context.fill(ring, with: .color(colour.opacity(0.16))) }
            context.stroke(ring, with: .color(colour), style: StrokeStyle(lineWidth: 2, dash: [6, 5]))
        }
        for arc in plan.arcs {
            var path = Path()
            path.addLines(arc.map { plan.spot($0, in: size) })
            context.stroke(path, with: .color(Ink.warn.opacity(plan.sideFirst ? 1 : 0.35)),
                           style: StrokeStyle(lineWidth: 5, lineCap: .round))
        }
        for p in plan.photographs { dot(plan.spot(p, in: size), 3.5, Ink.accent) }
        for stand in plan.stands {
            let from = plan.spot(stand.position, in: size), to = plan.spot(stand.toward, in: size)
            let away = max(hypot(to.x - from.x, to.y - from.y), 1)
            var line = Path()
            line.move(to: from)
            line.addLine(to: CGPoint(x: from.x + (to.x - from.x) / away * 18, y: from.y + (to.y - from.y) / away * 18))
            context.stroke(line, with: .color(Ink.truth), style: StrokeStyle(lineWidth: 3, lineCap: .round))
            dot(from, 6, Ink.truth)
        }
        let numbers = PlanFromAbove.apart(plan.marks.map { plan.spot($0.at, in: size) })
        for (mark, centre) in zip(plan.marks, numbers) {
            let place = plan.spot(mark.at, in: size)
            if centre != place {
                var leader = Path()
                leader.addLines([place, centre])
                context.stroke(leader, with: .color(mark.fixed ? Ink.truth : Ink.warn), lineWidth: 2)
            }
            dot(centre, 17, .black.opacity(0.6))
            dot(centre, 15, mark.fixed ? Ink.truth : Ink.warn)
            let words = mark.fixed ? "\(mark.number) ✓" : "\(mark.number)"
            context.draw(Text(words).font(.system(size: mark.fixed ? 13 : 18, weight: .bold)).foregroundColor(.black), at: centre)
        }
    }
}

/// What stands at the foot of a project's screen.
enum NextBlock: Equatable {
    /// Today's "Next capture": no pass, or a Studio that does not say what to do before the next one.
    case capture
    case reading
    case beforeNextPass(NextPass)

    init(_ answer: NextPass?, hasPass: Bool) {
        switch answer?.state {
        case "ready" where hasPass: self = .beforeNextPass(answer!)
        case "computing" where hasPass: self = .reading
        default: self = .capture
        }
    }

    /// The full pass the block ends with, where the Studio offers one: there is something new to run it on.
    static func fullPass(_ starts: [PhoneOffers.Offer]) -> PhoneOffers.Offer? {
        starts.first { $0.id == "full-pass" }
    }
}

/// One thing to do: its number, what to do, why, and the photograph that shows where.
struct NextThingCard<Picture: View, Action: View>: View {
    let thing: NextPass.Thing
    @ViewBuilder let picture: () -> Picture
    @ViewBuilder let action: () -> Action

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text("\(thing.number)").font(.headline.monospacedDigit()).foregroundStyle(Ink.onAccent)
                    .padding(.horizontal, 10).padding(.vertical, 3).background(Ink.warn, in: Capsule())
                Text(thing.do).font(.headline).fixedSize(horizontal: false, vertical: true)
            }
            picture()
            Text(thing.why).font(.subheadline).fixedSize(horizontal: false, vertical: true)
            let note = [thing.where, thing.state == "open" ? "Still to do since the pass before." : nil]
                .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " ")
            if !note.isEmpty { Text(note).font(.footnote).foregroundStyle(Ink.dim) }
            action()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(Ink.panel, in: RoundedRectangle(cornerRadius: 18))
    }
}

/// A photograph stood upright, with a circle where the place is.
struct MarkedPhotograph: View {
    let image: UIImage
    let mark: NextPass.Picture.Mark?

    var body: some View {
        Image(uiImage: image).resizable().scaledToFit()
            .overlay {
                if let mark {
                    GeometryReader { geo in
                        let side = min(geo.size.width, geo.size.height) * 0.3
                        ZStack {
                            Circle().stroke(.black.opacity(0.6), lineWidth: 8)
                            Circle().stroke(Ink.warn, lineWidth: 4)
                        }
                        .frame(width: side, height: side)
                        .position(x: geo.size.width * mark.x, y: geo.size.height * mark.y)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .accessibilityLabel(mark == nil ? "A photograph near the place" : "A photograph with the place circled")
    }

    static func stood(_ image: UIImage, turn: Int) -> UIImage {
        let turns: [Int: UIImage.Orientation] = [90: .right, 180: .down, 270: .left]
        guard let held = turns[turn], let cg = image.cgImage else { return image }
        return UIImage(cgImage: cg, scale: 1, orientation: held)
    }
}

struct NextPicture: View {
    let projectID: String
    let picture: NextPass.Picture
    @EnvironmentObject var app: AppState
    @State private var image: UIImage?

    var body: some View {
        Group {
            if let image {
                MarkedPhotograph(image: image, mark: picture.mark)
            } else {
                RoundedRectangle(cornerRadius: 14).fill(Ink.faint).aspectRatio(4 / 3, contentMode: .fit)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: 240)
        .task(id: "\(picture.runId)/\(picture.photoId)") {
            guard let client = app.client,
                  let data = try? await client.thumb(projectID: projectID,
                                                     photo: .init(runId: picture.runId, photoId: picture.photoId),
                                                     size: 512),
                  let plain = UIImage(data: data) else { return }
            image = MarkedPhotograph.stood(plain, turn: picture.turn ?? 0)
        }
    }
}

/// The block on a project's screen, and its "Show all".
struct BeforeNextPass<Picture: View>: View {
    let block: NextPass
    /// The gaps "Show me" can guide to now.
    var guided: Set<String> = []
    let canStart: Bool
    let fullPass: PhoneOffers.Offer?
    let capture: () -> Void
    let photographs: () -> Void
    let start: () -> Void
    let show: (String) -> Void
    /// Opens the plan in 3D, on the Studio's page.
    var open: () -> Void = {}
    @ViewBuilder let picture: (NextPass.Picture) -> Picture
    @State private var showAll = false
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(block.title ?? "Before the next pass").font(.title3.weight(.bold)).accessibilityAddTraits(.isHeader)
            if let change = block.change { Text(change).font(.headline).foregroundStyle(Ink.truth) }
            if let added = block.added {
                Label(added, systemImage: "exclamationmark.circle").font(.subheadline).foregroundStyle(Ink.warn)
            }
            if let headline = block.headline { Text(headline).font(.headline) }
            planEntry
            ForEach(block.shown(all: false)) { card($0) }
            if block.cut {
                Button { showAll = true } label: {
                    Text("Show all (\(block.all.count))").font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 56)
                        .background(Ink.raised, in: Capsule())
                }
                .buttonStyle(.plain)
            }
            if let note = block.note { Text(note).font(.subheadline) }
            if let cannot = block.cannotTell, !cannot.isEmpty {
                Text(cannot.joined(separator: " ")).font(.footnote).foregroundStyle(Ink.dim)
            }
            actions
        }
        .sheet(isPresented: $showAll) {
            NavigationStack {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) { ForEach(block.all) { card($0) } }.padding(16)
                }
                .background(Ink.bg.ignoresSafeArea())
                .foregroundStyle(.white)
                .navigationTitle(block.title ?? "Before the next pass")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { Button("Done") { showAll = false } }
            }
        }
    }

    @ViewBuilder private var planEntry: some View {
        switch PlanEntry(block) {
        case .none:
            EmptyView()
        case .picture(let plan):
            Button(action: open) { PlanFromAboveView(plan: plan) }
                .buttonStyle(.plain)
                .accessibilityHint("Opens the plan in 3D")
            openButton
        case .button:
            openButton
        }
    }

    private var openButton: some View {
        Button(action: open) {
            Label("Open the plan in 3D", systemImage: "rotate.3d").font(.headline)
                .frame(maxWidth: .infinity, minHeight: 56)
                .background(Ink.raised, in: Capsule())
        }
        .buttonStyle(.plain)
    }

    private func card(_ thing: NextPass.Thing) -> some View {
        NextThingCard(thing: thing) {
            if let shown = thing.picture { picture(shown) }
        } action: {
            if let gap = thing.gapId, guided.contains(gap) {
                Button { showAll = false; show(gap) } label: {
                    Label("Show me", systemImage: "scope").font(.headline).frame(minHeight: 44)
                }
                .disabled(!canStart)
            }
        }
    }

    @ViewBuilder private var actions: some View {
        let layout = type.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 10))
            : AnyLayout(HStackLayout(spacing: 10))
        layout {
            big("Capture", "camera.viewfinder", primary: true, action: capture)
            big("Photographs", "photo.on.rectangle", action: photographs)
        }
        if let fullPass {
            big(fullPass.label, "play.fill", action: start).disabled(fullPass.reason != nil)
                .opacity(fullPass.reason == nil ? 1 : 0.5)
            if let reason = fullPass.reason { Text(reason).font(.footnote).foregroundStyle(Ink.dim) }
        }
    }

    private func big(_ title: String, _ icon: String, primary: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: icon).font(.headline)
                .frame(maxWidth: .infinity, minHeight: 56)
                .background(primary ? Ink.accent : Ink.raised, in: Capsule())
                .foregroundStyle(primary ? Ink.onAccent : .white)
        }
        .buttonStyle(.plain)
        .disabled(!canStart)
        .opacity(canStart ? 1 : 0.5)
    }
}
