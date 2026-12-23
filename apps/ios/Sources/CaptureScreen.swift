import ARKit
import SwiftUI

/// Holds the AR view so the guide can project world points into it.
final class ARViewHolder: ObservableObject {
    weak var view: ARSCNView?
}

struct ARCameraView: UIViewRepresentable {
    let session: ARSession
    let veil: CoverageVeil
    let holder: ARViewHolder

    func makeUIView(context: Context) -> ARSCNView {
        let view = ARSCNView()
        view.session = session
        view.delegate = veil
        view.automaticallyUpdatesLighting = false
        view.rendersContinuously = true
        holder.view = view
        return view
    }

    func updateUIView(_ view: ARSCNView, context: Context) {}
}

/// The capture screen (RC-M8): guidance drawn on the camera view, the counts in one bar, Record and Photo.
struct CaptureView: View {
    @EnvironmentObject var app: AppState
    @ObservedObject private var capture: CaptureController
    @StateObject private var holder = ARViewHolder()
    @StateObject private var guide = GapGuide()
    @ObservedObject private var live: LiveRun
    @State private var recording = false
    @State private var photoMode = false
    @State private var recStart = Date()
    @State private var showDebug = false
    @State private var ending = false
    @State private var keyShown = false
    @State private var keyToken = UUID()

    init(live: LiveRun, capture: CaptureController) {
        _live = ObservedObject(wrappedValue: live)
        _capture = ObservedObject(wrappedValue: capture)
    }

    var body: some View {
        ZStack {
            if capture.supported {
                ARCameraView(session: capture.session, veil: capture.veil, holder: holder).ignoresSafeArea()
            } else {
                Color.black.ignoresSafeArea()
                Text("ARKit world tracking is not available on this device.").foregroundStyle(.white).padding()
            }
            if recording {
                RoundedRectangle(cornerRadius: 44).stroke(Color(red: 1, green: 0.27, blue: 0.23), lineWidth: 3)
                    .ignoresSafeArea().allowsHitTesting(false)
            }
            if !capture.supported {
            } else if app.guided {
                GuideOverlay(guide: guide, holder: holder).ignoresSafeArea()
            } else {
                UnseenArrow(veil: capture.veil, holder: holder).ignoresSafeArea()
                level
                reticle
            }
            VStack(spacing: 10) {
                topBar
                if !app.guided, let g = live.gaps.first {
                    HStack(spacing: 8) {
                        Text("NEXT").font(.caption2.monospaced().weight(.semibold)).tracking(2).foregroundStyle(Ink.new)
                        Text(g.title).font(.footnote.weight(.semibold)).lineLimit(1)
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, 14).frame(height: 32).frame(maxWidth: .infinity).glass()
                }
                Spacer()
                if app.guided { guideCard } else { countsBar }
                dock
            }
            .padding(.horizontal, 12)
            .foregroundStyle(.white)
            if showDebug { debugPanel }
            if ending { sendingPanel }
        }
        .toolbar(.hidden, for: .navigationBar)
        .onAppear {
            capture.bind(app)
            capture.start()
            showKey(for: 8)
            if app.guided { guide.begin(with: live.gaps) }
        }
        .onDisappear { capture.pause() }
        .onChange(of: live.newlyHeld) { _, _ in capture.heldByStudio(live.takeHeld()) }
        .onChange(of: live.gaps) { _, gaps in if app.guided { guide.update(gaps) } }
        .onChange(of: app.queue.waiting) { _, waiting in
            if ending, waiting == 0 { Task { await app.endRun(dropUnsent: false); ending = false } }
        }
    }

    // MARK: Parts

