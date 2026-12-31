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
    @ObservedObject private var queue: UploadQueue
    @State private var recording = false
    @State private var photoMode = false
    @State private var recStart = Date()
    @State private var showDebug = false
    @State private var legend = false
    /// The gap whose whole text is open under the NEXT line.
    @State private var opened: String?
    /// The Studio's first advice, for the NEXT line while there is no gap.
    @State private var advice: Advice.Item?
    /// The cameras the Studio has placed: where a gap was seen from.
    @State private var preview: PreviewData?
    /// The preview's points from above, thinned once, not at every redraw of the map.
    @State private var footprint: [CGPoint] = []
    @StateObject private var markers = GapMarkers()
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase
    @AppStorage("safetyLineSeen") private var safetySeen = false
    @AppStorage("floorMap") private var mapOn = false
    @AppStorage("floorMapLarge") private var mapLarge = false
    @AppStorage("floorMapHeadingUp") private var headingUp = true
    @State private var stripBottom: CGFloat = 52
    @State private var ending = false
    @State private var keyShown = false
    @State private var keyToken = UUID()

    init(live: LiveRun, capture: CaptureController, queue: UploadQueue) {
        _live = ObservedObject(wrappedValue: live)
        _queue = ObservedObject(wrappedValue: queue)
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
            if capture.access == .refused {
                cameraRefused
            }
            if recording {
                RoundedRectangle(cornerRadius: 44).stroke(Color(red: 1, green: 0.27, blue: 0.23), lineWidth: 3)
                    .ignoresSafeArea().allowsHitTesting(false)
            }
            if !capture.supported || capture.relocalisation.looking {
            } else {
                if !app.guided {
                    UnseenArrow(veil: capture.veil, holder: holder).ignoresSafeArea()
                    level
                    reticle
                }
                GapOverlay(guide: guide, holder: holder, markers: markers, below: stripBottom, inRoom: app.isInRoom)
                    .ignoresSafeArea()
            }
            VStack(spacing: 10) {
                VStack(spacing: 10) {
                    topBar.dynamicTypeSize(...Self.largestControlType)
                    hintLine
                    statusLines
                }
                .alert(queue.mobileWait?.why == .lowData ? "Low Data Mode is on" : "Only mobile data here",
                       isPresented: Binding(get: { queue.asksMobile != nil }, set: { _ in }),
                       presenting: queue.asksMobile) { runID in
                    Button("Send as I capture") { queue.answerMobile(runID: runID, send: true) }
                    Button("Keep for Wi-Fi", role: .cancel) { queue.answerMobile(runID: runID, send: false) }
                } message: { _ in
                    Text(MobileWait.question)
                }
                .onGeometryChange(for: CGFloat.self) { $0.frame(in: .named("capture")).maxY } action: { stripBottom = $0 }
                Spacer()
                if app.guided { guideCard } else { countsBar }
                dock
            }
            .padding(.horizontal, 12)
            .foregroundStyle(.white)
            if mapOn, !capture.relocalisation.looking { floorMap }
            if showDebug { debugPanel }
        }
        .coordinateSpace(name: "capture")
        .toolbar(.hidden, for: .navigationBar)
        .onChange(of: scenePhase) { _, phase in if phase == .active { capture.start() } }
        .onAppear {
            Awake.shared.set("capture", true)
            AppDelegate.lockPortrait(true)
            capture.bind(app)
            capture.start()
            showKey(for: 8)
            guide.begin(with: live.gaps, first: app.wantedGap, placed: app.isInRoom)
            #if DEBUG
            debugArguments()
            #endif
        }
        .onDisappear {
            Awake.shared.set("capture", false)
            AppDelegate.lockPortrait(false)
            capture.pause()
        }
        .onChange(of: live.newlyHeld) { _, _ in capture.heldByStudio(live.takeHeld()) }
        .onChange(of: live.gaps) { _, gaps in guide.update(gaps) }
        // Read again when the run is made, the gaps change, or ten more photographs are in.
        .task(id: "\(app.run?.runID ?? "") \(capture.taken / 10) \(live.gaps.map(\.id))") {
            guard let client = app.client, let project = app.run?.projectID,
                  let got = try? await client.previewData(projectID: project) else { return }
            preview = got
            footprint = TopDownMap.footprint(got.points?.xyz ?? [], most: 600)
        }
        .task { await driveMarkers() }
        .task(id: "\(guide.gaps.isEmpty) \(capture.taken / 10)") {
            guard !app.guided, guide.gaps.isEmpty, let client = app.client, let project = app.run?.projectID else {
                advice = nil
                return
            }
            if let got = try? await client.advice(projectID: project) { advice = got.items.first { $0.short != nil } }
        }
        .alert(capture.note ?? "", isPresented: Binding(get: { capture.note != nil }, set: { if !$0 { capture.note = nil } })) {
            Button("OK") { capture.note = nil }
        }
    }

    // MARK: Parts

    private var cameraRefused: some View {
        VStack(spacing: 14) {
            Image(systemName: "camera.fill").font(.largeTitle).foregroundStyle(Ink.warn)
            Text(CameraAccess.refusedWords).multilineTextAlignment(.center)
            Button {
                if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
            } label: { PrimaryLabel(title: "Open Settings", icon: "gear") }
        }
        .foregroundStyle(.white)
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Ink.bg)
    }

    /// What is wrong, in one line each: the room being looked for, the phone's heat, the last failure.
    @ViewBuilder private var statusLines: some View {
        if capture.relocalisation.looking {
            status("Hold the phone toward where you were: finding the room again.")
        }
        if let hot = capture.heat.words { status(hot) }
        if let line = StatusLine.of(captureError: capture.lastError, queueError: queue.lastError,
                                    pairingLost: queue.pairingLost, freeBytes: capture.freeBytes,
                                    waiting: queue.waiting + queue.waitingElsewhere, keyChanged: queue.keyChanged) {
            status(line.text)
            if line.pairAgain {
                Button { app.pairAnother() } label: { PrimaryLabel(title: "Pair again", icon: "qrcode") }
            }
        }
        if let wait = queue.mobileWait {
            MobileWaitCard(wait: wait) { queue.sendNowOverMobile() }
                .dynamicTypeSize(...Self.largestControlType)
        }
        if let message = app.message { status(message) }
        if app.saving { status("Saving the last photograph…") }
        if !safetySeen {
            Button { safetySeen = true } label: { status(CaptureLegend.safety + " Tap to dismiss.") }
                .buttonStyle(.plain)
        }
    }

    private func status(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Ink.warn)
            Text(text).font(.footnote.weight(.semibold))
            Spacer(minLength: 0)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, 14).padding(.vertical, 8)
        .background(.black.opacity(0.72), in: RoundedRectangle(cornerRadius: 14))
        .accessibilityElement(children: .combine)
    }

    private static let largestControlType = DynamicTypeSize.large

    /// Where to stand for a gap and what to face from there; nil when no place is known to be safe.
    private func stand(_ gap: GapItem, in view: ARSCNView, at now: TimeInterval) -> (place: SIMD3<Float>, aim: SIMD3<Float>)? {
        let floor = preview?.floorZ.map(Float.init)
        let index = markers.viewpoint(of: gap, now: now) { i in
            guard let spot = GapGeometry.stand(at: gap.viewpoints[i], floor: floor),
                  let eye = GapItem.arkit(fromStudio: [gap.viewpoints[i].position.x, gap.viewpoints[i].position.y,
                                                       gap.viewpoints[i].position.z]) else { return true }
            let reach = simd_distance(eye, spot.aim)
            return view.scene.rootNode.hitTestWithSegment(from: SCNVector3(eye.x, eye.y, eye.z),
                                                          to: SCNVector3(spot.aim.x, spot.aim.y, spot.aim.z), options: nil)
                .contains { hit in
                    !markers.holds(hit.node) && simd_distance(SIMD3<Float>(hit.worldCoordinates), eye) < reach - max(0.3, gap.radius)
                }
        }
        var seenFrom: SIMD3<Float>?
        var planes: [FloorPlane] = []
        if !gap.sendsViewpoints {
            if let preview, let seer = GapGeometry.camera(for: gap, among: preview.cameras), let at = seer.centre {
                seenFrom = GapItem.arkit(fromStudio: [at.x, at.y, at.z])
            }
            planes = view.session.currentFrame?.anchors.compactMap { ($0 as? ARPlaneAnchor).flatMap(FloorPlane.init) } ?? []
        }
        return StandingPlace.of(gap: gap, viewpoint: index, floor: floor, seenFrom: seenFrom,
                                phoneY: view.session.currentFrame?.camera.transform.columns.3.y ?? 0,
                                planes: planes, scanned: { capture.veil.hasMesh(at: $0) })
    }

    /// Ten times a second: the labels' distances, the ring's fill and the path to it. The objects themselves
    /// are anchored in the scene and drawn by it.
    private func driveMarkers() async {
        while !Task.isCancelled {
            if let view = holder.view, let frame = view.session.currentFrame {
                if markers.root.parent == nil { view.scene.rootNode.addChildNode(markers.root) }
                let target = capture.relocalisation.looking ? nil : guide.target.flatMap { app.isInRoom($0) ? $0 : nil }
                let spot = target.flatMap { stand($0, in: view, at: frame.timestamp) }
                let phone = frame.camera.transform.columns.3
                let planes = frame.anchors.compactMap { ($0 as? ARPlaneAnchor).flatMap(FloorPlane.init) }
                let pathClear = spot.map { spot in
                    FloorPath.clear(from: SIMD2(phone.x, phone.z), to: spot.place, phoneY: phone.y,
                                    floors: { FloorPath.heights(at: $0, planes: planes) })
                } ?? false
                markers.update(gap: target, closed: guide.closed, place: spot?.place, aim: spot?.aim,
                               pathClear: pathClear, camera: frame.camera.transform, reduceMotion: reduceMotion)
            }
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
        markers.clear()
    }

    private func mapContent() -> LiveMapContent {
        var earlier: [[CGPoint]] = []
        var floor: [CGPoint] = []
        if let preview {
            // Only what was photographed in this world lies where "you" are.
            let ours = preview.cameras.filter { app.runsInThisWorld.contains($0.runId) && $0.runId != app.run?.runID }
            earlier = Dictionary(grouping: ours.sorted { $0.photoId < $1.photoId }, by: \.runId).values
                .map { $0.compactMap { c in c.centre.map { CGPoint(x: $0.x, y: $0.y) } } }
            if preview.cameras.allSatisfy({ app.runsInThisWorld.contains($0.runId) }) { floor = footprint }
        }
        return LiveMapContent(footprint: floor, earlier: earlier, track: capture.track,
                              gaps: LiveMapContent.marks(guide.gaps, target: guide.target?.id, closed: guide.closed,
                                                         inRoom: app.isInRoom),
                              you: capture.standing)
    }

    private var floorMap: some View {
        GeometryReader { geo in
            if let frame = MiniMapLayout.frame(screen: geo.size, stripBottom: stripBottom, expanded: mapLarge) {
                LiveMapView(content: mapContent, large: frame.width > MiniMapLayout.inset,
                            tap: { mapLarge.toggle() }, headingUp: $headingUp)
                    .frame(width: frame.width, height: frame.height)
                    .position(x: frame.midX, y: frame.midY)
            }
        }
    }

    private var closeButton: some View {
        Button { endRun() } label: { Image(systemName: "xmark").frame(width: 36, height: 36) }.glass(circle: true)
            .disabled(app.openingRun)
            .accessibilityLabel("End")
    }

    private var topBar: some View {
        HStack(spacing: 8) {
            closeButton
            HStack(spacing: 8) {
                TimelineView(.periodic(from: .now, by: 0.5)) { tick in
                    let dot = TrackDot.of(lastFrame: capture.lastFrame, now: tick.date, limited: capture.limited)
                    HStack(spacing: 8) {
                        Circle().fill(dot == .good ? Ink.truth : dot == .limited ? Ink.warn : Ink.error)
                            .frame(width: 7, height: 7)
                        Text(dot == .noFrames ? "NO VIEW" : dot == .limited ? capture.trackingText : "TRK")
                    }
                }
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
            Button { mapOn.toggle() } label: {
                Image(systemName: mapOn ? "map.fill" : "map").font(.footnote.weight(.bold)).frame(width: 36, height: 36)
            }
            .glass(circle: true)
            .accessibilityLabel(mapOn ? "Hide the floor map" : "Show the floor map")
            Button { if showDebug { showDebug = false } else { legend = true } } label: {
                Text("i").font(.callout.monospaced().weight(.bold)).frame(width: 36, height: 36)
            }
            .glass(circle: true)
            .accessibilityLabel("What is on this screen")
        }
        .sheet(isPresented: $legend) { CaptureLegend(depth: capture.hasDepth) { showDebug = true } }
    }

    /// One line under the top bar: "Slower", else that the run is held, else the height hint, else the
    /// Studio's next gap.
    @ViewBuilder private var hintLine: some View {
        // The gap the pin and the map show: one state, so the three never disagree.
        let gap = app.guided ? nil : guide.target ?? guide.gaps.first
        let held = capture.hint == .slower ? nil : queue.heldCurrent
        // With no gap to point at, the advice's own few words.
        let tip = app.guided || gap != nil ? nil : advice
        if capture.hint != nil || held != nil || gap != nil || tip != nil {
            Button { if let id = gap?.id ?? tip?.id { opened = opened == id ? nil : id } } label: { VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    if let held {
                        Text(held).font(.footnote.weight(.semibold)).foregroundStyle(Ink.warn)
                    } else if let hint = capture.hint {
                        Text(hint.text).font(.footnote.weight(.semibold)).foregroundStyle(Ink.warn)
                    } else if let gap {
                        let done = guide.closed && gap.id == guide.target?.id
                        Text(done ? "CLOSED" : "NEXT").font(.caption2.monospaced().weight(.semibold)).tracking(2)
                            .foregroundStyle(done ? Ink.truth : Ink.new)
                        Text(gap.short).font(.footnote.weight(.semibold))
                    } else if let tip, let short = tip.short {
                        Text("NEXT").font(.caption2.monospaced().weight(.semibold)).tracking(2).foregroundStyle(Ink.new)
                        Text(short).font(.footnote.weight(.semibold))
                    }
                    Spacer(minLength: 0)
                }
                if held == nil, capture.hint == nil, let gap, opened == gap.id {
                    let lines = gap.lines
                    // The strip's own words are not said twice.
                    if lines.title != gap.short { Text(lines.title).font(.footnote.weight(.semibold)) }
                    if let what = lines.instruction { Text(what).font(.footnote) }
                    if let place = lines.place { Text(place).font(.caption).foregroundStyle(.white.opacity(0.75)) }
                    if let why = lines.why { Text(why).font(.caption).foregroundStyle(.white.opacity(0.75)) }
                }
                if held == nil, capture.hint == nil, let tip, opened == tip.id {
                    Text(tip.title).font(.footnote.weight(.semibold))
                    Text(tip.do).font(.footnote)
                    Text(tip.why).font(.caption).foregroundStyle(.white.opacity(0.75))
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14).padding(.vertical, 8).frame(maxWidth: .infinity, alignment: .leading)
            .background(.ultraThinMaterial.opacity(0.85), in: RoundedRectangle(cornerRadius: 16))
            .contentShape(Rectangle()) }
            .buttonStyle(.plain)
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
        let ok = Level.off(roll: capture.roll) < 2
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
        return Button { showKey(for: 5) } label: { Group {
            if keyShown {
                HStack(spacing: 12) {
                    swatch(0.55, "dark · not seen")
                    swatch(0.30, "half · seen once")
                    swatch(0, "clear · done")
                }
                .dynamicTypeSize(...DynamicTypeSize.xLarge)
            } else {
                HStack(spacing: 12) {
                    if capture.hasDepth { HStack(spacing: 6) {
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
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("\(capture.donePercent) percent of the room seen twice") }
                    Text("\(capture.taken) photos")
                    if app.isDemo {
                        Text(DemoWords.notSent).foregroundStyle(Ink.warn)
                    } else {
                        HStack(spacing: 4) { Image(systemName: "checkmark.circle.fill").foregroundStyle(Ink.truth); Text("\(confirmed)") }
                            .accessibilityElement(children: .ignore).accessibilityLabel("\(confirmed) confirmed")
                        HStack(spacing: 4) { Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Ink.warn); Text("\(held)") }
                            .accessibilityElement(children: .ignore).accessibilityLabel("\(held) held")
                        if app.queue.waiting > 0 {
                            let kept = Prefs.uploadLater || app.queue.currentWaits
                            Text(app.queue.currentWaits ? "\(app.queue.waiting) for Wi-Fi"
                                 : Prefs.uploadLater ? "\(app.queue.waiting) stored" : "\(app.queue.waiting) waiting")
                                .foregroundStyle(kept ? .white.opacity(0.8) : Ink.warn)
                        }
                    }
                    if capture.freeBytes < CaptureController.warnBelowBytes {
                        Text(ByteCountFormatter.string(fromByteCount: capture.freeBytes, countStyle: .file) + " free").foregroundStyle(Ink.error)
                    }
                }
            }
        }
        .font(.footnote.monospacedDigit().weight(.semibold))
        .lineLimit(1).minimumScaleFactor(0.75)
        // Gauges over the view: they grow a little and then stay one line.
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .padding(.horizontal, 14).frame(height: 40).glass() }
        .buttonStyle(.plain)
        .padding(.bottom, 6)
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
                Text(guide.closed ? "CLOSED" : guide.target?.tag.uppercased() ?? "GAP")
                    .font(.caption2.monospaced().weight(.semibold)).tracking(2)
                    .foregroundStyle(guide.closed ? Ink.truth : Ink.new)
                Spacer()
                Text("\(guide.done) closed of \(guide.done + live.gaps.count)").font(.caption2.monospaced()).foregroundStyle(Ink.dim)
                Button("Skip") { guide.skip(live.gaps) }.font(.footnote.weight(.semibold))
                    .padding(.horizontal, 12).frame(height: 26).background(.black.opacity(0.35), in: Capsule())
            }
            if let g = guide.target {
                if !app.isInRoom(g) {
                    Text("No marker in the room for this one: find it by the picture.")
                        .font(.footnote).foregroundStyle(Ink.warn).fixedSize(horizontal: false, vertical: true)
                    if let centre = g.studioCentre, let preview, let project = app.run?.projectID,
                       let camera = GapGeometry.camera(for: g, among: preview.cameras) {
                        GapPicture(projectID: project, camera: camera, centre: centre, radius: Double(g.radius), height: 120,
                                   outline: g.outline, closes: g.outlineCloses)
                    }
                }
                Text(g.title).font(.subheadline.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                if let i = g.lines.instruction {
                    Text(i).font(.footnote).foregroundStyle(Ink.dim).fixedSize(horizontal: false, vertical: true)
                }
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
            .frame(minHeight: 28)
            .opacity(recording ? 0 : 1)
            // Side by side while they fit; at large text the two controls go under the shutter.
            ViewThatFits(in: .horizontal) {
                HStack {
                    rateButton
                    Spacer(minLength: 8)
                    shutter
                    Spacer(minLength: 8)
                    endButton
                }
                VStack(spacing: 10) {
                    shutter
                    ViewThatFits(in: .horizontal) {
                        HStack {
                            rateButton
                            Spacer(minLength: 8)
                            endButton
                        }
                        VStack(spacing: 8) {
                            rateButton
                            endButton
                        }
                    }
                }
            }
            .padding(.horizontal, 16)
        }
        .padding(.bottom, 8)
    }

    private var rateButton: some View {
        Button {
            capture.rate = capture.rate == 2 ? 0.5 : capture.rate == 0.5 ? 1 : 2
        } label: {
            Label("\(capture.rate, specifier: "%g") / s", systemImage: "speedometer")
                .font(.footnote.monospaced().weight(.semibold))
                .lineLimit(1).fixedSize()
                .padding(.horizontal, 12).padding(.vertical, 8).frame(minWidth: 64, minHeight: 44)
        }
        .glass()
        .accessibilityLabel("Video takes up to \(String(format: "%g", capture.rate)) frames a second")
    }

    private var endButton: some View {
        Button { endRun() } label: {
            Label("End", systemImage: "stop.circle").font(.subheadline.weight(.bold))
                .lineLimit(1).fixedSize()
                .padding(.horizontal, 12).padding(.vertical, 8).frame(minWidth: 64, minHeight: 44)
        }
        .glass()
        .disabled(app.openingRun)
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
                Circle().stroke(markers.inPosition ? Ink.truth : .white, lineWidth: markers.inPosition ? 6 : 4)
                    .frame(width: 78, height: 78)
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
        .accessibilityValue(markers.inPosition ? "In position for the gap" : "")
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

    #if DEBUG
    /// For simulator checks: `-legend` opens the "i" sheet, `-openNext` the whole text of the NEXT line and
    /// `-endCapture` ends the capture after six seconds.
    private func debugArguments() {
        let args = ProcessInfo.processInfo.arguments
        if args.contains("-legend") { legend = true }
        Task {
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if args.contains("-openNext") { opened = live.gaps.first?.id ?? advice?.id }
            guard args.contains("-endCapture") else { return }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            endRun()
        }
    }
    #endif

    /// End never waits: the queue sends what is left and ends the run at the Studio by itself.
    private func endRun() {
        recording = false
        capture.auto = false
        Task { await app.endRun(dropUnsent: false) }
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
    /// The Studio's open gaps as the guide has them: the strip, the pin and the map all read from here.
    var gaps: [GapItem] { latest }
    /// Whether the room's mesh lies between the phone and the gap; tested a few times a second, not per frame.
    var blocked = false
    var blockedAt: TimeInterval = 0

    private var wanted: String?
    private var placed: (GapItem) -> Bool = { _ in true }

    func begin(with gaps: [GapItem], first: String? = nil, placed: @escaping (GapItem) -> Bool = { _ in true }) {
        objectWillChange.send()
        latest = gaps; skipped = []; done = 0; wanted = first; self.placed = placed
        pick(gaps)
    }

    func update(_ gaps: [GapItem]) {
        objectWillChange.send()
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
        let open = gaps.filter { $0.centre != nil && !skipped.contains($0.id) }
        target = open.first { $0.id == wanted } ?? open.first(where: placed) ?? open.first
        blocked = false
    }
}

/// The gap's words and distance. In view they stand on the pin's leader; out of view they sit by a double
/// chevron at the screen's edge, so it is not taken for the triangle that means "not shot".
struct GapOverlay: View {
    @ObservedObject var guide: GapGuide
    let holder: ARViewHolder
    let markers: GapMarkers
    /// Where the NEXT strip ends, in the safe area: the label stays under it.
    let below: CGFloat
    let inRoom: (GapItem) -> Bool

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30)) { _ in
            Canvas { gc, size in
                guard !guide.closed, let g = guide.target, inRoom(g), let c = g.centre, let view = holder.view,
                      let frame = view.session.currentFrame else { return }
                let camT = frame.camera.transform
                let cam = SIMD3<Float>(camT.columns.3.x, camT.columns.3.y, camT.columns.3.z)
                let inFront = (camT.inverse * SIMD4<Float>(c, 1)).z < 0
                let p = view.projectPoint(SCNVector3(c.x, c.y, c.z))
                let pt = CGPoint(x: CGFloat(p.x), y: CGFloat(p.y))
                let margin: CGFloat = 40
                if inFront, pt.x > margin, pt.x < size.width - margin, pt.y > 140, pt.y < size.height - 260 {
                    guard let a = markers.labelAnchor else { return }
                    let q = view.projectPoint(SCNVector3(a.x, a.y, a.z))
                    let words = resolved(g, distance: simd_distance(cam, c), in: gc, size: size)
                    let at = GapGeometry.labelAbove(CGPoint(x: CGFloat(q.x), y: CGFloat(q.y)), label: words.box,
                                                    width: size.width, top: below + 70, bottom: size.height - 240)
                    plate(words, at: at, border: markers.inPosition ? Ink.truth : Ink.warn, in: gc)
                    return
                }
                let e = GapGeometry.edge(toward: pt, behind: !inFront, in: size, inset: CGSize(width: margin, height: 200))
                var chevrons = Path()
                for x in [CGFloat(-9), 4] {
                    chevrons.move(to: CGPoint(x: x, y: -11)); chevrons.addLine(to: CGPoint(x: x + 9, y: 0))
                    chevrons.addLine(to: CGPoint(x: x, y: 11))
                }
                let placed = chevrons.applying(CGAffineTransform(rotationAngle: e.angle))
                    .applying(CGAffineTransform(translationX: e.point.x, y: e.point.y))
                let round = { (width: CGFloat) in StrokeStyle(lineWidth: width, lineCap: .round, lineJoin: .round) }
                gc.stroke(placed, with: .color(.black.opacity(0.5)), style: round(8))
                gc.stroke(placed, with: .color(Ink.warn), style: round(5))
                let words = resolved(g, distance: simd_distance(cam, c), in: gc, size: size)
                let at = GapGeometry.labelCentre(arrow: e.point, angle: e.angle, label: words.box, in: size)
                plate(words, at: at, border: Ink.warn, in: gc)
            }
        }
        .allowsHitTesting(false)
    }

    private func resolved(_ gap: GapItem, distance: Float, in gc: GraphicsContext, size: CGSize)
        -> (text: GraphicsContext.ResolvedText, box: CGSize) {
        let text = gc.resolve(Text(ArrowWords.gap(gap, distance: distance)).font(.footnote.weight(.semibold))
            .foregroundColor(.white))
        let fits = text.measure(in: CGSize(width: ArrowLabelLayout.widest(in: size.width), height: size.height))
        return (text, CGSize(width: fits.width + 20, height: fits.height + 12))
    }

    private func plate(_ words: (text: GraphicsContext.ResolvedText, box: CGSize), at: CGPoint, border: Color,
                       in gc: GraphicsContext) {
        let rect = CGRect(x: at.x - words.box.width / 2, y: at.y - words.box.height / 2,
                          width: words.box.width, height: words.box.height)
        let shape = Path(roundedRect: rect, cornerRadius: 12)
        gc.fill(shape, with: .color(.black.opacity(0.72)))
        gc.stroke(shape, with: .color(border.opacity(0.8)), lineWidth: 1.5)
        gc.draw(words.text, in: rect.insetBy(dx: 10, dy: 6))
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
                    ArrowLabelLayout(arrow: CGPoint(x: e.x - dx * 34, y: e.y - dy * 34), angle: a) {
                        Text(ArrowWords.unseen).font(.footnote.weight(.semibold)).foregroundStyle(.white)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.horizontal, 10).padding(.vertical, 6)
                            .background(.black.opacity(0.7), in: RoundedRectangle(cornerRadius: 12))
                    }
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

extension FloorPlane {
    init?(_ anchor: ARPlaneAnchor) {
        guard anchor.alignment == .horizontal else { return nil }
        var isFloor = false, isUnclassified = false
        switch anchor.classification {
        case .floor: isFloor = true
        case .none: isUnclassified = true
        default: break
        }
        // The outline is given about the anchor's origin, in its own plane.
        self.init(transform: anchor.transform, boundary: anchor.geometry.boundaryVertices,
                  isFloor: isFloor, isUnclassified: isUnclassified)
    }
}
