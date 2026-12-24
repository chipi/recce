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
        .onChange(of: sending.phase) { _, phase in UIApplication.shared.isIdleTimerDisabled = phase == .sending }
        .onDisappear { UIApplication.shared.isIdleTimerDisabled = false }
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
        }
        Section {
            Button(sending.cancelled ? "Stopping after this file" : "Cancel", role: .destructive) { sending.cancel() }
                .disabled(sending.cancelled)
        }
    }

    @ViewBuilder private var outcome: some View {
        Section {
            Text(PhotoSending.outcome(sent: sending.sent, total: sending.total, project: projectName))
            ForEach(Array(sending.problems.prefix(3).enumerated()), id: \.offset) { MessageLine(text: $0.element) }
            if sending.problems.count > 3 { MessageLine(text: "And \(sending.problems.count - 3) more.") }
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

// MARK: The photo library

extension PhotoSource {
    /// The original file of a library photograph (for ProRAW, the DNG), copied out only when its turn comes.
    static func library(_ item: PhotosPickerItem, number: Int) -> PhotoSource {
        PhotoSource(label: "Photograph \(number)") {
            let type = PickedName.type(from: item.supportedContentTypes)
            guard let copy = try await PickedName.load(item, as: type) else { throw CocoaError(.fileReadUnknown) }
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

    /// `Transferable` names its content type statically, so there is one importer per format.
    static func load(_ item: PhotosPickerItem, as type: UTType?) async throws -> URL? {
        guard let type else { return try await item.loadTransferable(type: Picked<AnyImage>.self)?.url }
        if type.conforms(to: .rawImage) { return try await item.loadTransferable(type: Picked<Raw>.self)?.url }
        if type.conforms(to: .heic) { return try await item.loadTransferable(type: Picked<HEIC>.self)?.url }
        if type.conforms(to: .heif) { return try await item.loadTransferable(type: Picked<HEIF>.self)?.url }
        if type.conforms(to: .jpeg) { return try await item.loadTransferable(type: Picked<JPEG>.self)?.url }
        if type.conforms(to: .png) { return try await item.loadTransferable(type: Picked<PNG>.self)?.url }
        if type.conforms(to: .tiff) { return try await item.loadTransferable(type: Picked<TIFF>.self)?.url }
        return try await item.loadTransferable(type: Picked<AnyImage>.self)?.url
    }
}

protocol PickedKind { static var type: UTType { get } }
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
