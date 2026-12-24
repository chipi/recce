import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// Sends photographs taken elsewhere (the Camera app, a card in a reader) into the chosen project.
struct AddPhotosView: View {
    @EnvironmentObject var app: AppState
    @Environment(\.dismiss) private var dismiss
    @StateObject private var sending = PhotoSending()
    @State private var library: [PhotosPickerItem] = []
    @State private var sources: [PhotoSource] = []
    @State private var files = false
    @State private var workflows: [WorkflowChoice] = []
    @State private var workflow: String?
    @State private var projectName = ""
    @State private var message: String?

    static let fileTypes: [UTType] = [.rawImage, .image]
        + ["dng", "nef", "arw", "raf", "cr2", "cr3", "orf", "rw2", "heic", "jpg", "jpeg", "png"]
            .compactMap { UTType(filenameExtension: $0) }

    var body: some View {
        NavigationStack {
            List {
                switch sending.phase {
                case .ready:
                    if sources.isEmpty { choose } else { review }
                case .sending:
                    progress
                case .done:
                    outcome
                }
            }
            .navigationTitle("Add photographs")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if sending.phase == .ready {
                    Button("Close") { dismiss() }
                }
            }
        }
        .interactiveDismissDisabled(sending.phase == .sending)
        .fileImporter(isPresented: $files, allowedContentTypes: Self.fileTypes, allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): sources = urls.map(PhotoSource.file)
            case .failure(let error): message = error.localizedDescription
            }
        }
        .onChange(of: library) { _, items in
            sources = items.enumerated().map { PhotoSource.library($1, number: $0 + 1) }
        }
        .task { workflows = (try? await app.client?.workflows()) ?? [] }
        .onChange(of: sending.phase) { _, phase in
            UIApplication.shared.isIdleTimerDisabled = phase == .sending
            phase == .sending ? Self.askForTime() : Self.giveTimeBack()
        }
        .onDisappear { UIApplication.shared.isIdleTimerDisabled = false; Self.giveTimeBack() }
    }

    @ViewBuilder private var choose: some View {
        Section {
            PhotosPicker(selection: $library, matching: .images, preferredItemEncoding: .current) {
                Text("From the photo library").foregroundStyle(.primary)
            }
            Button { files = true } label: { Text("From Files").foregroundStyle(.primary) }
            MessageLine(text: message)
        }
    }

    @ViewBuilder private var review: some View {
        Section {
            Text(sources.count == 1 ? "1 photograph" : "\(sources.count) photographs")
            if !workflows.isEmpty {
                Picker("Workflow", selection: $workflow) {
                    Text("Follows the project").tag(String?.none)
                    ForEach(workflows) { Text($0.name).tag(String?.some($0.id)) }
                }
                .pickerStyle(.menu)
            }
        }
        Section {
            Button("Send") { send() }.disabled(app.busy)
            MessageLine(text: sending.problems.first ?? message ?? app.message)
        }
    }

    @ViewBuilder private var progress: some View {
        Section {
            VStack(alignment: .leading, spacing: 4) {
                Text(PhotoSending.progress(sent: sending.sent, total: sending.total, bytes: sending.bytes))
                    .monospacedDigit()
                Text(sending.filename.isEmpty ? " " : sending.filename)
                    .font(.footnote).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
            MessageLine(text: sending.problems.last)
        } footer: {
            Text("Keep Recce open while it sends.")
        }
        Section {
            Button(sending.cancelled ? "Stopping after this file" : "Cancel", role: .destructive) { sending.cancel() }
                .disabled(sending.cancelled)
        }
    }

    @ViewBuilder private var outcome: some View {
        Section {
            Text(sending.headline(project: projectName))
            if let detail = sending.detail {
                Text(detail).font(.footnote).foregroundStyle(sending.report.troubled ? Color.red : Color.secondary)
            }
        }
        Section {
            Button("Done") { dismiss() }
        }
    }

    private func send() {
        message = nil
        Task {
            guard let client = app.client, client.token != nil else {
                message = "This phone is not paired with a Studio."
                return
            }
            await app.holdingCatalog {
                guard let project = await app.projectForPhotographs() else { return }
                projectName = project.name
                await sending.send(sources, to: project.id, client: client, device: UIDevice.current.name,
                                   workflow: workflow)
            }
        }
    }
}

// MARK: Time in the background

extension AddPhotosView {
    /// iOS stops an app seconds after it leaves the front. Asking for time lets the file on its way finish
    /// (about half a minute); the send goes on when the app is in front again. A send that survives the app
    /// being closed needs the system's background uploader, which this is not.
    @MainActor private static var borrowed: UIBackgroundTaskIdentifier = .invalid

    @MainActor static func askForTime() {
        guard borrowed == .invalid else { return }
        borrowed = UIApplication.shared.beginBackgroundTask(withName: "Sending photographs") { giveTimeBack() }
    }

    @MainActor static func giveTimeBack() {
        guard borrowed != .invalid else { return }
        UIApplication.shared.endBackgroundTask(borrowed)
        borrowed = .invalid
    }
}

// MARK: The photo library

