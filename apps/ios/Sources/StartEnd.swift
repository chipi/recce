import SwiftUI

/// Capture comes first: the paired Studio and the project sit above the button, each a tap away.
struct StartView: View {
    @EnvironmentObject var app: AppState
    @EnvironmentObject var sends: SendCoordinator
    @State private var picking = false
    @State private var studio = false
    @State private var settings = false
    @State private var adding: AddPhotosView.Purpose?
    @State private var results: ProjectSummary?
    @AppStorage(Prefs.rateKey) private var rate = 1.0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                Text("CAPTURE").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
                Text("Ready when you are").font(.largeTitle.weight(.heavy)).padding(.bottom, 12)
                Button { studio = true } label: {
                    card {
                        Circle().fill(Ink.truth).frame(width: 9, height: 9)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(app.studioName ?? "Studio").font(.headline)
                            // The catalog is what the person needs to know; the address gives way to it.
                            HStack(spacing: 0) {
                                if let catalog = app.catalog?.name {
                                    Text(catalog).font(.footnote.weight(.semibold)).foregroundStyle(Ink.dim)
                                        .lineLimit(1).layoutPriority(1)
                                    Text(" · ").font(.footnote).foregroundStyle(Ink.dim).layoutPriority(1)
                                }
                                Text(app.address ?? "").font(.footnote.monospaced()).foregroundStyle(Ink.dim)
                                    .lineLimit(1).truncationMode(.middle)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
                Button { picking = true } label: {
                    card {
                        VStack(alignment: .leading, spacing: 3) {
                            Text("PROJECT").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
                            Text(app.project?.name ?? "A new project, named for today").font(.headline)
                            if let n = app.project?.photoCount { Text("\(n) photographs").font(.footnote).foregroundStyle(Ink.dim) }
                        }
                    }
                }
                Button {
                    Task { await app.startCapture() }
                } label: {
                    Text("Start capture").font(.headline).frame(maxWidth: .infinity).frame(height: 54)
                        .background(Ink.accent, in: Capsule()).foregroundStyle(Color(red: 0.02, green: 0.07, blue: 0.12))
                }
                .disabled(app.busy)
                .padding(.top, 16)
                Text("Video: a frame every 15 cm or 10° · up to \(rate, specifier: "%g") a second")
                    .font(.footnote).foregroundStyle(Ink.dim).frame(maxWidth: .infinity)
                add("Add photographs", .photographs)
                add("Add video", .videos)
                if let project = app.project {
                    Button { results = project } label: {
                        ResultsLabel(entry: ResultsEntry(project))
                            .font(.headline).frame(maxWidth: .infinity).frame(height: 54)
                            .background(Color(red: 0.106, green: 0.125, blue: 0.161), in: Capsule())
                    }
                    .disabled(ResultsEntry(project) != .open)
                    .padding(.top, 8)
                }
                if let record = sends.record {
                    Button { adding = .status } label: {
                        Text(record.startLine).font(.footnote.monospacedDigit()).foregroundStyle(Ink.dim)
                            .frame(maxWidth: .infinity)
                    }
                }
                MessageLine(text: app.message ?? app.catalogNotice)
            }
            .padding(.horizontal, 20)
            .padding(.top, 24)
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
        #if DEBUG
        .onAppear { if ProcessInfo.processInfo.arguments.contains("-addPhotographs") { adding = .photographs } }
        #endif
        .toolbar { ToolbarItem(placement: .topBarTrailing) { Button("Settings") { settings = true } } }
        .task {
            await app.refreshProject()
            #if DEBUG
            // `-showProjects` and `-showResults` open the list or the first project's results, for simulator checks.
            let args = ProcessInfo.processInfo.arguments
            if args.contains("-showProjects") { picking = true }
            if args.contains("-showResults") {
                await app.loadProjects()
                results = app.projects.first { $0.hasFullPass == true }
            }
            #endif
        }
        .fullScreenCover(item: $results) { ResultsView(project: $0).environmentObject(app) }
        .sheet(isPresented: $picking) { ProjectPicker() }
        .sheet(isPresented: $settings) { SettingsView().environmentObject(app) }
        .sheet(item: $adding, onDismiss: { Task { await app.refreshProject() } }) {
            AddPhotosView(purpose: $0).environmentObject(app).environmentObject(sends)
        }
        .confirmationDialog(app.studioName ?? "Studio", isPresented: $studio, titleVisibility: .visible) {
            Button("Pair another Studio", role: .destructive) { app.unpair() }
        } message: {
            Text("This phone is paired with \(app.studioName ?? "a Studio") at \(app.address). Pairing another replaces it.")
        }
        .alert("Check the Studio's pin", isPresented: Binding(
            get: { app.pinToCompare != nil }, set: { if !$0 { app.pinToCompare = nil } })) {
            Button("It matches") { app.pinToCompare = nil }
            Button("It does not match", role: .destructive) { app.pinToCompare = nil; app.unpair() }
        } message: {
            Text("The Studio's pairing page shows its pin. It should read:\n\n\(app.pinToCompare ?? "")")
        }
    }

    private func add(_ title: String, _ purpose: AddPhotosView.Purpose) -> some View {
        Button { app.catalogNotice = nil; adding = purpose } label: {
            Text(title).font(.headline).frame(maxWidth: .infinity).frame(height: 54)
                .background(Color(red: 0.106, green: 0.125, blue: 0.161), in: Capsule())
        }
        .disabled(app.busy)
        .padding(.top, 8)
    }

    private func card<C: View>(@ViewBuilder _ content: () -> C) -> some View {
        HStack(spacing: 12) {
            content()
            Spacer()
            Image(systemName: "chevron.right").foregroundStyle(Ink.dim)
        }
        .padding(16)
        .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 22))
        .overlay(RoundedRectangle(cornerRadius: 22).stroke(Color(red: 0.129, green: 0.153, blue: 0.2)))
        .foregroundStyle(.white)
    }
}

