import AVFoundation
import Photos
import SwiftUI

/// A Studio as runs and sends remember it: its key where it has one, else its address.
enum StudioIdentity {
    static func of(pin: String?, address: String) -> String {
        if let pin { return pin }
        var text = address.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        for prefix in ["http://", "https://"] where text.hasPrefix(prefix) { text.removeFirst(prefix.count) }
        while text.hasSuffix("/") { text.removeLast() }
        return "address:" + text
    }
}

/// A pairing the person has to agree to: it replaces a Studio, or is not encrypted.
struct PairQuestion: Equatable {
    struct Current: Equatable {
        let name: String
        let address: String
        let sending: Int
        let waiting: Int
    }

    let newName: String
    let newAddress: String
    let replaces: Current?
    let encrypted: Bool

    static let unencrypted = "Not encrypted: anyone on this network can read the photographs and the login. "
        + "Use only on a network you trust."

    /// A token alone is not a pairing: the Keychain keeps it past a reinstall, which forgets the address.
    static func paired(token: String?, address: String) -> Bool { token != nil && !address.isEmpty }

    var needsAsking: Bool { replaces != nil || !encrypted }

    var title: String { replaces == nil ? "Pair without encryption?" : "Pair another Studio?" }

    var message: String {
        var lines: [String] = []
        if let now = replaces {
            lines.append("This phone is paired with \(now.name) at \(now.address). Pair with \(newName) at \(newAddress) instead?")
            var held: [String] = []
            if now.sending > 0 { held.append("\(now.sending) photograph\(now.sending == 1 ? "" : "s") being sent will be abandoned") }
            if now.waiting > 0 {
                held.append("\(now.waiting) captured photograph\(now.waiting == 1 ? "" : "s") stay on the phone, held for \(now.name)")
            }
            if !held.isEmpty { lines.append(held.joined(separator: "; ") + ".") }
        }
        if !encrypted { lines.append(Self.unencrypted) }
        return lines.joined(separator: "\n\n")
    }

    static func encrypted(scheme: String, pin: String?) -> Bool { scheme == "https" && pin != nil }
}

/// Whether the camera may be used.
enum CameraAccess: Equatable {
    case allowed, notAsked, refused

    init(_ status: AVAuthorizationStatus) {
        switch status {
        case .authorized: self = .allowed
        case .notDetermined: self = .notAsked
        default: self = .refused
        }
    }

    static let refusedWords = "Recce cannot use the camera. Allow it in Settings, under Recce Capture, then come back."
}

/// The tracking dot: never green unless frames are arriving.
enum TrackDot: Equatable {
    case good, limited, noFrames

    static let staleAfter: TimeInterval = 1

    static func of(lastFrame: Date?, now: Date, limited: Bool) -> TrackDot {
        guard let lastFrame, now.timeIntervalSince(lastFrame) < staleAfter else { return .noFrames }
        return limited ? .limited : .good
    }
}

/// The one line that says what is wrong, on the capture and project screens.
struct StatusLine: Equatable {
    let text: String
    var pairAgain = false

    static func of(captureError: String?, queueError: String?, pairingLost: Bool, freeBytes: Int64,
                   waiting: Int) -> StatusLine? {
        if pairingLost {
            return StatusLine(text: "The Studio no longer accepts this phone. Pair again.", pairAgain: true)
        }
        if freeBytes < CaptureController.stopBelowBytes {
            let many = "\(waiting) photograph\(waiting == 1 ? "" : "s") wait\(waiting == 1 ? "s" : "") to be sent"
            return StatusLine(text: "The phone is full: \(many).")
        }
        return (captureError ?? queueError).map { StatusLine(text: Plain.of($0).short) }
    }
}

/// Plain words for what a Studio or the system says, the technical text kept behind "Details".
enum Plain {
    static func of(_ text: String) -> (short: String, detail: String?) {
        if let range = text.range(of: #"The Studio answers (\d{3}): "#, options: .regularExpression) {
            let code = Int(text[range].filter(\.isNumber)) ?? 0
            let said = String(text[..<range.lowerBound])
            let short: String
            switch code {
            case 401, 403: short = "The Studio no longer accepts this phone. Pair again."
            case 404: short = "The Studio does not have this any more."
            case 409: short = "The Studio is busy with this. Try again in a moment."
            case 426: short = "This Studio needs a newer Recce app: update the app."
            case 413: short = "The Studio finds this file too large."
            case 507: short = "The Studio's disk is full."
            case 500...599: short = "The Studio had a problem. Try again."
            default: short = "The Studio did not accept this."
            }
            return (said + short, String(text[range.lowerBound...]))
        }
        if let range = text.range(of: "unexpected answer") {
            return (String(text[..<range.lowerBound]) + "the Studio's answer was not understood. Update the Studio.",
                    String(text[range.lowerBound...]))
        }
        return (text, nil)
    }
}

