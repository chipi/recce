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
    @State private var showAll = false
    @State private var adding: AddPhotosView.Purpose?
    @State private var settings = false
    @State private var results: ProjectSummary?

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
        .task(id: "\(project?.updatedAt ?? "")|\(app.unreachable == nil)") {
            await read()
            await follow()
        }
        .onAppear { if let project { app.choose(project) } }
        .sheet(isPresented: $settings) { SettingsView().environmentObject(app) }
        .sheet(item: $adding, onDismiss: { Task { await app.refreshProject() } }) {
            AddPhotosView(purpose: $0).environmentObject(app).environmentObject(sends)
        }
        .fullScreenCover(item: $results) { ResultsView(project: $0).environmentObject(app) }
    }

    private func content(_ project: ProjectSummary) -> some View {
        let blocks = ProjectBlocks(
            project: project, detail: detail, phone: phone, size: size, send: app.isDemo ? nil : sends.record.map(\.state),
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
            nextBlock(blocks, project)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
    }

    @ViewBuilder private func resultsBlock(_ blocks: ProjectBlocks, _ project: ProjectSummary) -> some View {
        heading("Results")
        switch blocks.results {
        case .noFullPass:
            if let job = blocks.job {
                jobLine(job)
            } else {
                Text(ProjectBlocks.noPassWords).font(.footnote).foregroundStyle(Ink.dim)
            }
        case .view(let line, let made, let outOfDate):
            VStack(alignment: .leading, spacing: 8) {
                if let line { Text(line).font(.subheadline) }
                if let mark = blocks.mark {
                    Label(mark.words, systemImage: mark.symbol).font(.footnote.weight(.semibold))
                        .foregroundStyle(mark.colour)
                }
                if let made { Text(made).font(.footnote).foregroundStyle(Ink.dim) }
                if let outOfDate {
                    Label(outOfDate, systemImage: "exclamationmark.triangle").font(.footnote).foregroundStyle(Ink.warn)
                }
                if let job = blocks.job { jobLine(job) }
                Button { results = project } label: {
                    Label("View results", systemImage: "cube.transparent")
                        .font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 50)
                        .background(Ink.raised, in: Capsule())
                }
                .buttonStyle(.plain)
                .disabled(app.unreachable != nil)
                .opacity(app.unreachable == nil ? 1 : 0.5)
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Ink.panel, in: RoundedRectangle(cornerRadius: 22))
            .overlay(RoundedRectangle(cornerRadius: 22).stroke(Ink.line))
        }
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

    private func jobLine(_ job: ProjectBlocks.Job) -> some View {
        Label(job.text, systemImage: job.failed ? "exclamationmark.triangle" : "clock")
            .font(.footnote.monospacedDigit())
            .foregroundStyle(job.failed ? Ink.error : Ink.dim)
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
        await readNext()
    }
}
