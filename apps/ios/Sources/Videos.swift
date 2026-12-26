import AVFoundation
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

enum VideoFile {
    static let extensions: Set<String> = ["mp4", "mov", "m4v"]
    /// The most the Studio takes for one video.
    static let largest: Int64 = 8 * 1024 * 1024 * 1024
    static let fileTypes: [UTType] = [.mpeg4Movie, .quickTimeMovie]
        + ["m4v"].compactMap { UTType(filenameExtension: $0) }

    static func isVideo(_ name: String) -> Bool { extensions.contains((name as NSString).pathExtension.lowercased()) }

    static func seconds(of url: URL) async -> Double? {
        guard let time = try? await AVURLAsset(url: url).load(.duration), time.seconds.isFinite else { return nil }
        return time.seconds
    }

    static func picture(of url: URL, to destination: URL, pixels: Int = 240) async {
        let generator = AVAssetImageGenerator(asset: AVURLAsset(url: url))
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: pixels, height: pixels)
        guard let image = try? await generator.image(at: .zero).image,
              let data = UIImage(cgImage: image).jpegData(compressionQuality: 0.7) else { return }
        try? data.write(to: destination)
    }

    static func length(_ seconds: Double) -> String {
        let all = Int(seconds.rounded())
        let tail = String(format: "%02d", all % 60)
        guard all >= 3600 else { return "\(all / 60):\(tail)" }
        return "\(all / 3600):" + String(format: "%02d", all / 60 % 60) + ":" + tail
    }
}

/// Room for the one copy a video needs on the phone: its request body.
enum VideoRoom {
    static let margin: Int64 = 300_000_000

    static func fits(bytes: Int64, free: Int64) -> Bool { bytes <= free - margin }

    struct Short: LocalizedError, Equatable {
        let bytes: Int64
        var errorDescription: String? {
            "Not enough free space on this phone for this video ("
                + ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
                + "). Free some and choose it again."
        }
    }

    struct TooLarge: Error {}
}

/// A library video copied into the app's scratch folder, if there is room for it.
struct PickedVideo: Transferable {
    enum Result: Sendable { case copied(URL), noRoom(Int64) }
    let result: Result

    static func take(_ file: URL, into folder: URL, free: Int64) throws -> Result {
        let bytes = Int64(try file.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0)
        guard VideoRoom.fits(bytes: bytes, free: free) else { return .noRoom(bytes) }
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let name = file.lastPathComponent
        let copy = folder.appendingPathComponent(VideoFile.isVideo(name) ? name : name + ".mov")
        try FileManager.default.copyItem(at: file, to: copy)
        return .copied(copy)
    }

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .movie) { received in
            let folder = PickScratch.folder.appendingPathComponent(UUID().uuidString, isDirectory: true)
            return PickedVideo(result: try take(received.file, into: folder, free: Prefs.freeBytes()))
        }
    }
}

extension PhotoSource {
    static func video(_ item: PhotosPickerItem, number: Int) -> PhotoSource {
        var source = PhotoSource(label: "Video \(number)", libraryID: item.itemIdentifier,
                                 offered: item.supportedContentTypes.map(\.identifier)) {
            guard let picked = try await item.loadTransferable(type: PickedVideo.self) else {
                throw PickedName.Unreadable(type: "video", reason: "the picker gave no file")
            }
            switch picked.result {
            case .noRoom(let bytes): throw VideoRoom.Short(bytes: bytes)
            case .copied(let url):
                return OutgoingFile(url: url, filename: url.lastPathComponent) {
                    try? FileManager.default.removeItem(at: url.deletingLastPathComponent())
                }
            }
        }
        source.video = true
        return source
    }
}

/// A video's request body, the phone's copy of it until the Studio has taken its frames. It outlives its send.
struct VideoCopy: Codable, Equatable {
    let sendID: String
    let index: Int
    let projectID: String
    var name: String
    let sha256: String
    /// The Studio answered with the phone's own hash.
    var verified = false
    /// The runs that take its frames, known once the upload is finished.
    var runIDs: [String] = []
}

extension VideoCopy {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sendID = try c.decode(String.self, forKey: .sendID)
        index = try c.decode(Int.self, forKey: .index)
        projectID = try c.decode(String.self, forKey: .projectID)
        name = try c.decode(String.self, forKey: .name)
        sha256 = try c.decode(String.self, forKey: .sha256)
        verified = try c.decodeIfPresent(Bool.self, forKey: .verified) ?? false
        runIDs = try c.decodeIfPresent([String].self, forKey: .runIDs) ?? []
    }
}