    private var topBar: some View {
        HStack(spacing: 8) {
            Button { endRun() } label: { Image(systemName: "xmark").frame(width: 36, height: 36) }.glass(circle: true)
            HStack(spacing: 8) {
                Circle().fill(!capture.supported || capture.limited ? Ink.warn : Ink.truth).frame(width: 7, height: 7)
                Text(capture.limited ? capture.trackingText : "TRK")
                divider
                Text(capture.centreDepth.map { String(format: "%.1f m", $0) } ?? "— m")
                divider
                Text(capture.exposure.iso)
                divider
                Text(capture.exposure.shutter)
                divider
                Text(capture.exposure.wb)
            }
            .font(.caption.monospaced().weight(.semibold))
            .lineLimit(1).minimumScaleFactor(0.7)
            .padding(.horizontal, 12).frame(maxWidth: .infinity).frame(height: 36).glass()
            Button { showDebug.toggle() } label: { Text("i").font(.callout.monospaced().weight(.bold)).frame(width: 36, height: 36) }
                .glass(circle: true)
        }
    }

    private var divider: some View { Rectangle().fill(.white.opacity(0.2)).frame(width: 1, height: 13) }

    /// The focus box: white while searching, green at a good distance with tracking, yellow too near or far,
    /// red when tracking is lost. Under it: the distance, the way to the next frame, the last frame's tally.
    private var reticle: some View {
        let d = capture.centreDepth
        let off = d.map { $0 > 3 || $0 < 0.5 } ?? false
        let box: Color = capture.trackingText == "Not tracking" ? Ink.error : capture.limited ? Ink.warn
            : d == nil ? .white : off ? Ink.warn : Ink.truth
        let last = capture.lastIndex.flatMap { live.status[$0] }
        return VStack(spacing: 6) {
            ZStack {
                FocusBrackets().stroke(box, lineWidth: 2)
                Path { p in p.move(to: CGPoint(x: 60, y: 38)); p.addLine(to: CGPoint(x: 60, y: 50))
                    p.move(to: CGPoint(x: 54, y: 44)); p.addLine(to: CGPoint(x: 66, y: 44)) }
                    .stroke(box, lineWidth: 1.2)
            }
            .frame(width: 120, height: 88)
            .scaleEffect(capture.capturing ? 0.92 : 1)
            .animation(.easeOut(duration: 0.12), value: capture.capturing)
            .shadow(color: .black.opacity(0.6), radius: 1.5)
            HStack(spacing: 8) {
                Text(d.map { String(format: "%.1f m", $0) } ?? "— m").foregroundStyle(off ? Ink.warn : .white)
                GeometryReader { g in
                    ZStack(alignment: .leading) {
                        Capsule().fill(.white.opacity(0.25))
                        Capsule().fill(.white).frame(width: g.size.width * (recording && !photoMode ? capture.nextProgress : 0))
                    }
                }
                .frame(height: 3)
                Circle().fill(tally(last)).frame(width: 9, height: 9).overlay(Circle().stroke(.black.opacity(0.45), lineWidth: 2))
            }
            .font(.caption2.monospaced().weight(.semibold))
            .frame(width: 120)
            .shadow(color: .black.opacity(0.8), radius: 1)
            if let why = capture.pacing {
                Text(why).font(.caption2.monospaced()).foregroundStyle(.white.opacity(0.85)).shadow(color: .black, radius: 1)
            }
        }
        .offset(y: 22)
        .allowsHitTesting(false)
    }

    private func tally(_ s: PhotoStatus?) -> Color {
        switch s {
        case .placed: return Ink.accent
        case .confirmed: return Ink.truth
        case .held: return Ink.warn
        case .sent: return .white
        case nil: return .white.opacity(0.3)
        }
    }

    /// Two short lines either side of the focus box that tilt with the phone; green within 2 degrees.
    private var level: some View {
        let ok = abs(capture.roll) < 2
        return HStack {
            Capsule().fill(ok ? Ink.truth : .white.opacity(0.75)).frame(width: 44, height: 1.5)
            Spacer()
            Capsule().fill(ok ? Ink.truth : .white.opacity(0.75)).frame(width: 44, height: 1.5)
        }
        .frame(width: 220)
        .rotationEffect(.degrees(-capture.roll))
        .shadow(color: .black.opacity(0.6), radius: 1)
        .allowsHitTesting(false)
    }

