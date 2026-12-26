import Foundation

/// A photograph whose RAW original could not be read, so that a rendition went in its place.
struct RawLost: Codable, Equatable, Sendable {
    /// The format that went, such as "JPEG".
    let sentAs: String
    /// The RAW type and why it was not read, such as "DNG: the picker gave no file".
    let reason: String
}

/// What one batch of picked photographs came to, and the words for it: a headline and one line under it.
struct UploadReport: Equatable {
    enum Why: Codable, Equatable {
        case cancelled, unreadable, tooLarge, notPhotograph, missing, damaged
        case refused(String)
        case failed(String)
        /// A library photograph not prepared before the app was closed.
        case chooseAgain
        /// A video there is no room to prepare.
        case noRoom
        /// Sent whole, and the Studio found at the finish that it cannot read it; it keeps the bytes.
        case unreadableThere(String)
        /// Not tried, or not finished, once the send stopped; the message says why it stopped.
        case stopped

        var words: String {
            switch self {
            case .cancelled: return "cancelled"
            case .unreadable: return "could not be read"
            case .tooLarge: return "over 200 MB"
            case .notPhotograph: return "not a photograph"
            case .missing: return "did not arrive"
            case .damaged: return "damaged in transit"
            case .refused(let reason): return "refused (\(reason))"
            case .failed(let reason): return "not accepted (\(reason))"
            case .chooseAgain: return "because Recce was closed first: open Add photographs and choose them again"
            case .stopped: return "after that"
            case .noRoom: return "for want of free space on this phone"
            case .unreadableThere(let reason): return "(\(reason))"
            }
        }
    }

    struct NotSent: Equatable {
        let why: Why
        var name: String?
        /// The file's place in the batch, from 1.
        var index: Int?
    }

    /// The import's counts, from the runs it made.
    struct Imported: Codable, Equatable {
        var stored = 0
        var duplicates = 0
        var unreadable = 0
        var failed = 0
        var unreadableNames: [String] = []
        var failedNames: [String] = []
    }

    /// A video whose run did not end plainly `done`.
    struct VideoNote: Codable, Equatable {
        var name: String?
        let state: String
        var reason: String?

        var words: String {
            guard let reason else { return state == "cancelled" ? "cancelled on the Studio" : "it failed there" }
            // The Studio writes a time as 00:41; here it reads 0:41.
            return reason.replacingOccurrences(of: #"\b0(\d:)"#, with: "$1", options: .regularExpression)
        }
    }

    enum Import: Codable, Equatable {
        case pending, counted(Imported), unconfirmed
        /// What the Studio made of the videos; `videos` counts those it took frames from.
        case frames(kept: Int, videos: Int, notes: [VideoNote])
    }

    struct Downgrade: Equatable {
        let name: String
        let lost: RawLost
    }

    var total = 0
    var video = false
    /// What the finish said the Studio holds; nil while nothing is confirmed.
    var received: Int?
    var imported = Import.pending
    var notSent: [NotSent] = []
    var downgraded: [Downgrade] = []
    var message: String?
    var closeFailed = false
    /// The Studio no longer has the upload, so nothing sent to it counts.
    var gone = false

    /// Takes the Studio's account of each file over the phone's: what it holds was sent after all, and what
    /// it lacks without the phone knowing is listed with the Studio's reason.
    mutating func take(_ items: [UploadFinished.Item]) {
        // `unverified` is held too: the file is there, only without a hash to check it against.
        let holds = { (item: UploadFinished.Item) in ["verified", "duplicate", "unverified"].contains(item.status) }
        let held = Set(items.filter(holds).compactMap(\.index))
        notSent.removeAll { $0.index.map(held.contains) ?? false }
        let known = Set(notSent.compactMap(\.index))
        for item in items where !holds(item) && !(item.index.map(known.contains) ?? false) {
            let why: Why
            switch item.status {
            case "missing": why = .missing
            case "mismatch": why = .damaged
            case "dropped": why = .cancelled
            // One the phone heard refused is listed already, so this one it believed sent.
            case "rejected" where item.index != nil: why = .unreadableThere(item.reason ?? "no reason given")
            default: why = .refused(item.reason ?? "by the Studio")
            }
            notSent.append(NotSent(why: why, name: item.name, index: item.index))
        }
    }

