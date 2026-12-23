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
            if !capture.supported {
            } else if app.guided {
                GuideOverlay(guide: guide, holder: holder).ignoresSafeArea()
            } else {
                reticle
            }
            VStack(spacing: 10) {
                topBar
                if !app.guided, let g = live.gaps.first {
                    HStack(spacing: 8) {
                        Text("NEXT").font(.caption2.monospaced().weight(.semibold)).tracking(2).foregroundStyle(Ink.new)
                        Text(g.title).font(.footnote.weight(.semibold)).lineLimit(1)
                    }
                    .padding(.horizontal, 14).frame(height: 32).glass()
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
        HStack {
            Button { endRun() } label: { Image(systemName: "xmark").frame(width: 36, height: 36) }.glass(circle: true)
            Spacer()
            HStack(spacing: 8) {
                Circle().fill(!capture.supported || capture.limited ? Ink.warn : Ink.truth).frame(width: 8, height: 8)
                Text(capture.trackingText).font(.subheadline.weight(.semibold))
            }
            .padding(.horizontal, 14).frame(height: 36).glass()
            Spacer()
            Button { showDebug.toggle() } label: { Text("i").font(.callout.monospaced().weight(.bold)).frame(width: 36, height: 36) }
                .glass(circle: true)
        }
    }

    private var reticle: some View {
        let d = capture.centreDepth
        let off = d.map { $0 > 3 || $0 < 0.5 } ?? false
        let ring: Color = capture.limited ? .white.opacity(0.4) : (off ? Ink.warn : Ink.accent)
        return VStack(spacing: 6) {
            ZStack {
                Circle().stroke(ring, lineWidth: 2).frame(width: 52, height: 52)
                Circle().fill(.white).frame(width: 6, height: 6)
            }
            .scaleEffect(capture.capturing ? 1.25 : 1)
            .animation(.easeOut(duration: 0.14), value: capture.capturing)
            Text(d.map { String(format: $0 > 3 ? "%.1f m · too far" : $0 < 0.5 ? "%.1f m · too close" : "%.1f m", $0) } ?? "no depth")
                .font(.caption.monospaced().weight(.semibold)).foregroundStyle(off ? Ink.warn : .white)
                .padding(.horizontal, 9).padding(.vertical, 3).background(.black.opacity(0.45), in: Capsule())
            if let why = capture.pacing {
                Text(why).font(.caption.monospaced().weight(.semibold)).foregroundStyle(.white.opacity(0.8))
                    .padding(.horizontal, 9).padding(.vertical, 3).background(.black.opacity(0.45), in: Capsule())
            } else if let i = capture.lastIndex {
                let s = live.status[i]
                Text("#\(i) \(s?.label ?? (app.queue.waiting > 0 ? "waiting" : "sent"))")
                    .font(.caption.monospaced().weight(.semibold)).foregroundStyle(colour(of: s))
                    .padding(.horizontal, 9).padding(.vertical, 3).background(.black.opacity(0.45), in: Capsule())
            }
        }
        .allowsHitTesting(false)
    }

    private func colour(of s: PhotoStatus?) -> Color {
        switch s {
        case .placed: return Ink.accent
        case .confirmed: return Ink.truth
        case .held: return Ink.warn
        default: return .white
        }
    }

    private var countsBar: some View {
        let held = live.status.values.filter { if case .held = $0 { true } else { false } }.count
        let confirmed = live.status.values.filter { $0 == .confirmed }.count
        return HStack(spacing: 12) {
            HStack(spacing: 6) {
                CoverageRing(sides: capture.sides).frame(width: 22, height: 22)
                Text("\(capture.sides.filter { $0 > 0 }.count)/12")
            }
            .padding(.trailing, 12)
            .overlay(alignment: .trailing) { Rectangle().fill(.white.opacity(0.14)).frame(width: 1, height: 22) }
            Text("\(capture.taken) photos")
            HStack(spacing: 4) { Circle().fill(Ink.truth).frame(width: 7, height: 7); Text("\(confirmed)") }
            HStack(spacing: 4) { Circle().fill(Ink.warn).frame(width: 7, height: 7); Text("\(held)") }
            if app.queue.waiting > 0 { Text("\(app.queue.waiting) waiting").foregroundStyle(Ink.warn) }
        }
        .font(.footnote.monospacedDigit().weight(.semibold))
        .padding(.horizontal, 14).frame(height: 40).glass()
        .padding(.bottom, 6)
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
            if recording {
                TimelineView(.periodic(from: recStart, by: 1)) { ctx in
                    let s = Int(ctx.date.timeIntervalSince(recStart))
                    HStack(spacing: 8) {
                        Circle().fill(.white).frame(width: 8, height: 8)
                        Text(String(format: "%02d:%02d · up to %g a second", s / 60, s % 60, capture.rate))
                    }
                    .font(.footnote.monospacedDigit().weight(.bold))
                    .padding(.horizontal, 12).frame(height: 28).background(Color(red: 1, green: 0.27, blue: 0.23).opacity(0.9), in: Capsule())
                }
            } else {
                HStack(spacing: 22) {
                    Button("PHOTO") { photoMode = true }.foregroundStyle(photoMode ? Ink.warn : .white.opacity(0.6))
                    Button("VIDEO") { photoMode = false }.foregroundStyle(photoMode ? .white.opacity(0.6) : Ink.warn)
                }
                .font(.footnote.weight(.bold)).tracking(1)
                .frame(height: 28)
            }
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
                RoundedRectangle(cornerRadius: recording ? 10 : 31)
                    .fill(photoMode ? Color.white : Color(red: 1, green: 0.27, blue: 0.23))
                    .frame(width: recording ? 31 : 62, height: recording ? 31 : 62)
                    .animation(.easeOut(duration: 0.16), value: recording)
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