    /// One bar: the share done and the counts; for the first seconds of a capture, and on a tap, the shades
    /// with their words.
    private var countsBar: some View {
        let held = live.status.values.filter { if case .held = $0 { true } else { false } }.count
        let confirmed = live.status.values.filter { $0 == .confirmed }.count
        return Group {
            if keyShown {
                HStack(spacing: 12) {
                    swatch(0.55, "dark · not seen")
                    swatch(0.30, "half · seen once")
                    swatch(0, "clear · done")
                }
            } else {
                HStack(spacing: 12) {
                    HStack(spacing: 6) {
                        ZStack {
                            Circle().stroke(.white.opacity(0.16), lineWidth: 3)
                            Circle().trim(from: 0, to: Double(capture.donePercent) / 100)
                                .stroke(Ink.truth, style: StrokeStyle(lineWidth: 3, lineCap: .round)).rotationEffect(.degrees(-90))
                        }
                        .frame(width: 20, height: 20)
                        Text("\(capture.donePercent)%")
                    }
                    .padding(.trailing, 12)
                    .overlay(alignment: .trailing) { Rectangle().fill(.white.opacity(0.14)).frame(width: 1, height: 22) }
                    Text("\(capture.taken) photos")
                    HStack(spacing: 4) { Circle().fill(Ink.truth).frame(width: 7, height: 7); Text("\(confirmed)") }
                    HStack(spacing: 4) { Circle().fill(Ink.warn).frame(width: 7, height: 7); Text("\(held)") }
                    if app.queue.waiting > 0 { Text("\(app.queue.waiting) waiting").foregroundStyle(Ink.warn) }
                }
            }
        }
        .font(.footnote.monospacedDigit().weight(.semibold))
        .lineLimit(1).minimumScaleFactor(0.75)
        .padding(.horizontal, 14).frame(height: 40).glass()
        .padding(.bottom, 6)
        .onTapGesture { showKey(for: 5) }
    }

    private func swatch(_ shade: Double, _ words: String) -> some View {
        HStack(spacing: 5) {
            RoundedRectangle(cornerRadius: 4).fill(Color.black.opacity(shade)).frame(width: 15, height: 15)
                .overlay(RoundedRectangle(cornerRadius: 4).stroke(.white.opacity(shade == 0 ? 0.8 : 0.2), lineWidth: shade == 0 ? 1.5 : 1))
            Text(words).font(.caption.weight(.semibold))
        }
    }

