import Foundation
import UniformTypeIdentifiers

/// One file ready to be read: where it is, the name to send it under, and what to do when done with it.
struct OutgoingFile: Sendable {
    let url: URL
    let filename: String
    var release: @Sendable () -> Void = {}
}

/// A photograph the person picked, opened only when its turn comes.
struct PhotoSource: Sendable {
    /// The name to report when it cannot be opened.
    let label: String
    let open: @Sendable () async throws -> OutgoingFile

    /// A file from Files (a card reader, a drive), read where it is.
    static func file(_ url: URL) -> PhotoSource {
        PhotoSource(label: url.lastPathComponent) {
            let scoped = url.startAccessingSecurityScopedResource()
            return OutgoingFile(url: url, filename: url.lastPathComponent) {
                if scoped { url.stopAccessingSecurityScopedResource() }
            }
        }
    }
}

/// The multipart body of one file upload, written to disk in pieces.
enum UploadBody {
    static func contentType(boundary: String) -> String { "multipart/form-data; boundary=\(boundary)" }

    static func header(filename: String, boundary: String) -> Data {
        let safe = filename.replacingOccurrences(of: "\"", with: "%22")
            .replacingOccurrences(of: "\r", with: "%0D").replacingOccurrences(of: "\n", with: "%0A")
        let mime = UTType(filenameExtension: (filename as NSString).pathExtension)?.preferredMIMEType
            ?? "application/octet-stream"
        return Data(("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(safe)\"\r\n"
            + "Content-Type: \(mime)\r\n\r\n").utf8)
    }

    static func write(source: URL, filename: String, boundary: String, to body: URL) throws {
        try FileManager.default.createDirectory(at: body.deletingLastPathComponent(), withIntermediateDirectories: true)
        try header(filename: filename, boundary: boundary).write(to: body)
        let out = try FileHandle(forWritingTo: body)
        defer { try? out.close() }
        try out.seekToEnd()
        // Coordinated, so a file a provider has not downloaded yet is fetched first.
        var coordination: NSError?
        var failure: Error?
        NSFileCoordinator().coordinate(readingItemAt: source, options: .withoutChanges, error: &coordination) { url in
            do {
                let input = try FileHandle(forReadingFrom: url)
                defer { try? input.close() }
                var more = true
                while more {
                    try autoreleasepool {
                        let piece = try input.read(upToCount: 1 << 20) ?? Data()
                        more = !piece.isEmpty
                        try out.write(contentsOf: piece)
                    }
                }
            } catch {
                failure = error
            }
        }
        if let error = failure ?? coordination { throw error }
        try out.write(contentsOf: Data("\r\n--\(boundary)--\r\n".utf8))
    }
}

/// Sends picked photographs to a project: one run, one file at a time, then the finish.
///
/// Cancel lets the file in flight complete, sends no more, and finishes the run with what arrived.
@MainActor
final class PhotoSending: ObservableObject {
    enum Phase: Equatable { case ready, sending, done }

    @Published private(set) var phase = Phase.ready
    @Published private(set) var sent = 0
    @Published private(set) var total = 0
    @Published private(set) var bytes: Int64 = 0
    @Published private(set) var filename = ""
    @Published private(set) var cancelled = false
    /// What went wrong, in plain words; the first is the one that matters.
    @Published private(set) var problems: [String] = []

    private let delays: [TimeInterval]

    /// Files a dead launch left behind are under here too; each send clears it.
    nonisolated static var scratch: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Recce/upload", isDirectory: true)
    }

    init(delays: [TimeInterval] = [1, 3, 9]) { self.delays = delays }

    nonisolated static func progress(sent: Int, total: Int, bytes: Int64) -> String {
        "\(sent) of \(total) · " + ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    nonisolated static func outcome(sent: Int, total: Int, project: String) -> String {
        if sent == 0 { return "No photographs were sent" }
        let count = sent == total ? "\(sent)" : "\(sent) of \(total)"
        return "\(count) photograph\(total == 1 ? "" : "s") sent to \(project)"
    }

    func cancel() { cancelled = true }

    func send(_ sources: [PhotoSource], to projectID: String, client: StudioClient,
              device: String, workflow: String?) async {
        guard phase != .sending else { return }
        phase = .sending
        sent = 0; bytes = 0; total = sources.count; filename = ""; cancelled = false; problems = []
        try? FileManager.default.removeItem(at: Self.scratch)

        let runID: String
        do {
            runID = try await client.startUpload(projectID: projectID, device: device, count: sources.count,
                                                 workflow: workflow)
        } catch {
            problems = [Self.words(for: error)]
            phase = .ready
            return
        }

        for source in sources {
            if cancelled { break }
            guard await one(source, projectID: projectID, runID: runID, client: client) else { break }
        }

        do {
            try await retrying(stopOnCancel: false) {
                try await client.finishUpload(projectID: projectID, runID: runID)
            }
        } catch {
            problems.append("The Studio did not close the upload. " + Self.words(for: error))
        }
        filename = ""
        phase = .done
    }

    /// False when there is no point trying the next file: the Studio is away or no longer knows the phone.
    private func one(_ source: PhotoSource, projectID: String, runID: String, client: StudioClient) async -> Bool {
        let body = Self.scratch.appendingPathComponent("body-\(UUID().uuidString)")
        let boundary = "recce-" + UUID().uuidString
        defer { try? FileManager.default.removeItem(at: body) }
        let name: String
        do {
            let file = try await source.open()
            defer { file.release() }
            name = file.filename
            filename = name
            try await Task.detached(priority: .userInitiated) {
                try UploadBody.write(source: file.url, filename: file.filename, boundary: boundary, to: body)
            }.value
        } catch {
            problems.append("\(source.label) could not be read.")
            return true
        }
        do {
            let ack = try await retrying(stopOnCancel: true) {
                try await client.uploadFile(projectID: projectID, runID: runID, body: body,
                                            contentType: UploadBody.contentType(boundary: boundary))
            }
            sent += 1
            bytes += ack.bytes
            return true
        } catch let error as StudioError {
            if error.isPermanent, case .http(_, let detail) = error {
                problems.append("The Studio refused \(name): \(detail)")
                return true
            }
            problems.append(Self.words(for: error))
            if case .http(let status, _) = error { return status != 401 }
            return false
        } catch {
            problems.append(Self.words(for: error))
            return false
        }
    }

    /// Up to three more tries for what can pass: a lost connection or a busy Studio.
    private func retrying<T>(stopOnCancel: Bool, _ work: () async throws -> T) async throws -> T {
        var waits = delays[...]
        while true {
            do { return try await work() } catch let error as StudioError {
                if error.isPermanent || error.isAuth || (stopOnCancel && cancelled) { throw error }
                guard let wait = waits.popFirst() else { throw error }
                try await Task.sleep(nanoseconds: UInt64(wait * 1e9))
                if stopOnCancel && cancelled { throw error }
            }
        }
    }

    nonisolated static func words(for error: Error) -> String {
        if let studio = error as? StudioError, studio.isAuth {
            return "This phone is no longer paired with the Studio. Pair it again."
        }
        return error.localizedDescription
    }
}
