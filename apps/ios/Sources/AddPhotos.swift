import ImageIO
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// The Studio's workflow for what was picked from the library or Files.
enum WorkflowFit {
    static let capture = "iphone"
    static let rawExtensions: Set<String> = ["dng", "nef", "arw", "raf", "cr2", "cr3", "orf", "rw2", "pef", "srw"]

    /// Nil, so that the upload follows the project's, when nothing is picked or the Studio has no such one.
    static func id(for sources: [PhotoSource], offered: [WorkflowChoice]) -> String? {
        guard !sources.isEmpty else { return nil }
        let wanted = sources.allSatisfy(\.video) ? "action" : sources.allSatisfy(\.raw) ? "dslr" : "camera"
        return offered.contains { $0.id == wanted } ? wanted : nil
    }

    static func label(_ choice: WorkflowChoice) -> String {
        choice.id == capture ? "\(choice.name) (for capture in the app)" : choice.name
    }
}

/// Sends photographs or videos taken elsewhere (the Camera app, a card in a reader) into the chosen project.
struct AddPhotosView: View {
    enum Purpose: String, Identifiable {
        case photographs, videos
        /// The send there is, opened from its line on a project or the list of projects.
        case status
        var id: String { rawValue }
    }

    var purpose = Purpose.photographs

    @EnvironmentObject var app: AppState
    @EnvironmentObject var sends: SendCoordinator
    @Environment(\.dismiss) private var dismiss
    @State private var library: [PhotosPickerItem] = []
    @State private var sources: [PhotoSource] = []
    @State private var files = false
    @State private var workflows: [WorkflowChoice] = []
    /// The person's own choice, once made; `.some(nil)` is "follows the project".
    @State private var override: String??
    @State private var message: String?
    @State private var outcomeSeen = false
    @State private var clearing = false
    @State private var confirmClear = false

    static let fileTypes: [UTType] = [.rawImage, .image]
        + ["dng", "nef", "arw", "raf", "cr2", "cr3", "orf", "rw2", "heic", "jpg", "jpeg", "png"]
            .compactMap { UTType(filenameExtension: $0) }

