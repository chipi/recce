import CryptoKit
import Foundation
import UniformTypeIdentifiers

/// One file ready to be read: where it is, the name to send it under, and what to do when done with it.
struct OutgoingFile: Sendable {
    let url: URL
    let filename: String
    /// Set when the picker offered a RAW original and this is not it.
    var rawLost: RawLost? = nil
    var release: @Sendable () -> Void = {}
}

/// A photograph the person picked, opened only when its turn comes.
struct PhotoSource: Sendable {
    /// The name to report when it cannot be opened.
    let label: String
    /// The file's name and size, where they are known without opening it.
    var declared: (@Sendable () -> (name: String, bytes: Int)?)?
    /// How to find the file again after a relaunch, where it can be.
    var bookmark: (@Sendable () -> Data?)?
    var libraryID: String?
    /// The content types the picker offered, for a library photograph.
    var offered: [String]?
    var raw = false
    var video = false
    let open: @Sendable () async throws -> OutgoingFile

    /// A file from Files (a card reader, a drive), read where it is.
    static func file(_ url: URL) -> PhotoSource {
        let declared: @Sendable () -> (name: String, bytes: Int)? = {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            guard let bytes = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize else { return nil }
            return (url.lastPathComponent, bytes)
        }
        let bookmark: @Sendable () -> Data? = {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            return try? url.bookmarkData()
        }
        var source = PhotoSource(label: url.lastPathComponent, declared: declared, bookmark: bookmark) {
            let scoped = url.startAccessingSecurityScopedResource()
            return OutgoingFile(url: url, filename: url.lastPathComponent) {
                if scoped { url.stopAccessingSecurityScopedResource() }
            }
        }
        source.raw = WorkflowFit.rawExtensions.contains(url.pathExtension.lowercased())
        source.video = VideoFile.isVideo(url.lastPathComponent)
        return source
    }

    /// A file from Files, found again after a relaunch by the bookmark the record keeps.
    static func bookmarked(_ data: Data) -> PhotoSource {
        PhotoSource(label: "A file from Files") {
            var stale = false
            let url = try URL(resolvingBookmarkData: data, bookmarkDataIsStale: &stale)
            return try await file(url).open()
        }
    }
}

/// Where the library's originals are copied while they are prepared; cleared at launch.
enum PickScratch {
    static var folder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Recce/upload", isDirectory: true)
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
    /// SHA-256, taken from the pieces as they are copied, follows it in the body and is returned.
    @discardableResult
    static func write(source: URL, filename: String, index: Int, boundary: String, to body: URL) throws -> String {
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
        return sha256
    }
}