    static let goneMessage = "The Studio no longer has this upload: send again."

    static func words(for error: Error) -> String {
        if let studio = error as? StudioError {
            if studio.isAuth { return "This phone is no longer paired with the Studio. Pair it again." }
            if studio.isNotFound { return goneMessage }
        }
        return error.localizedDescription
    }

    /// Takes the Studio's word over the phone's own tally.
    mutating func account(for finished: UploadFinished) {
        received = video ? (finished.runs ?? []).filter { $0.video != nil }.count : finished.photos
        // No run was made, so there is nothing to wait for.
        if finished.runs?.isEmpty == true && imported == .pending {
            imported = video ? .frames(kept: 0, videos: 0, notes: []) : .counted(Imported())
        }
        if let items = finished.items { return take(items) }
        let known = Set(notSent.compactMap(\.name))
        let unheard = (finished.refused ?? []).filter { !known.contains($0) }
        notSent += unheard.map { .init(why: .refused("by the Studio"), name: $0) }
        let refused = notSent.filter {
            switch $0.why {
            case .tooLarge, .notPhotograph, .refused: return true
            default: return false
            }
        }.count
        let unexplained = (finished.missing ?? 0) - (notSent.count - refused)
        if unexplained > 0 { notSent += (1...unexplained).map { _ in .init(why: .missing) } }
    }

    private static func counted(_ count: Int, _ noun: String) -> String { "\(count) \(noun)\(count == 1 ? "" : "s")" }

    private var videoHeadline: String {
        guard !gone, let received else {
            return closeFailed && !gone ? "The Studio confirmed no videos" : "No videos were sent"
        }
        if received == 0 { return keptUnreadable ? "No videos were taken" : "No videos were sent" }
        if case .frames(let kept, let videos, let notes) = imported {
            if videos == 0 { return "No frames were taken" }
            let line = Self.counted(videos, "video") + " · " + Self.counted(kept, "frame") + " kept"
            guard total == 1, let short = notes.first(where: { $0.state == "done_short" }) else { return line }
            return line + " · " + short.words
        }
        let number = received == total ? "\(received)" : "\(received) of \(total)"
        let sent = "\(number) video\(total == 1 ? "" : "s") sent"
        return imported == .pending ? sent + " · the Studio is taking frames" : sent
    }

    func headline(project: String) -> String {
        if video { return videoHeadline }
        guard !gone, let received else {
            return closeFailed && !gone ? "The Studio confirmed no photographs" : "No photographs were sent"
        }
        var count = received
        if case .counted(let counts) = imported {
            count = counts.stored
            if count == 0 && counts.duplicates > 0 { return "No new photographs for \(project)" }
        }
        if count == 0 { return keptUnreadable ? "No photographs were taken" : "No photographs were sent" }
        let number = count == total ? "\(count)" : "\(count) of \(total)"
        return "\(number) photograph\(total == 1 ? "" : "s") sent to \(project)"
    }

    /// Whether the line under the headline is bad news rather than a note.
    var troubled: Bool {
        if gone || message != nil || !notSent.isEmpty || !downgraded.isEmpty { return true }
        if case .counted(let counts) = imported { return counts.unreadable > 0 || counts.failed > 0 }
        if case .frames(_, _, let notes) = imported { return notes.contains { $0.state != "done_short" } }
        return false
    }