    private func showKey(for seconds: Double) {
        keyShown = true
        let token = UUID(); keyToken = token
        Task { try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9)); if keyToken == token { keyShown = false } }
    }

    private var guideCard: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(guide.closed ? "CLOSED" : "GAP").font(.caption2.monospaced().weight(.semibold)).tracking(2)
                    .foregroundStyle(guide.closed ? Ink.truth : Ink.new)
                Spacer()
                Text("\(guide.done) closed of \(guide.done + live.gaps.count)").font(.caption2.monospaced()).foregroundStyle(Ink.dim)
                Button("Skip") { guide.skip(live.gaps) }.font(.footnote.weight(.semibold))
                    .padding(.horizontal, 12).frame(height: 26).background(.black.opacity(0.35), in: Capsule())
            }
            if let g = guide.target {
                Text(g.title).font(.subheadline.weight(.semibold))
                if let i = g.instruction { Text(i).font(.footnote).foregroundStyle(Ink.dim) }
            } else {
                Text("No open gap has a place in the room.").font(.subheadline.weight(.semibold))
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.ultraThinMaterial.opacity(0.9), in: RoundedRectangle(cornerRadius: 20))
        .padding(.bottom, 6)
    }

    private var dock: some View {
        VStack(spacing: 14) {
            HStack(spacing: 22) {
                Button("PHOTO") { photoMode = true }.foregroundStyle(photoMode ? Ink.warn : .white.opacity(0.6))
                Button("VIDEO") { photoMode = false }.foregroundStyle(photoMode ? .white.opacity(0.6) : Ink.warn)
            }
            .font(.footnote.weight(.bold)).tracking(1)
            .frame(height: 28)
            .opacity(recording ? 0 : 1)
            HStack {
                Button {
                    capture.rate = capture.rate == 2 ? 0.5 : capture.rate == 0.5 ? 1 : 2
                } label: { Text("\(capture.rate, specifier: "%g") / s").font(.footnote.monospaced().weight(.semibold)).frame(width: 64, height: 40) }
                    .glass()
                Spacer()
                shutter
                Spacer()
                Button { endRun() } label: { Text("End").font(.subheadline.weight(.bold)).frame(width: 64, height: 40) }.glass()
            }
            .padding(.horizontal, 16)
        }
        .padding(.bottom, 8)
    }

    /// The shutter: white for Photo, red for Video; while Video records it becomes the stop button with the
    /// running time inside it.
    private var shutter: some View {
        Button {
            if photoMode {
                Task { await capture.capture() }
            } else {
                recording.toggle()
                if recording { recStart = Date() }
                capture.auto = recording
            }
        } label: {
            ZStack {
                Circle().stroke(.white, lineWidth: 4).frame(width: 78, height: 78)
                RoundedRectangle(cornerRadius: recording ? 12 : 31)
                    .fill(photoMode ? Color.white : Color(red: 1, green: 0.27, blue: 0.23))
                    .frame(width: recording ? 56 : 62, height: recording ? 40 : 62)
                    .animation(.easeOut(duration: 0.16), value: recording)
                if recording {
                    TimelineView(.periodic(from: recStart, by: 1)) { ctx in
                        let s = Int(ctx.date.timeIntervalSince(recStart))
                        Text(String(format: "%02d:%02d", s / 60, s % 60))
                            .font(.system(size: 14, weight: .bold, design: .monospaced)).foregroundStyle(.white)
                    }
                }
            }
        }
        .accessibilityLabel(photoMode ? "Shutter" : recording ? "Stop video" : "Video")
    }

    private var debugPanel: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(Array(capture.debug.rows.enumerated()), id: \.offset) { _, section in
                    Text(section.0).font(.caption2.monospaced()).tracking(1.6).foregroundStyle(Ink.accent).padding(.top, 8)
                    ForEach(Array(section.1.enumerated()), id: \.offset) { _, row in
                        HStack(alignment: .top) {
                            Text(row.0).foregroundStyle(Ink.dim).frame(width: 140, alignment: .leading)
                            Text(row.1)
                        }
                    }
                }
                Text("QUEUE AND STUDIO").font(.caption2.monospaced()).tracking(1.6).foregroundStyle(Ink.accent).padding(.top, 8)
                HStack { Text("taken · sent · waiting").foregroundStyle(Ink.dim).frame(width: 140, alignment: .leading)
                    Text("\(capture.taken) · \(app.queue.sent) · \(app.queue.waiting)") }
                HStack { Text("event stream").foregroundStyle(Ink.dim).frame(width: 140, alignment: .leading)
                    Text(live.connected ? "connected" : "reconnecting") }
                HStack { Text("gaps open").foregroundStyle(Ink.dim).frame(width: 140, alignment: .leading); Text("\(live.gaps.count)") }
                if let e = capture.lastError ?? app.queue.lastError { Text(e).foregroundStyle(Ink.error).padding(.top, 6) }
            }
            .font(.caption.monospaced())
            .padding(14)
        }
        .background(Color(red: 0.055, green: 0.067, blue: 0.086).opacity(0.86), in: RoundedRectangle(cornerRadius: 18))
        .padding(.horizontal, 10).padding(.top, 100).padding(.bottom, 200)
        .foregroundStyle(.white)
        .onTapGesture { showDebug = false }
    }

    /// End waits for the queue: the run ends by itself once the last photograph is at the Studio.
    private func endRun() {
        recording = false
        capture.auto = false
        if app.queue.waiting > 0 { ending = true } else { Task { await app.endRun(dropUnsent: false) } }
    }

    private var sendingPanel: some View {
        VStack(spacing: 14) {
            ProgressView().tint(.white)
            Text(app.queue.waiting == 1 ? "Sending the last photograph" : "Sending \(app.queue.waiting) photographs")
                .font(.headline.monospacedDigit())
            Text("The run ends when they are all at the Studio.").font(.footnote).foregroundStyle(Ink.dim)
            HStack(spacing: 10) {
                Button("Keep capturing") { ending = false }
                    .padding(.horizontal, 16).frame(height: 40).background(.white.opacity(0.12), in: Capsule())
                Button("Drop them and end", role: .destructive) {
                    ending = false
                    Task { await app.endRun(dropUnsent: true) }
                }
                .padding(.horizontal, 16).frame(height: 40).background(Ink.error.opacity(0.2), in: Capsule())
                .foregroundStyle(Ink.error)
            }
            .font(.footnote.weight(.semibold))
        }
        .padding(22)
        .background(Color(red: 0.055, green: 0.067, blue: 0.086).opacity(0.94), in: RoundedRectangle(cornerRadius: 22))
        .padding(24)
        .foregroundStyle(.white)
    }
}

