import ARKit
import SwiftUI

struct MessageLine: View {
    let text: String?

    var body: some View {
        if let text {
            Text(text).font(.footnote).foregroundStyle(.red)
        }
    }
}

struct PairView: View {
    @EnvironmentObject var app: AppState
    @State private var code = ""

    var body: some View {
        Form {
            Section("Studio") {
                TextField("Address, such as 192.168.1.20:8710", text: $app.address)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                TextField("6-digit code", text: $code)
                    .keyboardType(.numberPad)
                    .onChange(of: code) { _, new in code = String(new.filter(\.isNumber).prefix(6)) }
            }
            Section {
                Button("Pair") { Task { await app.pair(code: code) } }
                    .disabled(app.busy || code.count != 6 || app.address.isEmpty)
                MessageLine(text: app.message)
            } footer: {
                Text("Scan the QR code on the Studio's pairing page with the Camera app, or type its address and code.")
            }
        }
        .navigationTitle("Pair with Studio")
    }
}

struct SettingsView: View {
    @EnvironmentObject var app: AppState
    @AppStorage(Prefs.formatKey) private var format = ImageFormat.heic.rawValue
    @AppStorage(Prefs.qualityKey) private var quality = 0.9
    @AppStorage(Prefs.rateKey) private var rate = 1.0
    @AppStorage(Prefs.uploadLaterKey) private var later = false
    @Environment(\.dismiss) private var dismiss
    @State private var stored: [StoredRun] = []
    @State private var dropping: StoredRun?
    @State private var videos = (count: 0, bytes: Int64(0))

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Picker("Upload", selection: $later) {
                        Text("Live").tag(false)
                        Text("Later").tag(true)
                    }
                    .pickerStyle(.segmented)
                } header: {
                    Text("Upload")
                } footer: {
                    Text(later
                         ? "Video keeps frames whatever the connection; the phone stores them and sends them when it can. The Studio's results and gaps arrive as they are sent."
                         : "Video waits when more than five frames are waiting, so the Studio's results and gaps keep up. If the upload falls far behind, the app switches to Later.")
                }
                Section {
                    LabeledContent("Free on this phone", value: ByteCountFormatter.string(fromByteCount: Prefs.freeBytes(), countStyle: .file))
                    LabeledContent("Stored by Recce", value: ByteCountFormatter.string(fromByteCount: stored.reduce(0) { $0 + $1.bytes }, countStyle: .file))
                    ForEach(stored) { r in
                        VStack(alignment: .leading, spacing: 3) {
                            Text(r.projectName).font(.subheadline.weight(.semibold))
                            Text("\(r.id) · \(r.waiting) \(r.held.map { "· \($0)" } ?? "to send") · \(r.rejected) rejected · \(r.damaged > 0 ? "\(r.damaged) damaged in transit · " : "")" + ByteCountFormatter.string(fromByteCount: r.bytes, countStyle: .file)
                                 + (r.ended ? " · ended" : " · in progress"))
                                .font(.caption.monospaced()).foregroundStyle(.secondary)
                        }
                        .swipeActions {
                            if r.waiting > 0 {
                                Button("Drop", role: .destructive) { dropping = r }
                            }
                        }
                    }
                    if stored.contains(where: { $0.rejected > 0 }) {
                        Button("Delete rejected photographs", role: .destructive) { app.queue.deleteRejected(); refresh() }
                    }
                    if stored.contains(where: { $0.damaged > 0 }) {
                        Button("Delete damaged photographs", role: .destructive) { app.queue.deleteDamaged(); refresh() }
                    }
                    if videos.count > 0 {
                        LabeledContent("Videos the Studio has not confirmed",
                                       value: "\(videos.count) · " + ByteCountFormatter.string(fromByteCount: videos.bytes, countStyle: .file))
                        Button("Delete these video copies", role: .destructive) { Sends.coordinator.deleteKeptVideos(); refresh() }
                    }
                } header: {
                    Text("On this phone")
                } footer: {
                    Text("A photograph stays on the phone until the Studio has it, then it is deleted. A run's folder goes when the run has ended at the Studio. Swipe a run to drop what it has not sent.")
                }
                Section("Photograph") {
                    Picker("Format", selection: $format) {
                        ForEach(ImageFormat.allCases) { Text($0.label).tag($0.rawValue) }
                    }
                    VStack(alignment: .leading) {
                        Text("Quality \(Int(quality * 100))")
                        Slider(value: $quality, in: 0.5...1.0, step: 0.05)
                    }
                }
                Section("Video") {
                    Stepper("Up to \(rate, specifier: "%g") frames a second", value: $rate, in: 0.5...4, step: 0.5)
                }
            }
            .navigationTitle("Settings")
            .toolbar { Button("Done") { dismiss() } }
            .onAppear(perform: refresh)
            .confirmationDialog("Drop the photographs this run has not sent?", isPresented: Binding(
                get: { dropping != nil }, set: { if !$0 { dropping = nil } }), titleVisibility: .visible) {
                Button("Drop \(dropping?.waiting ?? 0) photographs", role: .destructive) {
                    if let r = dropping { app.queue.dropWaiting(runID: r.id) }
                    dropping = nil
                    refresh()
                }
            } message: {
                Text("They are deleted from the phone and never reach the Studio.")
            }
        }
    }

    private func refresh() {
        stored = app.queue.stored()
        videos = Sends.coordinator.keptVideos
    }
}