/// What reached the Studio, how it placed the photographs and why it held the rest, then the open gaps.
struct EndRunView: View {
    @EnvironmentObject var app: AppState

    private static let why = ["pose_not_solved": "the pose did not solve", "no_pairs_matched": "no photograph matched it",
                              "too_few_matches": "too few matches", "not_checked": "not checked yet"]

    var body: some View {
        let s = app.summary
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("RUN ENDED · \(s?.runID ?? "")").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
                if let s { EndTitle(queue: app.queue, summary: s) }
                SendingLine(queue: app.queue)
                HStack(spacing: 10) {
                    stat("\(s?.taken ?? 0)", "taken")
                    stat("\(s?.reached ?? 0)", "at the Studio")
                }
                if let s, s.taken > 0 {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("How the Studio placed them").font(.subheadline.weight(.semibold))
                        GeometryReader { g in
                            let held = s.held.values.reduce(0, +), total = CGFloat(max(1, s.taken))
                            HStack(spacing: 0) {
                                Ink.truth.frame(width: g.size.width * CGFloat(s.confirmed) / total)
                                Ink.accent.frame(width: g.size.width * CGFloat(s.placed) / total)
                                Ink.warn.frame(width: g.size.width * CGFloat(held) / total)
                                Spacer(minLength: 0)
                            }
                            .background(Ink.faint)
                            .clipShape(Capsule())
                        }
                        .frame(height: 8)
                        Text("Confirmed \(s.confirmed) · placed from the phone's pose \(s.placed) · held \(s.held.values.reduce(0, +))")
                            .font(.footnote.monospacedDigit()).foregroundStyle(Ink.dim)
                        if !s.held.isEmpty {
                            Text("Held because " + s.held.sorted { $0.value > $1.value }
                                .map { "\(Self.why[$0.key] ?? $0.key) (\($0.value))" }.joined(separator: ", ") + ".")
                                .font(.footnote).foregroundStyle(Ink.dim)
                        }
                    }
                    .padding(16)
                    .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 22))
                }
                if let advice = app.advice, !advice.items.isEmpty {
                    HStack {
                        Text("NEXT TIME").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
                        Spacer()
                        Button { Task { await app.loadAdvice() } } label: {
                            Image(systemName: "arrow.clockwise").font(.caption)
                        }
                        .accessibilityLabel("Ask the Studio again")
                    }
                    .padding(.top, 8)
                    ForEach(advice.items) { item in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(item.title).font(.subheadline.weight(.semibold))
                            Text(item.do).font(.footnote)
                            Text(item.why).font(.caption).foregroundStyle(Ink.dim)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(14)
                        .overlay(alignment: .leading) {
                            (item.priority == 1 ? Ink.accent : Ink.faint).frame(width: 3)
                        }
                        .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 18))
                    }
                }
                Text("\(s?.gaps.count ?? 0) GAPS OPEN").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim).padding(.top, 8)
                ForEach((s?.gaps ?? []).prefix(4)) { g in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(g.kind.replacingOccurrences(of: "_", with: " ").uppercased())
                            .font(.caption2.monospaced()).tracking(1.5).foregroundStyle(Ink.warn)
                        Text(g.title).font(.subheadline.weight(.semibold))
                        Text([g.where_, g.instruction].compactMap { $0 }.joined(separator: ". "))
                            .font(.footnote).foregroundStyle(Ink.dim)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(14)
                    .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 18))
                }
                // Not once the Studio has opened a catalog without this project.
                if let s, !s.gaps.isEmpty, s.projectID == app.project?.id {
                    Button {
                        Task { await app.startCapture(guided: true) }
                    } label: {
                        Text("Capture the gaps").font(.headline).frame(maxWidth: .infinity).frame(height: 54)
                            .background(Ink.accent, in: Capsule()).foregroundStyle(Color(red: 0.02, green: 0.07, blue: 0.12))
                    }
                    .padding(.top, 8)
                }
                Button { app.doneWithSummary() } label: {
                    Text("Done").font(.headline).frame(maxWidth: .infinity).frame(height: 54)
                        .background(Color(red: 0.106, green: 0.125, blue: 0.161), in: Capsule())
                }
                MessageLine(text: app.message)
            }
            .padding(20)
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
        .task { await app.loadAdvice() }
    }

    private func stat(_ v: String, _ l: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(v).font(.system(size: 28, weight: .bold).monospacedDigit())
            Text(l).font(.footnote).foregroundStyle(Ink.dim)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 22))
    }
}

private struct EndTitle: View {
    @ObservedObject var queue: UploadQueue
    let summary: AppState.RunSummary

    var body: some View {
        let tally = queue.tallies[summary.runID]
        Text(RunTally.title(taken: summary.taken, reached: summary.reached, sending: summary.sending,
                            held: queue.heldNote(runID: summary.runID) != nil, tally: tally))
            // The inventory is longer than a title.
            .font(tally?.line == nil ? .title.weight(.heavy) : .title3.weight(.bold))
    }
}

/// While the queue still holds photographs of ended runs: how many, and what happens next.
struct SendingLine: View {
    @ObservedObject var queue: UploadQueue

    var body: some View {
        if queue.waitingElsewhere > 0 {
            HStack(spacing: 8) {
                if queue.heldElsewhere == nil { ProgressView().tint(.white) }
                Text("\(queue.waitingElsewhere) still on the phone · "
                     + (queue.heldElsewhere ?? "the run ends at the Studio when they arrive"))
                    .font(.footnote).foregroundStyle(Ink.dim)
            }
        }
    }
}
