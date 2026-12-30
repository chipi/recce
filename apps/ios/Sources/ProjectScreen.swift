import SwiftUI

/// One project: its results, the three ways to add to it and what the phone still holds of it.
struct ProjectScreen: View {
    let projectID: String
    @ObservedObject var queue: UploadQueue
    @EnvironmentObject var app: AppState
    @EnvironmentObject var sends: SendCoordinator
    @Environment(\.dynamicTypeSize) private var type
    @AppStorage(Prefs.rateKey) private var rate = 1.0
    @State private var detail: ProjectDetail?
    @State private var phone: PhoneSummary?
    @State private var size: SizeState?
    @State private var advice: Advice?
    @State private var gaps: [GapItem] = []
    @State private var preview: PreviewData?
    @State private var nextPass: NextPass?
    @State private var asking: PassAsk?
    @State private var showAll = false
    @State private var adding: AddPhotosView.Purpose?
    @State private var settings = false
    @State private var results: ProjectSummary?
    @State private var plan: ProjectSummary?
    @StateObject private var passes = PassSender()
    /// Counts what was asked for, so that a pass started from here is followed.
    @State private var asked = 0

    private var project: ProjectSummary? {
        app.projects.first { $0.id == projectID } ?? (app.project?.id == projectID ? app.project : nil)
    }

