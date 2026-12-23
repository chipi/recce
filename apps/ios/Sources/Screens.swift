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

struct ProjectsView: View {
    @EnvironmentObject var app: AppState
    @State private var newName = ""
    @State private var showSettings = false

    var body: some View {
        List {
            Section("Projects on \(app.studioName ?? "the Studio")") {
                ForEach(app.projects) { project in
                    HStack {
                        VStack(alignment: .leading) {
                            Text(project.name)
                            Text("\(project.photoCount ?? 0) photographs").font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Button("Start run") {
                            Task { await app.startRun(in: project, withDepth: ARWorldTrackingConfiguration.supportsFrameSemantics(.sceneDepth)) }
                        }
                        .buttonStyle(.bordered)
                        .disabled(app.busy)
                    }
                }
                if app.projects.isEmpty { Text("No projects yet.").foregroundStyle(.secondary) }
            }
            Section("New project") {
                TextField("Name", text: $newName)
                Button("Create") {
                    Task {
                        await app.createProject(named: newName)
                        newName = ""
                    }
                }
                .disabled(app.busy || newName.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            Section { MessageLine(text: app.message) }
        }
        .navigationTitle("Projects")
        .alert("Check the Studio's pin", isPresented: Binding(
            get: { app.pinToCompare != nil }, set: { if !$0 { app.pinToCompare = nil } })) {
            Button("It matches") { app.pinToCompare = nil }
            Button("It does not match", role: .destructive) { app.pinToCompare = nil; app.unpair() }
        } message: {
            Text("The Studio's pairing page shows its pin. It should read:\n\n\(app.pinToCompare ?? "")")
        }
        .toolbar {
            ToolbarItem(placement: .topBarLeading) { Button("Unpair") { app.unpair() } }
            ToolbarItem(placement: .topBarTrailing) { Button("Settings") { showSettings = true } }
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .task { await app.loadProjects() }
        .refreshable { await app.loadProjects() }
    }
}

struct ARCameraView: UIViewRepresentable {
    let session: ARSession

    func makeUIView(context: Context) -> ARSCNView {
        let view = ARSCNView()
        view.session = session
        view.automaticallyUpdatesLighting = false
        return view
    }

    func updateUIView(_ view: ARSCNView, context: Context) {}
}

struct CaptureView: View {
    @EnvironmentObject var app: AppState
    @StateObject private var capture = CaptureController()
    @State private var showSettings = false
    @State private var confirmDrop = false

    var body: some View {
        ZStack {
            if capture.supported {
                ARCameraView(session: capture.session).ignoresSafeArea()
            } else {
                Color.black.ignoresSafeArea()
                Text("ARKit world tracking is not available on this device.")
                    .foregroundStyle(.white).padding()
            }
            VStack {
                statusPanel
                Spacer()
                controls
            }
            .padding()
        }
        .navigationTitle(app.run?.projectName ?? "Capture")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Settings") { showSettings = true } }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .onAppear {
            capture.bind(app)
            capture.start()
        }
        .onDisappear { capture.stop() }
        .confirmationDialog("End the run without the photographs still waiting?", isPresented: $confirmDrop,
                            titleVisibility: .visible) {
            Button("End and drop \(app.queue.waiting) photographs", role: .destructive) {
                Task { await app.endRun(dropUnsent: true) }
            }
        }
    }

    private var statusPanel: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(capture.trackingText)
            Text("Taken \(capture.taken)   Sent \(app.queue.sent)   Waiting \(app.queue.waiting)"
                 + (app.queue.rejected > 0 ? "   Rejected \(app.queue.rejected)" : ""))
            if app.run?.withDepth == true { Text("Depth on") } else { Text("No depth sensor") }
            MessageLine(text: capture.lastError ?? app.queue.lastError ?? app.message)
        }
        .font(.footnote.monospacedDigit())
        .padding(8)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 8))
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var controls: some View {
        VStack(spacing: 16) {
            HStack(spacing: 32) {
                Toggle("Auto", isOn: $capture.auto).toggleStyle(.button)
                Button {
                    Task { await capture.capture() }
                } label: {
                    Circle().strokeBorder(.white, lineWidth: 4)
                        .background(Circle().fill(capture.capturing ? .gray : .white).padding(6))
                        .frame(width: 72, height: 72)
                }
                .disabled(capture.auto)
                .accessibilityLabel("Shutter")
                Button("End run") {
                    capture.auto = false
                    if app.queue.waiting > 0 { confirmDrop = true } else { Task { await app.endRun(dropUnsent: false) } }
                }
                .buttonStyle(.borderedProminent)
                .disabled(app.busy)
            }
            if app.queue.pairingLost {
                Button("Pair again") { app.unpair() }.buttonStyle(.bordered)
            }
        }
        .padding(.bottom, 8)
    }
}