    var body: some View {
        NavigationStack {
            Group {
                // A send whose videos the Studio is still reading does not stand in the way of another.
                if let record = sends.record, !record.awaitingFrames || purpose == .status {
                    sent(record)
                } else {
                    List {
                        if sends.starting {
                            Section { Text("Starting") }
                        } else if sources.isEmpty {
                            choose
                        } else {
                            review
                        }
                    }
                }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Close") { dismiss() } }
        }
        .fileImporter(isPresented: $files, allowedContentTypes: videos ? VideoFile.fileTypes : Self.fileTypes,
                      allowsMultipleSelection: true) { result in
            override = nil
            switch result {
            case .success(let urls): sources = urls.map(PhotoSource.file)
            case .failure(let error): message = error.localizedDescription
            }
        }
        .onChange(of: library) { _, items in
            override = nil
            sources = items.enumerated().map {
                videos ? PhotoSource.video($1, number: $0 + 1) : PhotoSource.library($1, number: $0 + 1)
            }
        }
        .task { workflows = (try? await app.client?.workflows()) ?? [] }
        .onDisappear { if outcomeSeen { sends.acknowledge() } }
    }

    private var videos: Bool { purpose == .videos }

    private var title: String {
        let sent = sends.record.flatMap { !$0.awaitingFrames || purpose == .status ? $0.isVideo : nil }
        return sent ?? videos ? "Add video" : "Add photographs"
    }

    private var chosen: String? { override ?? WorkflowFit.id(for: sources, offered: workflows) }

    @ViewBuilder private var choose: some View {
        Section {
            PhotosPicker(selection: $library, matching: videos ? .videos : .images, preferredItemEncoding: .current,
                         photoLibrary: .shared()) {
                Text("From the photo library").foregroundStyle(.primary)
            }
            Button { files = true } label: { Text("From Files").foregroundStyle(.primary) }
            MessageLine(text: message)
        }
    }

    @ViewBuilder private var review: some View {
        Section {
            Text("\(sources.count) \(videos ? "video" : "photograph")\(sources.count == 1 ? "" : "s")")
            if !workflows.isEmpty {
                Picker("Workflow", selection: Binding(get: { chosen }, set: { override = .some($0) })) {
                    Text("Follows the project").tag(String?.none)
                    ForEach(workflows) { Text(WorkflowFit.label($0)).tag(String?.some($0.id)) }
                }
                .pickerStyle(.menu)
            }
        }
        Section {
            Button("Send") { send() }.disabled(app.busy)
            MessageLine(text: message ?? app.message)
        }
    }

    /// The send while it goes and after: the count, the mosaic and, at the end, the result.
    private func sent(_ record: SendRecord) -> some View {
        let report = record.report
        let arrived = record.isDone && !report.troubled && (report.received ?? 0) > 0
        return ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack(spacing: 16) {
                    ProgressRing(fraction: Double(record.sent) / Double(max(1, record.total)), complete: arrived)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(verbatim: "\(record.sent) of \(record.total)").font(.largeTitle.weight(.heavy).monospacedDigit())
                            .contentTransition(.numericText())
                            .accessibilityLabel("\(record.sent) of \(record.total) sent")
                        Text(ByteCountFormatter.string(fromByteCount: record.bytesSent + sends.bytesFlowing,
                                                       countStyle: .file))
                            .font(.footnote.monospacedDigit()).foregroundStyle(Ink.dim)
                    }
                }
                if let pace = record.paceLine {
                    Text(pace).font(.footnote.monospacedDigit()).foregroundStyle(Ink.dim)
                }
                if let wait = sends.mobileWait {
                    MobileWaitCard(wait: wait) { sends.sendNowOverMobile() }
                }
                if !record.isDone { MessageLine(text: record.problem) }
                if !record.isDone, let full = record.full { fullStudio(full) }
                if record.isDone {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(report.headline(project: record.projectName)).font(.headline)
                        if let detail = report.detail {
                            Text(detail).font(.footnote).foregroundStyle(report.troubled ? Ink.error : Ink.dim)
                        }
                    }
                    .onAppear {
                        outcomeSeen = true
                        UINotificationFeedbackGenerator().notificationOccurred(arrived ? .success : .warning)
                    }
                }
                if record.isVideo {
                    VideoTiles(record: record, sending: sends.sendingIndex, flowing: sends.bytesFlowing,
                               thumbnail: sends.thumbnail)
                } else {
                    MosaicView(record: record, sending: sends.sendingIndex, thumbnail: sends.thumbnail)
                }
                if let note = record.note(waiting: sends.mobileWait) {
                    Text(note).font(.footnote).foregroundStyle(Ink.dim)
                }
                if record.isDone {
                    Button("Done") { dismiss() }.frame(maxWidth: .infinity)
                } else {
                    Button("Cancel", role: .destructive) { sends.cancel() }.disabled(record.cancelled)
                        .frame(maxWidth: .infinity)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
        }
        .background(Ink.bg)
    }

    /// What holds the Studio's disk, and the one button that clears it.
    private func fullStudio(_ full: StudioFull) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("The Studio's disk is full", systemImage: "externaldrive.badge.exclamationmark")
                .font(.headline).foregroundStyle(Ink.warn)
            Text(full.words).font(.subheadline)
            ForEach(full.uploads) { upload in
                VStack(alignment: .leading, spacing: 2) {
                    Text(app.projects.first { $0.id == upload.projectId }?.name ?? "A project not listed here")
                        .font(.footnote.weight(.semibold))
                    Text([ByteCountFormatter.string(fromByteCount: upload.bytes, countStyle: .file),
                          ProjectBlocks.date(upload.at)?.formatted(date: .abbreviated, time: .shortened)]
                        .compactMap { $0 }.joined(separator: " · "))
                        .font(.caption).foregroundStyle(Ink.dim)
                }
            }
            Button { confirmClear = true } label: { PrimaryLabel(title: "Clear them", icon: "trash") }
                .disabled(clearing)
                .confirmationDialog(full.confirmWords, isPresented: $confirmClear, titleVisibility: .visible) {
                    Button("Clear them", role: .destructive) {
                        clearing = true
                        Task { await sends.clearUnfinished(); clearing = false }
                    }
                }
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(14)
        .background(Ink.panel, in: RoundedRectangle(cornerRadius: 18))
    }

    private func send() {
        message = nil
        Task {
            guard app.client?.token != nil else {
                message = "This phone is not paired with a Studio."
                return
            }
            await app.holdingCatalog {
                // Sent before the list arrived, the photographs would take the project's workflow unasked.
                if workflows.isEmpty { workflows = (try? await app.client?.workflows()) ?? [] }
                let workflow = chosen
                guard let project = await app.projectForPhotographs(workflow: workflow) else { return }
                message = await sends.send(sources, to: project.id, named: project.name,
                                           device: UIDevice.current.name, workflow: workflow)
                if message == nil { sources = []; library = []; override = nil }
            }
        }
    }
}