    var body: some View {
        ScrollView {
            if let project { content(project) }
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await app.loadProjects(); await read() }
        .task(id: "\(project?.updatedAt ?? "")|\(app.unreachable == nil)|\(asked)") {
            await read()
            await follow()
            await awaitBlock()
        }
        .onAppear { if let project { app.choose(project) } }
        .onDisappear { passes.cancel() }
        .sheet(isPresented: $settings) { SettingsView().environmentObject(app) }
        .sheet(item: $adding, onDismiss: { Task { await app.refreshProject() } }) {
            AddPhotosView(purpose: $0).environmentObject(app).environmentObject(sends)
        }
        .fullScreenCover(item: $results) { ResultsView(project: $0).environmentObject(app) }
        .fullScreenCover(item: $plan) { ResultsView(project: $0, plan: true).environmentObject(app) }
        .alert(asking?.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }),
               presenting: asking) { wanted in
            Button(wanted.yes) { ask(wanted) }
            Button("Cancel", role: .cancel) {}
        } message: { Text($0.message) }
    }

    private func content(_ project: ProjectSummary) -> some View {
        let blocks = ProjectBlocks(
            project: project, detail: detail, phone: phone, size: size, send: app.isDemo ? nil : sends.state,
            waiting: queue.waitingByProject(), keptVideos: app.isDemo ? (0, 0) : sends.keptVideos(projectID: project.id),
            reachable: app.unreachable == nil, busy: app.busy)
        return VStack(alignment: .leading, spacing: 16) {
            ProjectPicture(project: project, ratio: 16.0 / 9)
                .clipShape(RoundedRectangle(cornerRadius: 22))
            VStack(alignment: .leading, spacing: 4) {
                Text(project.name).font(.title.weight(.heavy)).accessibilityAddTraits(.isHeader)
                Text(blocks.header).font(.footnote).foregroundStyle(Ink.dim)
            }
            if let line = StatusLine.of(captureError: nil, queueError: queue.lastError, pairingLost: queue.pairingLost,
                                        freeBytes: Prefs.freeBytes(), waiting: queue.waiting + queue.waitingElsewhere,
                                        keyChanged: queue.keyChanged) {
                Label(line.text, systemImage: "exclamationmark.triangle.fill").font(.footnote).foregroundStyle(Ink.warn)
                if line.pairAgain {
                    Button { app.pairAnother() } label: { PrimaryLabel(title: "Pair again", icon: "qrcode") }
                }
            }
            MessageLine(text: app.unreachable)
            if app.message != app.unreachable { MessageLine(text: app.message) }
            MessageLine(text: app.catalogNotice)
            if !app.isDemo { WaitingCards(queue: queue, sends: sends) }
            resultsBlock(blocks, project)
            addBlock(blocks)
            if !blocks.onThisPhone.isEmpty {
                heading("On this phone")
                ForEach(blocks.onThisPhone) { line in
                    Button {
                        if line.opens == .send { adding = .status } else { settings = true }
                    } label: { PhoneLine(text: line.text) }
                        .buttonStyle(.plain)
                }
            }
            switch NextBlock(nextPass, hasPass: blocks.results != .noFullPass) {
            case .capture:
                nextBlock(blocks, project)
            case .reading:
                heading("Before the next pass")
                Label("Reading the last pass…", systemImage: "clock").font(.subheadline).foregroundStyle(Ink.dim)
            case .beforeNextPass(let block):
                beforeNext(block, blocks)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
    }

    @ViewBuilder private func resultsBlock(_ blocks: ProjectBlocks, _ project: ProjectSummary) -> some View {
        heading("Results")
        ResultsBlock(blocks: blocks, sending: passes.sending, said: passes.message,
                     reachable: app.unreachable == nil, view: { results = project }) { ask($0) }
    }

    private func ask(_ wanted: PassAsk) {
        guard let client = app.client else { return }
        passes.begin(wanted, projectID: projectID, to: client) { read in
            if let read { phone = read }
            asked += 1
        }
    }

    private func beforeNext(_ block: NextPass, _ blocks: ProjectBlocks) -> some View {
        let offer = NextBlock.fullPass(blocks.starts)
        return BeforeNextPass(
            block: block, guided: Set(gaps.filter { $0.studioCentre != nil }.map(\.id)), canStart: blocks.canStart,
            fullPass: offer,
            capture: { Task { await app.startCapture() } },
            photographs: { app.catalogNotice = nil; adding = .photographs },
            start: { if let offer { asking = .start(offer, seen: blocks.seen) } },
            show: { gap in Task { await app.startCapture(guided: true, gap: gap) } },
            open: { plan = project }
        ) { NextPicture(projectID: projectID, picture: $0) }
    }

    @ViewBuilder private func addBlock(_ blocks: ProjectBlocks) -> some View {
        heading("Add to this project")
        // Three across until the words no longer fit.
        let layout = type.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 10))
            : AnyLayout(HStackLayout(spacing: 10))
        layout {
            way("Capture", "camera.viewfinder", primary: true) { Task { await app.startCapture() } }
            way("Photographs", "photo.on.rectangle") { app.catalogNotice = nil; adding = .photographs }
                .disabled(app.isDemo).opacity(app.isDemo ? 0.5 : 1)
            way("Video", "video") { app.catalogNotice = nil; adding = .videos }
                .disabled(app.isDemo).opacity(app.isDemo ? 0.5 : 1)
        }
        .disabled(!blocks.canStart)
        .opacity(blocks.canStart ? 1 : 0.5)
        Text("Capture: a frame every 15 cm or 10° · up to \(rate, specifier: "%g") a second")
            .font(.caption).foregroundStyle(Ink.dim)
        if app.isDemo { Text(DemoWords.needsStudio).font(.caption).foregroundStyle(Ink.dim) }
    }

    private func way(_ title: String, _ icon: String, primary: Bool = false,
                     action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 8) {
                Image(systemName: icon).font(.title2)
                Text(title).font(.subheadline.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.7)
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, minHeight: 84)
            .background(primary ? Ink.accent : Ink.raised, in: RoundedRectangle(cornerRadius: 22))
            .foregroundStyle(primary ? Ink.onAccent : .white)
        }
        .buttonStyle(.plain)
    }

    @ViewBuilder private func nextBlock(_ blocks: ProjectBlocks, _ project: ProjectSummary) -> some View {
        if let next = NextCapture(
            advice: advice, gaps: gaps, hasPass: blocks.results != .noFullPass,
            lastAdded: detail?.runs.compactMap({ ProjectBlocks.date($0.startedAt) }).max(), all: showAll) {
            heading("Next capture")
            Text(next.source).font(.caption).foregroundStyle(Ink.dim)
            ForEach(next.advice) { AdviceCard(item: $0) }
            ForEach(Array(next.gaps.enumerated()), id: \.element.id) {
                GapCard(projectID: project.id, number: $0.offset + 1, gap: $0.element, preview: preview,
                        canShow: blocks.canStart)
            }
            if next.cut {
                Button { showAll.toggle() } label: {
                    Text(showAll ? "Show fewer" : "Show all (\(next.total))").font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 50)
                        .background(Ink.raised, in: Capsule())
                }
                .buttonStyle(.plain)
            }
        }
    }

    private func heading(_ text: String) -> some View {
        Text(text).font(.title3.weight(.bold)).accessibilityAddTraits(.isHeader)
    }

    /// While a pass runs, its progress is read again; when it ends, the list and its mark are.
    private func follow() async {
        var ran = false
        while phone?.running == true {
            ran = true
            do { try await Task.sleep(for: .seconds(10)) } catch { return }
            await read()
        }
        if ran { await app.refreshProject() }
    }

    /// What to photograph next: nothing is shown of what the Studio does not answer.
    private func readNext() async {
        guard let client = app.client else { return }
        if let got = try? await client.advice(projectID: projectID) { advice = got }
        guard let got = try? await client.gapList(projectID: projectID) else { return }
        gaps = got
        // The pictures of the places need the cameras; a project with no gaps is not read for them.
        if !got.isEmpty, let cameras = try? await client.previewData(projectID: projectID) { preview = cameras }
    }

    /// What the list does not say: the runs, a finished pass in short and what to photograph next.
    private func read() async {
        guard let client = app.studio else { return }
        if let got = try? await client.detail(projectID: projectID) { detail = got }
        // A Studio without that route still has the advice.
        guard let got = try? await client.phoneSummary(projectID: projectID) else { return await readNext() }
        phone = got
        if got.pass != nil, let state = try? await client.size(projectID: projectID) { size = state }
        // An older Studio has no such route: "Next capture" stays.
        nextPass = got.pass == nil ? nil : try? await app.client?.nextPass(projectID: projectID)
        await readNext()
    }

    /// While the Studio reads the pass, it is asked again.
    private func awaitBlock() async {
        while let client = app.client, nextPass?.state == "computing" {
            do { try await Task.sleep(for: .seconds(nextPass?.retryAfterS ?? 10)) } catch { return }
            nextPass = try? await client.nextPass(projectID: projectID)
        }
    }
}