/// The 12 sectors of 30 degrees (RC-05 section 7.3): blue with three or more photographs, yellow with fewer.
struct CoverageRing: View {
    let sides: [Int]

    var body: some View {
        Canvas { ctx, size in
            let c = CGPoint(x: size.width / 2, y: size.height / 2), r1 = size.width / 2, r0 = r1 * 0.62
            for i in 0..<12 {
                let a0 = Angle.degrees(Double(i) * 30 + 2 - 90), a1 = Angle.degrees(Double(i + 1) * 30 - 2 - 90)
                var p = Path()
                p.addArc(center: c, radius: r1, startAngle: a0, endAngle: a1, clockwise: false)
                p.addArc(center: c, radius: r0, startAngle: a1, endAngle: a0, clockwise: true)
                p.closeSubpath()
                ctx.fill(p, with: .color(sides[i] == 0 ? Ink.faint : sides[i] < 3 ? Ink.warn : Ink.accent))
            }
        }
    }
}

/// Which gap the guide shows, and when it closes: the Studio's gap list dropping it.
@MainActor
final class GapGuide: ObservableObject {
    @Published private(set) var target: GapItem?
    @Published private(set) var closed = false
    @Published private(set) var done = 0
    private var skipped: Set<String> = []
    private var latest: [GapItem] = []
    /// Whether the room's mesh lies between the phone and the gap; tested a few times a second, not per frame.
    var blocked = false
    var blockedAt: TimeInterval = 0

    func begin(with gaps: [GapItem]) { latest = gaps; skipped = []; done = 0; pick(gaps) }

    func update(_ gaps: [GapItem]) {
        latest = gaps
        guard let t = target, !closed else { if target == nil { pick(gaps) }; return }
        if !gaps.contains(where: { $0.id == t.id }) {
            closed = true
            done += 1
            UINotificationFeedbackGenerator().notificationOccurred(.success)
            Task {
                try? await Task.sleep(nanoseconds: 1_600_000_000)
                self.closed = false
                self.pick(self.latest)
            }
        }
    }

    func skip(_ gaps: [GapItem]) {
        if let t = target { skipped.insert(t.id) }
        pick(gaps)
    }

    private func pick(_ gaps: [GapItem]) {
        target = gaps.first { $0.centre != nil && !skipped.contains($0.id) }
        blocked = false
    }
}

/// The target gap in the room: a disc of its real size, pulsing, with its distance; dashed when the room's
/// mesh lies between the phone and it; an edge chevron when it is off screen.
struct GuideOverlay: View {
    @ObservedObject var guide: GapGuide
    let holder: ARViewHolder