/// The screen stays on while anyone needs it: one user's release does not switch off another's.
@MainActor
final class Awake {
    static let shared = Awake { UIApplication.shared.isIdleTimerDisabled = $0 }

    private var holders: Set<String> = []
    private let apply: (Bool) -> Void

    init(apply: @escaping (Bool) -> Void) { self.apply = apply }

    func set(_ who: String, _ on: Bool) {
        if on { holders.insert(who) } else { holders.remove(who) }
        apply(!holders.isEmpty)
    }
}

/// Server ids that become folder names on the phone.
enum SafeID {
    static func valid(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 64 && id != "." && !id.contains("..")
            && id.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || "._-".contains($0)) }
    }
}

/// Copies of photographs the phone still holds, under names a person can tell apart, for saving elsewhere.
enum Export {
    static func copies(_ files: [URL], named prefix: String) -> [URL] {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("export/\(prefix)", isDirectory: true)
        try? FileManager.default.removeItem(at: folder)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return files.compactMap { file in
            let index = file.deletingLastPathComponent().lastPathComponent.prefix { $0.isNumber }
            let copy = folder.appendingPathComponent("\(prefix)-\(index).\(file.pathExtension)")
            return (try? FileManager.default.copyItem(at: file, to: copy)) == nil ? nil : copy
        }
    }

    /// The number saved.
    static func toPhotos(_ files: [URL]) async throws -> Int {
        guard await PHPhotoLibrary.requestAuthorization(for: .addOnly) == .authorized else {
            throw CocoaError(.fileWriteNoPermission)
        }
        try await PHPhotoLibrary.shared().performChanges {
            for file in files { PHAssetCreationRequest.forAsset().addResource(with: .photo, fileURL: file, options: nil) }
        }
        return files.count
    }

    /// What a delete says before it happens.
    static func deleteWords(_ count: Int) -> String {
        "Delete \(count) photograph\(count == 1 ? "" : "s")? \(count == 1 ? "It exists" : "They exist") nowhere else."
    }
}

/// Save to Photos, share or save to Files, for files the phone holds.
struct SaveActions: View {
    let files: [URL]
    let name: String
    @State private var copies: [URL] = []
    @State private var said: String?

    var body: some View {
        Group {
            Button {
                Task {
                    do { said = "Saved \(try await Export.toPhotos(copies)) to Photos." } catch {
                        said = "Not saved to Photos. Allow it in Settings, or save to Files."
                    }
                }
            } label: { Label("Save to Photos", systemImage: "photo.on.rectangle") }
            ShareLink(items: copies) { Label("Save to Files or share", systemImage: "folder") }
            if let said { Text(said).font(.caption).foregroundStyle(.secondary) }
        }
        .onAppear { copies = Export.copies(files, named: name) }
    }
}

/// After an interruption ARKit looks for the room it knew; past `giveUpAfter` the capture starts another world.
struct Relocalisation: Equatable {
    enum Outcome: Equatable { case nothing, found, giveUp }

    static let giveUpAfter: TimeInterval = 15

    private(set) var looking = false
    private var since: TimeInterval?

    mutating func interrupted() {
        looking = true
        since = nil
    }

    mutating func resumed(at time: TimeInterval) {
        if looking { since = time }
    }

    mutating func frame(normal: Bool, at time: TimeInterval) -> Outcome {
        guard looking, let since else { return .nothing }
        if normal {
            looking = false
            return .found
        }
        guard time - since > Self.giveUpAfter else { return .nothing }
        looking = false
        return .giveUp
    }
}

/// What the phone's heat does to Video.
enum Heat: Equatable {
    case fine, hot, tooHot

    init(_ state: ProcessInfo.ThermalState) {
        switch state {
        case .serious: self = .hot
        case .critical: self = .tooHot
        default: self = .fine
        }
    }

    func rate(_ chosen: Double) -> Double? {
        switch self {
        case .fine: return chosen
        case .hot: return min(chosen, 0.5)
        case .tooHot: return nil
        }
    }

    var words: String? {
        switch self {
        case .fine: return nil
        case .hot: return "The phone is hot: Video takes fewer frames."
        case .tooHot: return "The phone is too hot: capture waits until it cools."
        }
    }
}

/// How far the phone is from level, held either way.
enum Level {
    static func off(roll: Double) -> Double { abs(roll - 90 * (roll / 90).rounded()) }
}