extension PhotoSource {
    /// The original file of a library photograph (for ProRAW, the DNG), copied out only when its turn comes.
    static func library(_ item: PhotosPickerItem, number: Int) -> PhotoSource {
        PhotoSource(label: "Photograph \(number)") {
            let type = PickedName.type(from: item.supportedContentTypes)
            let copy = try await PickedName.load(item, as: type, number: number)
            let folder = copy.deletingLastPathComponent()
            return OutgoingFile(url: copy,
                                filename: PickedName.filename(original: copy.lastPathComponent, type: type, number: number)) {
                try? FileManager.default.removeItem(at: folder)
            }
        }
    }
}

enum PickedName {
    /// A RAW representation when the item has one, else its first image type.
    static func type(from supported: [UTType]) -> UTType? {
        supported.first { $0.conforms(to: .rawImage) } ?? supported.first { $0.conforms(to: .image) }
    }

    /// The original name when it names an image; otherwise one made up with the type's extension.
    static func filename(original: String?, type: UTType?, number: Int) -> String {
        let name = (original ?? "") as NSString
        let given = name.pathExtension
        if !given.isEmpty, UTType(filenameExtension: given)?.conforms(to: .image) == true { return name as String }
        let raw = type?.conforms(to: .rawImage) == true
        let ext = type?.preferredFilenameExtension ?? (raw ? "dng" : "jpg")
        let stem = name.deletingPathExtension
        return (stem.isEmpty ? String(format: "photo-%03d", number) : stem) + "." + ext
    }

    /// The ways to ask the picker for an item of this type, most exact first. The picker hands a file over
    /// only for the type asked by its own name: a ProRAW original is `com.adobe.raw-image`, and asking for
    /// "a RAW image" in general returned nothing on a phone (2026-12-24). The last way is the item's bytes.
    static func ways(for type: UTType?) -> [Way] {
        guard let type else { return [.anyImage, .data] }
        var out: [Way] = []
        if type == Self.dng { out.append(.dng) }
        if type.conforms(to: .rawImage) { out.append(.raw) }
        if type.conforms(to: .heic) { out.append(.heic) }
        if type.conforms(to: .heif) { out.append(.heif) }
        if type.conforms(to: .jpeg) { out.append(.jpeg) }
        if type.conforms(to: .png) { out.append(.png) }
        if type.conforms(to: .tiff) { out.append(.tiff) }
        return out + [.anyImage, .data]
    }

    enum Way: Equatable { case dng, raw, heic, heif, jpeg, png, tiff, anyImage, data }

    static let dng = UTType("com.adobe.raw-image") ?? .rawImage

    /// A copy of the item's file in the scratch folder, by the first way that gives one.
    static func load(_ item: PhotosPickerItem, as type: UTType?, number: Int) async throws -> URL {
        var last = "the picker gave no file"
        for way in ways(for: type) {
            do {
                if let url = try await file(item, by: way, type: type, number: number) { return url }
            } catch {
                last = error.localizedDescription
            }
        }
        throw Unreadable(type: type?.preferredFilenameExtension?.uppercased() ?? type?.identifier ?? "unknown type",
                         reason: last)
    }

    struct Unreadable: LocalizedError {
        let type: String
        let reason: String
        var errorDescription: String? { "\(type): \(reason)" }
    }

    /// `Transferable` names its content type statically, so there is one importer per format.
    private static func file(_ item: PhotosPickerItem, by way: Way, type: UTType?, number: Int) async throws -> URL? {
        switch way {
        case .dng: return try await item.loadTransferable(type: Picked<DNG>.self)?.url
        case .raw: return try await item.loadTransferable(type: Picked<Raw>.self)?.url
        case .heic: return try await item.loadTransferable(type: Picked<HEIC>.self)?.url
        case .heif: return try await item.loadTransferable(type: Picked<HEIF>.self)?.url
        case .jpeg: return try await item.loadTransferable(type: Picked<JPEG>.self)?.url
        case .png: return try await item.loadTransferable(type: Picked<PNG>.self)?.url
        case .tiff: return try await item.loadTransferable(type: Picked<TIFF>.self)?.url
        case .anyImage: return try await item.loadTransferable(type: Picked<AnyImage>.self)?.url
        case .data:
            guard let data = try await item.loadTransferable(type: Data.self), !data.isEmpty else { return nil }
            let folder = PhotoSending.scratch.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let copy = folder.appendingPathComponent(filename(original: nil, type: type, number: number))
            try data.write(to: copy)
            return copy
        }
    }
}

protocol PickedKind { static var type: UTType { get } }
enum DNG: PickedKind { static var type: UTType { PickedName.dng } }
enum Raw: PickedKind { static var type: UTType { .rawImage } }
enum HEIC: PickedKind { static var type: UTType { .heic } }
enum HEIF: PickedKind { static var type: UTType { .heif } }
enum JPEG: PickedKind { static var type: UTType { .jpeg } }
enum PNG: PickedKind { static var type: UTType { .png } }
enum TIFF: PickedKind { static var type: UTType { .tiff } }
enum AnyImage: PickedKind { static var type: UTType { .image } }

struct Picked<Kind: PickedKind>: Transferable {
    let url: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: Kind.type) { received in
            // The received file goes away when this returns; on the same volume the copy is a clone.
            let folder = PhotoSending.scratch.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let copy = folder.appendingPathComponent(received.file.lastPathComponent)
            try FileManager.default.copyItem(at: received.file, to: copy)
            return Picked(url: copy)
        }
    }
}