    var body: some View {
        TimelineView(.animation) { ctx in
            Canvas { gc, size in
                guard let g = guide.target, let c = g.centre, let view = holder.view,
                      let frame = view.session.currentFrame else { return }
                let camT = frame.camera.transform
                let cam = SIMD3<Float>(camT.columns.3.x, camT.columns.3.y, camT.columns.3.z)
                let dist = simd_distance(cam, c)
                let local = camT.inverse * SIMD4<Float>(c, 1)
                let inFront = local.z < 0
                let p = view.projectPoint(SCNVector3(c.x, c.y, c.z))
                let pt = CGPoint(x: CGFloat(p.x), y: CGFloat(p.y))
                let colour = guide.closed ? Ink.truth : Ink.new
                let t = ctx.date.timeIntervalSinceReferenceDate
                let margin: CGFloat = 40
                if inFront, pt.x > margin, pt.x < size.width - margin, pt.y > 140, pt.y < size.height - 260 {
                    let fy = CGFloat(frame.camera.intrinsics[1][1])
                    let scale = size.height / CGFloat(frame.camera.imageResolution.width)
                    let r = min(150, max(18, CGFloat(g.radius) * fy / CGFloat(max(0.2, dist)) * scale))
                    if t - guide.blockedAt > 0.3 {
                        guide.blockedAt = t
                        let hits = view.scene.rootNode.hitTestWithSegment(from: SCNVector3(cam.x, cam.y, cam.z),
                                                                          to: SCNVector3(c.x, c.y, c.z), options: nil)
                        guide.blocked = hits.contains { simd_distance(SIMD3($0.worldCoordinates), cam) < dist - max(0.25, g.radius) }
                    }
                    let blocked = !guide.closed && guide.blocked
                    let disc = Path(ellipseIn: CGRect(x: pt.x - r, y: pt.y - r, width: 2 * r, height: 2 * r))
                    gc.fill(disc, with: .color(colour.opacity(0.16)))
                    let pulse = guide.closed ? 1 : 0.6 + 0.4 * sin(t * 6)
                    gc.stroke(disc, with: .color(colour.opacity(pulse)),
                              style: StrokeStyle(lineWidth: 2.5, dash: blocked ? [6, 6] : []))
                    let label = guide.closed ? "Closed" : blocked ? String(format: "%.1f m · behind something", dist) : String(format: "%.1f m", dist)
                    gc.draw(Text(label).font(.system(size: 13, weight: .bold, design: .monospaced)).foregroundColor(.white),
                            at: CGPoint(x: pt.x, y: pt.y + r + 16))
                } else {
                    var dx = pt.x - size.width / 2, dy = pt.y - size.height / 2
                    if !inFront { dx = -dx; dy = -dy; if abs(dx) < 1 { dx = 1 } }
                    let a = atan2(dy, dx)
                    let k = min((size.width / 2 - margin) / max(1e-3, abs(cos(a))), (size.height / 2 - 200) / max(1e-3, abs(sin(a))))
                    let e = CGPoint(x: size.width / 2 + cos(a) * k, y: size.height / 2 + sin(a) * k)
                    var tri = Path()
                    tri.move(to: CGPoint(x: 14, y: 0)); tri.addLine(to: CGPoint(x: -8, y: -11))
                    tri.addLine(to: CGPoint(x: -3, y: 0)); tri.addLine(to: CGPoint(x: -8, y: 11)); tri.closeSubpath()
                    gc.fill(tri.applying(CGAffineTransform(rotationAngle: a)).applying(CGAffineTransform(translationX: e.x, y: e.y)),
                            with: .color(colour))
                    gc.draw(Text(String(format: "%.1f m", dist)).font(.system(size: 13, weight: .bold, design: .monospaced)).foregroundColor(.white),
                            at: CGPoint(x: e.x - cos(a) * 32, y: e.y - sin(a) * 32))
                }
            }
        }
        .allowsHitTesting(false)
    }
}