// MARK: The photo library

extension PhotoSource {
    /// The original file of a library photograph (for ProRAW, the DNG), copied out only when its turn comes.
    static func library(_ item: PhotosPickerItem, number: Int) -> PhotoSource {
        let offered = item.supportedContentTypes
        var source = PhotoSource(label: "Photograph \(number)", libraryID: item.itemIdentifier,
                                 offered: offered.map(\.identifier)) {
            let type = PickedName.type(from: offered)
            let loaded = try await PickedName.load(item, as: type, number: number)
            let folder = loaded.url.deletingLastPathComponent()
            let lost = PickedName.rawLost(offered: offered, way: loaded.way, got: loaded.type,
                                          reason: loaded.rawFailure)
            // Named for what it is: a rendition is never given the RAW's extension.
            let named = lost == nil ? type : loaded.type
            return OutgoingFile(url: loaded.url,
                                filename: PickedName.filename(original: loaded.url.lastPathComponent, type: named,
                                                              number: number),
                                rawLost: lost) {
                try? FileManager.default.removeItem(at: folder)
            }
        }
        source.raw = offered.contains { $0.conforms(to: .rawImage) }
        return source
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

    /// A RAW original was offered and what was read is not it: the photograph is still sent, and said so.
    static func rawLost(offered: [UTType], way: Way, got: UTType?, reason: String?) -> RawLost? {
        guard let raw = offered.first(where: { $0.conforms(to: .rawImage) }), way != .dng, way != .raw,
              got?.conforms(to: .rawImage) != true else { return nil }
        let name = { (type: UTType) in type.preferredFilenameExtension?.uppercased() ?? type.identifier }
        return RawLost(sentAs: got.map(name) ?? "another format",
                       reason: "\(name(raw)): \(reason ?? "the picker gave no file")")
    }

    /// What was read: the file, the way that gave it, its type, and why no RAW way did.
    struct Loaded {
        let url: URL
        let way: Way
        let type: UTType?
        var rawFailure: String?
    }

    /// The type of a file's content, else the one its name says.
    static func content(of url: URL) -> UTType? {
        if let source = CGImageSourceCreateWithURL(url as CFURL, nil),
           let id = CGImageSourceGetType(source) as String?, let type = UTType(id) { return type }
        return UTType(filenameExtension: url.pathExtension)
    }

    /// A copy of the item's file in the scratch folder, by the first way that gives one.
    static func load(_ item: PhotosPickerItem, as type: UTType?, number: Int) async throws -> Loaded {
        var last = "the picker gave no file"
        var rawFailure: String?
        for way in ways(for: type) {
            do {
                if let url = try await file(item, by: way, type: type, number: number) {
                    return Loaded(url: url, way: way, type: content(of: url), rawFailure: rawFailure)
                }
            } catch {
                last = error.localizedDescription
                // The most exact way's reason is the one worth saying.
                if (way == .dng || way == .raw) && rawFailure == nil { rawFailure = last }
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
            let folder = PickScratch.folder.appendingPathComponent(UUID().uuidString, isDirectory: true)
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
            let folder = PickScratch.folder.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let copy = folder.appendingPathComponent(received.file.lastPathComponent)
            try FileManager.default.copyItem(at: received.file, to: copy)
            return Picked(url: copy)
        }
    }
}
