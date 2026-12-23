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
                            Text("\(r.id) · \(r.waiting) to send · \(r.rejected) rejected · " + ByteCountFormatter.string(fromByteCount: r.bytes, countStyle: .file)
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

    private func refresh() { stored = app.queue.stored() }
}

/// The projects on the paired Studio; a tap chooses one for the next run.
struct ProjectPicker: View {
    @EnvironmentObject var app: AppState
    @Environment(\.dismiss) private var dismiss
    @State private var newName = ""

    var body: some View {
        NavigationStack {
            List {
                Section("Projects on \(app.studioName ?? "the Studio")") {
                    ForEach(app.projects) { project in
                        Button {
                            app.choose(project)
                            dismiss()
                        } label: {
                            HStack {
                                VStack(alignment: .leading) {
                                    Text(project.name).foregroundStyle(.primary)
                                    Text("\(project.photoCount ?? 0) photographs").font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                if project.id == app.project?.id { Image(systemName: "checkmark").foregroundStyle(.tint) }
                            }
                        }
                    }
                    if app.projects.isEmpty { Text("No projects yet.").foregroundStyle(.secondary) }
                }
                Section("New project") {
                    TextField("Name", text: $newName)
                    Button("Create") {
                        Task {
                            await app.createProject(named: newName)
                            if let made = app.projects.first(where: { $0.name == newName }) { app.choose(made); dismiss() }
                            newName = ""
                        }
                    }
                    .disabled(app.busy || newName.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                Section { MessageLine(text: app.message) }
            }
            .navigationTitle("Project")
            .toolbar { Button("Done") { dismiss() } }
            .task { await app.loadProjects() }
            .refreshable { await app.loadProjects() }
        }
    }
}
