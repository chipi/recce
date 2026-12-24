import CryptoKit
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
    /// The file's name and size, where they are known without opening it.
    var declared: (@Sendable () -> (name: String, bytes: Int)?)?
    let open: @Sendable () async throws -> OutgoingFile

    /// A file from Files (a card reader, a drive), read where it is.
    static func file(_ url: URL) -> PhotoSource {
        let declared: @Sendable () -> (name: String, bytes: Int)? = {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            guard let bytes = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize else { return nil }
            return (url.lastPathComponent, bytes)
        }
        return PhotoSource(label: url.lastPathComponent, declared: declared) {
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

    /// `index` is the file's place in the batch, from 1, so the Studio can say which are missing. The file's
    /// SHA-256, taken from the pieces as they are copied, follows it in the body.
    static func write(source: URL, filename: String, index: Int, boundary: String, to body: URL) throws {
        try FileManager.default.createDirectory(at: body.deletingLastPathComponent(), withIntermediateDirectories: true)
        let place = "--\(boundary)\r\nContent-Disposition: form-data; name=\"index\"\r\n\r\n\(index)\r\n"
        try (Data(place.utf8) + header(filename: filename, boundary: boundary)).write(to: body)
        let out = try FileHandle(forWritingTo: body)
        defer { try? out.close() }
        try out.seekToEnd()
        // Coordinated, so a file a provider has not downloaded yet is fetched first.
        var coordination: NSError?
        var failure: Error?
        var hash = SHA256()
        NSFileCoordinator().coordinate(readingItemAt: source, options: .withoutChanges, error: &coordination) { url in
            do {
                let input = try FileHandle(forReadingFrom: url)
                defer { try? input.close() }
                var more = true
                while more {
                    try autoreleasepool {
                        let piece = try input.read(upToCount: 1 << 20) ?? Data()
                        more = !piece.isEmpty
                        hash.update(data: piece)
                        try out.write(contentsOf: piece)
                    }
                }
            } catch {
                failure = error
            }
        }
        if let error = failure ?? coordination { throw error }
        let sha256 = hash.finalize().map { String(format: "%02x", $0) }.joined()
        try out.write(contentsOf: Data(("\r\n--\(boundary)\r\nContent-Disposition: form-data; name=\"sha256\"\r\n\r\n"
            + "\(sha256)\r\n--\(boundary)--\r\n").utf8))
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
    /// What went wrong while sending, in plain words.
    @Published private(set) var problems: [String] = []
    @Published private(set) var report = UploadReport()

    private let delays: [TimeInterval]
    /// The waits before each look at the running import.
    private let checks: [TimeInterval]
    /// Places in the batch, from 1, the Studio has acknowledged.
    private var acknowledged: Set<Int> = []

    /// Files a dead launch left behind are under here too; each send clears it.
    nonisolated static var scratch: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Recce/upload", isDirectory: true)
    }

    init(delays: [TimeInterval] = [1, 3, 9], checks: [TimeInterval] = Array(repeating: 1, count: 60)) {
        self.delays = delays
        self.checks = checks
    }

    nonisolated static func progress(sent: Int, total: Int, bytes: Int64) -> String {
        "\(sent) of \(total) · " + ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    func headline(project: String) -> String { report.headline(project: project) }
    var detail: String? { report.detail }

    func cancel() { cancelled = true }

    func send(_ sources: [PhotoSource], to projectID: String, client: StudioClient,
              device: String, workflow: String?) async {
        guard phase != .sending else { return }
        phase = .sending
        sent = 0; bytes = 0; total = sources.count; filename = ""; cancelled = false; problems = []
        acknowledged = []
        report = UploadReport(total: sources.count)
        try? FileManager.default.removeItem(at: Self.scratch)

        let runID: String
        do {
            let declared = await Task.detached(priority: .userInitiated) { Self.declared(sources) }.value
            runID = try await client.startUpload(projectID: projectID, device: device, count: sources.count,
                                                 items: declared, workflow: workflow)
        } catch {
            problems = [Self.words(for: error)]
            phase = .ready
            return
        }

        let batch = Batch(sources: sources, projectID: projectID, runID: runID, client: client)
        for index in stride(from: 1, through: sources.count, by: 1) {
            if cancelled || report.message != nil || report.gone {
                let why: UploadReport.Why = report.message == nil ? .cancelled : .stopped
                report.notSent += (index...sources.count).map { .init(why: why, index: $0) }
                break
            }
            await one(index, of: batch)
        }

        let finished = report.gone ? nil : await finish(batch)
        filename = ""
        phase = .done
        if let finished { await count(finished, of: batch) }
    }

    /// Every file, or none: the Files ones are known before they are opened, the library's are not.
    nonisolated private static func declared(_ sources: [PhotoSource]) -> [DeclaredFile] {
        let known = sources.enumerated().compactMap { offset, source in
            source.declared?().map { DeclaredFile(index: offset + 1, name: $0.name, bytes: $0.bytes) }
        }
        return known.count == sources.count ? known : []
    }

    private struct Batch {
        let sources: [PhotoSource]
        let projectID: String
        let runID: String
        let client: StudioClient
    }

    private func one(_ index: Int, of batch: Batch) async {
        let source = batch.sources[index - 1]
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
                try UploadBody.write(source: file.url, filename: file.filename, index: index,
                                     boundary: boundary, to: body)
            }.value
        } catch {
            // The reason is said: on a phone there is nowhere else to read it.
            let why = (error as? PickedName.Unreadable).map { " (\($0.localizedDescription))" } ?? ""
            problems.append("\(source.label) could not be read\(why).")
            lose(index, .init(why: .unreadable, name: source.label))
            return
        }
        do {
            let ack = try await retrying(stopOnCancel: true) {
                try await batch.client.uploadFile(projectID: batch.projectID, runID: batch.runID, body: body,
                                                  contentType: UploadBody.contentType(boundary: boundary))
            }
            if acknowledged.insert(index).inserted {
                sent += 1
                bytes += ack.bytes
            }
        } catch {
            let studio = error as? StudioError ?? .transport(error.localizedDescription)
            if cancelled && !studio.isPermanent && !studio.isAuth {
                lose(index, .init(why: .cancelled))
                return
            }
            switch FileVerdict.of(studio, name: name) {
            case .skip(let why):
                if case .http(_, let detail) = studio, studio.isPermanent {
                    problems.append("The Studio refused \(name): \(detail)")
                } else {
                    problems.append(Self.words(for: studio))
                }
                lose(index, .init(why: why, name: name))
            case .stop(let message):
                problems.append(Self.words(for: studio))
                report.message = message
                lose(index, .init(why: .stopped))
            case .gone:
                problems.append(UploadReport.goneMessage)
                report.gone = true
            }
        }
    }

    private func lose(_ index: Int, _ item: UploadReport.NotSent) {
        acknowledged.remove(index)
        sent = acknowledged.count
        var item = item
        item.index = index
        report.notSent.append(item)
    }

    /// Closes the upload, sending once more what the Studio says did not arrive. Nil when nothing is confirmed.
    private func finish(_ batch: Batch) async -> UploadFinished? {
        do {
            var reply = try await close(batch, partial: acknowledged.count < batch.sources.count)
            if case .missing(let indices) = reply {
                for index in indices where batch.sources.indices.contains(index - 1) {
                    if cancelled || report.message != nil || report.gone { break }
                    await one(index, of: batch)
                }
                if report.gone { return nil }
                // A resend that failed is already counted; the finish then takes what there is.
                reply = try await close(batch, partial: !report.notSent.isEmpty)
                if case .missing(let still) = reply {
                    for index in still where acknowledged.contains(index) {
                        lose(index, .init(why: .missing, name: batch.sources[index - 1].label))
                    }
                    reply = try await close(batch, partial: true)
                }
            }
            guard case .finished(let finished) = reply else { return nil }
            account(for: finished)
            return finished
        } catch StudioError.http(404, _) {
            report.gone = true
        } catch StudioError.http(422, _) where acknowledged.isEmpty {
            // Nothing arrived, so there is nothing to import.
        } catch {
            report.closeFailed = true
            if report.message == nil {
                report.message = "The Studio did not close the upload. " + Self.words(for: error)
            }
        }
        return nil
    }

    private func close(_ batch: Batch, partial: Bool) async throws -> FinishReply {
        try await retrying(stopOnCancel: false) {
            try await batch.client.finishUpload(projectID: batch.projectID, runID: batch.runID, partial: partial)
        }
    }

    /// Takes the Studio's word over the phone's own tally.
    private func account(for finished: UploadFinished) {
        report.received = finished.photos
        if let items = finished.items { return report.take(items) }
        let known = Set(report.notSent.compactMap(\.name))
        let unheard = (finished.refused ?? []).filter { !known.contains($0) }
        report.notSent += unheard.map { .init(why: .refused("by the Studio"), name: $0) }
        let refused = report.notSent.filter {
            switch $0.why {
            case .tooLarge, .notPhotograph, .refused: return true
            default: return false
            }
        }.count
        let unexplained = (finished.missing ?? 0) - (report.notSent.count - refused)
        if unexplained > 0 { report.notSent += (1...unexplained).map { _ in .init(why: .missing) } }
    }

    /// Waits for the import's runs to end and reports their counts.
    private func count(_ finished: UploadFinished, of batch: Batch) async {
        let wanted = Set((finished.runs ?? []).map(\.runId))
        for wait in wanted.isEmpty ? [] : checks {
            try? await Task.sleep(nanoseconds: UInt64(wait * 1e9))
            let runs: [ImportRun]
            do {
                runs = try await batch.client.importRuns(projectID: batch.projectID)
            } catch StudioError.http(404, _) {
                break
            } catch {
                continue
            }
            let ours = runs.filter { wanted.contains($0.runId) }
            guard ours.count == wanted.count,
                  ours.allSatisfy({ $0.endedAt != nil && $0.import?.stored != nil }) else { continue }
            var total = UploadReport.Imported()
            for counts in ours.compactMap(\.import) {
                total.stored += counts.stored ?? 0
                total.duplicates += counts.duplicates ?? 0
                total.unreadable += counts.unreadable ?? 0
                total.failed += counts.failed ?? 0
                total.unreadableNames += counts.unreadableNames ?? []
                total.failedNames += counts.failedNames ?? []
            }
            report.imported = .counted(total)
            return
        }
        report.imported = .unconfirmed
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
        if let studio = error as? StudioError {
            if studio.isAuth { return "This phone is no longer paired with the Studio. Pair it again." }
            if studio.isNotFound { return UploadReport.goneMessage }
        }
        return error.localizedDescription
    }
}
