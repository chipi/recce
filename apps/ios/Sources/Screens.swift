import ARKit
import SwiftUI

struct MessageLine: View {
    let text: String?

    var body: some View {
        if let text {
            let plain = Plain.of(text)
            VStack(alignment: .leading, spacing: 4) {
                Text(plain.short).font(.footnote).foregroundStyle(.red)
                if let detail = plain.detail {
                    DisclosureGroup("Details") { Text(detail).font(.caption).foregroundStyle(.secondary) }
                        .font(.caption)
                }
            }
        }
    }
}

/// The typed-code pairing's second step: nothing is sent until it is answered.
struct PinCompare: View {
    @EnvironmentObject var app: AppState

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Check the Studio's pin").font(.title.weight(.bold))
                Text("The Studio's pairing page shows its pin. It should read:").font(.subheadline)
                Text(app.pinToCompare ?? "").font(.callout.monospaced()).textSelection(.enabled)
                Button { app.confirmPin() } label: { PrimaryLabel(title: "It matches", icon: "checkmark") }
                Button("It does not match", role: .destructive) { app.unpair() }.frame(maxWidth: .infinity, minHeight: 44)
            }
            .padding(24)
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
        .interactiveDismissDisabled()
    }
}

struct PairView: View {
    @EnvironmentObject var app: AppState
    @State private var code = ""
    @State private var address = ""
    @State private var held = 0
    @State private var onThisPhone = false

    var body: some View {
        Form {
            Section("Studio") {
                TextField("Address, such as 192.168.1.20:8710", text: $address)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                TextField("6-digit code", text: $code)
                    .keyboardType(.numberPad)
                    .onChange(of: code) { _, new in code = String(new.filter(\.isNumber).prefix(6)) }
            }
            Section {
                Button("Pair") { Task { await app.pair(code: code, address: address) } }
                    .disabled(app.busy || code.count != 6 || address.isEmpty)
                MessageLine(text: app.message)
            } footer: {
                Text("Scan the QR code on the Studio's pairing page with the Camera app, or type its address and code.")
            }
            if !app.isPaired && held > 0 {
                Section {
                    Button("On this phone · \(held) photograph\(held == 1 ? "" : "s")") { onThisPhone = true }
                } footer: {
                    Text("Save them to Photos or Files, or delete them.")
                }
            }
            if !app.isPaired {
                Section {
                    Button(DemoWords.tryIt) { app.enterDemo() }.disabled(app.busy)
                } footer: {
                    Text(DemoWords.tryItFooter)
                }
            }
        }
        .navigationTitle("Pair with Studio")
        .onAppear {
            address = app.address
            held = app.heldPhotographs
        }
        .sheet(isPresented: $onThisPhone, onDismiss: { held = app.heldPhotographs }) {
            SettingsView().environmentObject(app)
        }
        .toolbar {
            if app.isPaired {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { app.cancelPairing() } }
            }
        }
    }
}

struct SettingsView: View {
    @EnvironmentObject var app: AppState
    @AppStorage(Prefs.formatKey) private var format = ImageFormat.heic.rawValue
    @AppStorage(Prefs.qualityKey) private var quality = 0.9
    @AppStorage(Prefs.rateKey) private var rate = 1.0
    @AppStorage(Prefs.uploadLaterKey) private var later = false
    @AppStorage(Prefs.mobileDataKey) private var mobileData = false
    @Environment(\.dismiss) private var dismiss
    @State private var stored: [StoredRun] = []
    @State private var dropping: StoredRun?
    @State private var videos = (count: 0, bytes: Int64(0))
    @State private var aside: [SetAside] = []
    @State private var deleting: Deleting?
    @State private var unconfirmed = (count: 0, bytes: Int64(0))