private extension View {
    func glass(circle: Bool = false) -> some View {
        background(.ultraThinMaterial.opacity(0.85), in: circle ? AnyShape(Circle()) : AnyShape(Capsule()))
            .overlay((circle ? AnyShape(Circle()) : AnyShape(Capsule())).stroke(.white.opacity(0.08)))
    }
}

/// Corner brackets of a 120 × 88 focus box.
struct FocusBrackets: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        let l: CGFloat = 18
        p.move(to: CGPoint(x: r.minX, y: r.minY + l)); p.addLine(to: CGPoint(x: r.minX, y: r.minY)); p.addLine(to: CGPoint(x: r.minX + l, y: r.minY))
        p.move(to: CGPoint(x: r.maxX - l, y: r.minY)); p.addLine(to: CGPoint(x: r.maxX, y: r.minY)); p.addLine(to: CGPoint(x: r.maxX, y: r.minY + l))
        p.move(to: CGPoint(x: r.maxX, y: r.maxY - l)); p.addLine(to: CGPoint(x: r.maxX, y: r.maxY)); p.addLine(to: CGPoint(x: r.maxX - l, y: r.maxY))
        p.move(to: CGPoint(x: r.minX + l, y: r.maxY)); p.addLine(to: CGPoint(x: r.minX, y: r.maxY)); p.addLine(to: CGPoint(x: r.minX, y: r.maxY - l))
        return p
    }
}

/// An orange glow and arrow on the screen edge toward the part of the room nobody has photographed yet:
/// the unseen mesh cells off screen, projected through the AR view, averaged to one direction twice a second.
struct UnseenArrow: View {
    let veil: CoverageVeil
    let holder: ARViewHolder
    @State private var angle: Double?

    var body: some View {
        GeometryReader { geo in
            let size = geo.size
            ZStack {
                if let a = angle {
                    let dx = cos(a), dy = sin(a)
                    let k = min((size.width / 2) / max(1e-6, abs(dx)), (size.height / 2 - 120) / max(1e-6, abs(dy)))
                    let e = CGPoint(x: size.width / 2 + dx * k, y: size.height / 2 + dy * k)
                    RadialGradient(colors: [Ink.new.opacity(0.7), Ink.new.opacity(0.22), .clear], center: .init(x: e.x / size.width, y: e.y / size.height),
                                   startRadius: 0, endRadius: 150)
                    Image(systemName: "arrowtriangle.right.fill").font(.system(size: 22)).foregroundStyle(Ink.new)
                        .shadow(color: .black.opacity(0.5), radius: 1)
                        .rotationEffect(.radians(a))
                        .position(x: e.x - dx * 34, y: e.y - dy * 34)
                }
            }
            .animation(.easeOut(duration: 0.4), value: angle)
            .task {
                while !Task.isCancelled {
                    // Collecting the unseen cells is the heavy part: off the main thread; projecting 400 is not.
                    let veil = self.veil
                    let cells = await Task.detached(priority: .utility) { veil.unseenCells() }.value
                    angle = direction(cells, size: size)
                    try? await Task.sleep(nanoseconds: 500_000_000)
                }
            }
        }
        .allowsHitTesting(false)
    }

    private func direction(_ cells: [SIMD3<Float>], size: CGSize) -> Double? {
        guard let view = holder.view, let frame = view.session.currentFrame else { return nil }
        let inv = frame.camera.transform.inverse
        var sx = 0.0, sy = 0.0, n = 0
        for p in cells {
            let local = inv * SIMD4<Float>(p, 1)
            let q = view.projectPoint(SCNVector3(p.x, p.y, p.z))
            var x = Double(q.x) - size.width / 2, y = Double(q.y) - size.height / 2
            if local.z > 0 { x = -x; y = -y }  // behind the phone: the projection is mirrored
            else if abs(x) < size.width * 0.45, abs(y) < size.height * 0.4 { continue }  // in view: the veil shows it
            let len = max(1e-3, (x * x + y * y).squareRoot())
            sx += x / len; sy += y / len; n += 1
        }
        return n >= 30 ? atan2(sy, sx) : nil
    }
}