    var detail: String? {
        if gone { return Self.goneMessage }
        var lines = message.map { [$0] } ?? []
        let unread = notSent.filter { if case .unreadableThere = $0.why { return true }; return false }
        let others = notSent.filter { !unread.contains($0) }
        if !unread.isEmpty {
            lines.append("The Studio could not read \(unread.count) and keeps \(unread.count == 1 ? "it" : "them"): "
                + Self.grouped(unread) + ".")
        }
        if !others.isEmpty {
            let grouped = Self.grouped(others)
            lines.append("Not sent: " + (video ? grouped.replacingOccurrences(of: "open Add photographs",
                                                                             with: "open Add video") : grouped) + ".")
        }
        if video {
            if case .frames(_, _, let notes) = imported { lines += said(notes) }
            if received != nil && imported == .unconfirmed { lines.append("The Studio has not confirmed the frames.") }
        } else if received != nil {
            lines += Self.said(downgraded)
            switch imported {
            case .frames: break
            case .pending: lines.append("The Studio is storing them.")
            case .unconfirmed: lines.append("The Studio has not confirmed the import yet.")
            case .counted(let counts):
                var parts: [String] = []
                if counts.duplicates > 0 { parts.append("\(counts.duplicates) already in the project") }
                // Those the finish already named are not said twice.
                let named = Set(unread.compactMap(\.name))
                let unreadable = counts.unreadable - unread.count
                if unreadable > 0 {
                    parts.append("\(unreadable) the Studio could not read"
                        + Self.listed(counts.unreadableNames.filter { !named.contains($0) }, of: unreadable))
                }
                if counts.failed > 0 {
                    parts.append("\(counts.failed) the Studio could not store"
                        + Self.listed(counts.failedNames, of: counts.failed))
                }
                if !parts.isEmpty { lines.append(parts.joined(separator: "; ") + ".") }
            }
        }
        return lines.isEmpty ? nil : lines.joined(separator: " ")
    }

    private var keptUnreadable: Bool {
        notSent.contains { if case .unreadableThere = $0.why { return true }; return false }
    }

    /// One line a video. A run that was cancelled or failed keeps its video at the Studio, to be taken again there.
    private func said(_ notes: [VideoNote]) -> [String] {
        notes.compactMap { note in
            let name = note.name ?? "a video"
            switch note.state {
            case "done_short": return total == 1 ? nil : "\(name): \(note.words)."
            case "cancelled", "failed":
                return "The Studio has \(total == 1 ? "the video" : name); its frames were not taken: \(note.words)."
            default: return "No frames from \(name): \(note.words)."
            }
        }
    }

    /// A sentence for each format that went instead of a RAW original, with the first one's reason.
    private static func said(_ all: [Downgrade]) -> [String] {
        var formats: [String] = []
        for item in all where !formats.contains(item.lost.sentAs) { formats.append(item.lost.sentAs) }
        return formats.map { format in
            let same = all.filter { $0.lost.sentAs == format }
            let whose = same.count == 1 ? "its RAW original" : "their RAW originals"
            return "\(same.count) sent as \(format)" + listed(same.map(\.name), of: same.count)
                + ": \(whose) could not be read (\(same[0].lost.reason))."
        }
    }

    /// By reason, in the order the reasons came up.
    private static func grouped(_ all: [NotSent]) -> String {
        var reasons: [Why] = []
        for item in all where !reasons.contains(item.why) { reasons.append(item.why) }
        return reasons.map { why in
            let same = all.filter { $0.why == why }
            if why == .stopped && reasons.count == 1 { return "\(same.count)" }
            return "\(same.count) \(why.words)" + listed(same.compactMap(\.name), of: same.count)
        }.joined(separator: "; ")
    }

    /// The first three names, and how many more there are.
    private static func listed(_ names: [String], of count: Int) -> String {
        guard !names.isEmpty else { return "" }
        let first = names.prefix(3)
        let more = count - first.count
        return " (" + first.joined(separator: ", ") + (more > 0 ? " and \(more) more" : "") + ")"
    }
}

/// What a file that did not go through means for the rest of the batch.
enum FileVerdict: Equatable {
    case skip(UploadReport.Why)
    case stop(String)
    case gone

    static func of(_ error: StudioError, name: String) -> FileVerdict {
        if case .mismatch = error { return .skip(.damaged) }
        guard case .http(let status, let detail) = error else {
            return .stop(error.localizedDescription + ".")
        }
        let reason = detail.hasPrefix(name + " ") ? String(detail.dropFirst(name.count + 1)) : detail
        switch status {
        case 401: return .stop("This phone is no longer paired with the Studio. Pair it again.")
        case 404: return .gone
        case 426: return .stop("This Studio needs a newer Recce app: update the app.")
        case 413: return .skip(.tooLarge)
        case 422: return .skip(reason.contains("not a photograph") ? .notPhotograph : .refused(reason))
        case 503: return .stop("The Studio is not ready: \(detail).")
        case 507: return .stop("The Studio's disk is full.")
        default: return .skip(error.isPermanent ? .refused(reason) : .failed(reason))
        }
    }
}
