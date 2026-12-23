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
    @AppStorage(Prefs.formatKey) private var format = ImageFormat.heic.rawValue
    @AppStorage(Prefs.qualityKey) private var quality = 0.9
    @AppStorage(Prefs.rateKey) private var rate = 1.0
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section("Photograph") {
                    Picker("Format", selection: $format) {
                        ForEach(ImageFormat.allCases) { Text($0.label).tag($0.rawValue) }
                    }
                    VStack(alignment: .leading) {
                        Text("Quality \(Int(quality * 100))")
                        Slider(value: $quality, in: 0.5...1.0, step: 0.05)
                    }
                }
                Section("Auto mode") {
                    Stepper("\(rate, specifier: "%.1f") photographs per second", value: $rate, in: 0.5...4, step: 0.5)
                }
            }
            .navigationTitle("Settings")
            .toolbar { Button("Done") { dismiss() } }
        }
    }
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