/// The projects on the paired Studio; a tap chooses one for the next run.
struct ProjectPicker: View {
    @EnvironmentObject var app: AppState
    @Environment(\.dismiss) private var dismiss
    // The Studio refuses a longer one: a name is one line on its card.
    static let nameChars = 30
    @State private var newName = ""
    @State private var results: ProjectSummary?

    var body: some View {
        NavigationStack {
            List {
                // The few projects changed last; the rest are a tap away (owner, 2026-12-24).
                Section(app.catalog?.name ?? "Recent") {
                    ForEach(ProjectSummary.recent(app.projects)) { project in
                        ProjectRow(project: project, chosen: project.id == app.project?.id,
                                   results: { results = project }) { choose(project) }
                    }
                    if app.projects.isEmpty { Text("No projects yet.").foregroundStyle(.secondary) }
                }
                Section {
                    HStack {
                        TextField("New project", text: $newName).submitLabel(.done).onSubmit(create)
                            .onChange(of: newName) { _, typed in
                                if typed.count > Self.nameChars { newName = String(typed.prefix(Self.nameChars)) }
                            }
                        Button("Create", action: create)
                            .disabled(app.busy || newName.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                    if app.projects.count > ProjectSummary.recent(app.projects).count {
                        NavigationLink("Other projects") { AllProjects(onChoose: choose, onResults: { results = $0 }) }
                    }
                }
                if let message = app.message ?? app.catalogNotice { Section { MessageLine(text: message) } }
            }
            .navigationTitle("Project")
            .toolbar { Button("Done") { dismiss() } }
            .task { await app.loadProjects() }
            .refreshable { await app.loadProjects() }
        }
        .fullScreenCover(item: $results) { ResultsView(project: $0).environmentObject(app) }
    }

    private func choose(_ project: ProjectSummary) {
        app.choose(project)
        dismiss()
    }

    private func create() {
        let name = newName.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty else { return }
        Task {
            await app.createProject(named: name)
            if let made = app.projects.first(where: { $0.name == name }) { choose(made) }
            newName = ""
        }
    }
}

/// A project: its name and photograph count, then its results.
private struct ProjectRow: View {
    let project: ProjectSummary
    let chosen: Bool
    let results: () -> Void
    let action: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Button(action: action) {
                HStack {
                    Text(project.name).foregroundStyle(.primary).lineLimit(1)
                    Spacer()
                    Text("\(project.photoCount ?? 0)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    if chosen { Image(systemName: "checkmark").foregroundStyle(.tint) }
                }
                .contentShape(Rectangle())
            }
            // Two targets in one row: borderless, or the row takes both taps.
            .buttonStyle(.borderless)
            Button(action: results) { ResultsLabel(entry: ResultsEntry(project)).font(.footnote) }
                .buttonStyle(.borderless)
                .disabled(ResultsEntry(project) != .open)
        }
    }
}

/// Every project, searchable by name or tag; archived ones at the end.
private struct AllProjects: View {
    @EnvironmentObject var app: AppState
    let onChoose: (ProjectSummary) -> Void
    let onResults: (ProjectSummary) -> Void
    @State private var query = ""

    var body: some View {
        let shown = app.projects.filter { p in
            query.isEmpty || p.name.localizedCaseInsensitiveContains(query)
                || (p.tags ?? []).contains { $0.localizedCaseInsensitiveContains(query) }
        }
        List {
            ForEach(shown.filter { $0.archived != true }) { p in
                ProjectRow(project: p, chosen: p.id == app.project?.id, results: { onResults(p) }) { onChoose(p) }
            }
            let archived = shown.filter { $0.archived == true }
            if !archived.isEmpty {
                Section("Archived") {
                    ForEach(archived) { p in
                        ProjectRow(project: p, chosen: p.id == app.project?.id, results: { onResults(p) }) { onChoose(p) }
                    }
                }
            }
        }
        .searchable(text: $query, prompt: "Name or tag")
        .navigationTitle("All projects")
    }
}