    var body: some View {
        VStack(spacing: 0) {
            if app.isDemo {
                DemoBanner {
                    dismiss()
                    app.leaveDemo()
                }
            }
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
                    // The demo sends nothing, and changes nothing of how the phone's own is sent.
                    if !app.isDemo {
                        Section {
                            Toggle("Send photographs over mobile data", isOn: $mobileData)
                                .onChange(of: mobileData) { Sends.mobileSettingChanged() }
                        } footer: {
                            Text("Off: photographs and videos wait for Wi-Fi. A phone's hotspot counts as mobile data. In Low Data Mode they wait either way.")
                        }
                    }
                    // The demo shows and deletes nothing of the phone's own.
                    if !app.isDemo {
                        Section {
                            LabeledContent("Free on this phone", value: ByteCountFormatter.string(fromByteCount: Prefs.freeBytes(), countStyle: .file))
                            LabeledContent("Stored by Recce", value: ByteCountFormatter.string(fromByteCount: stored.reduce(unconfirmed.bytes + videos.bytes) { $0 + $1.bytes }, countStyle: .file))
                            if unconfirmed.count > 0 {
                                LabeledContent("Photographs the Studio has not confirmed",
                                               value: "\(unconfirmed.count) · " + ByteCountFormatter.string(fromByteCount: unconfirmed.bytes, countStyle: .file))
                            }
                            ForEach(stored) { r in
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(r.projectName).font(.subheadline.weight(.semibold))
                                    Text("\(r.startedAt.formatted(date: .abbreviated, time: .shortened)) · \(r.waiting) \(r.held.map { "· held: \($0)" } ?? "to send") · \(r.rejected) rejected · \(r.damaged > 0 ? "\(r.damaged) damaged in transit · " : "")" + ByteCountFormatter.string(fromByteCount: r.bytes, countStyle: .file)
                                         + (r.ended ? " · ended" : " · in progress"))
                                        .font(.caption.monospaced()).foregroundStyle(.secondary)
                                }
                                .swipeActions {
                                    if r.waiting > 0 {
                                        Button("Drop", role: .destructive) { dropping = r }
                                    }
                                }
                                if r.rejected + r.damaged > 0 || r.held != nil || !app.isPaired {
                                    if r.madeFor != nil && app.isPaired {
                                        Button("Send here") { app.queue.sendHere(runID: r.id); refresh() }
                                    }
                                    if r.rejected + r.damaged > 0 || (r.held != nil && r.madeFor == nil) {
                                        Button("Try again") { app.queue.tryAgain(runID: r.id); refresh() }
                                    }
                                    SaveActions(files: app.queue.files(runID: r.id), name: r.id)
                                }
                            }
                            if stored.contains(where: { $0.rejected > 0 }) {
                                Button("Delete rejected photographs", role: .destructive) {
                                    deleting = Deleting(count: stored.reduce(0) { $0 + $1.rejected }) { app.queue.deleteRejected() }
                                }
                            }
                            if stored.contains(where: { $0.damaged > 0 }) {
                                Button("Delete damaged photographs", role: .destructive) {
                                    deleting = Deleting(count: stored.reduce(0) { $0 + $1.damaged }) { app.queue.deleteDamaged() }
                                }
                            }
                            if videos.count > 0 {
                                LabeledContent("Videos the Studio has not confirmed",
                                               value: "\(videos.count) · " + ByteCountFormatter.string(fromByteCount: videos.bytes, countStyle: .file))
                                Button("Delete these video copies", role: .destructive) {
                                    deleting = Deleting(count: videos.count, noun: "video copy") { Sends.coordinator.deleteKeptVideos() }
                                }
                            }
                        } header: {
                            Text("On this phone")
                        } footer: {
                            Text("A photograph stays on the phone until the Studio has it, then it is deleted. A run's folder goes when the run has ended at the Studio. Swipe a run to drop what it has not sent.")
                        }
                        if !aside.isEmpty {
                            Section {
                                ForEach(aside) { found in
                                    Text("\(found.files.count) photograph\(found.files.count == 1 ? "" : "s") · "
                                         + ByteCountFormatter.string(fromByteCount: found.bytes, countStyle: .file))
                                    SaveActions(files: found.files, name: found.id)
                                    Button("Delete them", role: .destructive) {
                                        deleting = Deleting(count: found.files.count) {
                                            try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: found.id))
                                        }
                                    }
                                }
                            } header: {
                                Text("Set aside")
                            } footer: {
                                Text("The record of these photographs cannot be read, so they cannot be sent. Save them, then delete them.")
                            }
                        }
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
                    Section {
                    } footer: {
                        Text(AppVersion.current).textSelection(.enabled)
                    }
                }
                .navigationTitle("Settings")
                .toolbar { Button("Done") { dismiss() } }
                .onAppear(perform: refresh)
                .confirmationDialog(deleting?.words ?? "", isPresented: Binding(
                    get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                    Button("Delete", role: .destructive) {
                        deleting?.act()
                        deleting = nil
                        refresh()
                    }
                }
                .confirmationDialog("Drop the photographs this run has not sent?", isPresented: Binding(
                    get: { dropping != nil }, set: { if !$0 { dropping = nil } }), titleVisibility: .visible) {
                    Button("Drop \(dropping?.waiting ?? 0) photographs", role: .destructive) {
                        if let r = dropping { app.queue.dropWaiting(runID: r.id) }
                        dropping = nil
                        refresh()
                    }
                } message: {
                    Text("They exist nowhere else. They are deleted from the phone and never reach the Studio.")
                }
            }
        }
    }

    private struct Deleting {
        let count: Int
        var noun: String? = nil
        let act: () -> Void

        var words: String {
            guard let noun else { return Export.deleteWords(count) }
            return "Delete \(count) \(noun)\(count == 1 ? "" : "s")? The Studio has not confirmed \(count == 1 ? "it" : "them")."
        }
    }

    private func refresh() {
        aside = SetAside.all()
        stored = app.queue.stored()
        videos = Sends.coordinator.keptVideos
        unconfirmed = Sends.coordinator.keptBodies
    }
}
