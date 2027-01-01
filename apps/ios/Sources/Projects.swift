import CryptoKit
import SwiftUI

enum ProjectName {
    /// The Studio refuses a longer one: a name is one line on its card.
    static let chars = 30

    /// What a project is called when the person gives none.
    static func forToday(_ now: Date = Date()) -> String {
        "Capture " + now.formatted(.dateTime.year().month().day().hour().minute())
    }
}

/// Which Studio and catalog a list of projects belongs to.
struct ProjectScope: Hashable {
    let studio: String
    let catalog: String

    var key: String { "\(studio)\n\(catalog)" }
}

/// The projects opened on this phone, latest first, per Studio and catalog.
struct RecentProjects {
    static let kept = 12
    static let shown = 5
    static let key = "recentProjects"

    var defaults = UserDefaults.standard

    func ids(in scope: ProjectScope) -> [String] {
        (defaults.dictionary(forKey: Self.key)?[scope.key] as? [String]) ?? []
    }

    func opened(_ id: String, in scope: ProjectScope) {
        var all = defaults.dictionary(forKey: Self.key) ?? [:]
        all[scope.key] = Array(([id] + ids(in: scope).filter { $0 != id }).prefix(Self.kept))
        defaults.set(all, forKey: Self.key)
    }

    /// What the Recent row shows: a project that is gone or archived drops out; with none opened here, the
    /// ones the Studio changed last.
    static func row(_ all: [ProjectSummary], opened: [String], count: Int = shown) -> [ProjectSummary] {
        let found = opened.compactMap { id in all.first { $0.id == id && $0.archived != true } }
        return found.isEmpty ? ProjectSummary.recent(all, count: count) : Array(found.prefix(count))
    }
}

/// The last list read, so that an unreachable Studio still shows what it had.
struct ProjectListCache {
    static let key = "cachedProjects"

    private struct Kept: Codable {
        let scope: String
        let projects: [ProjectSummary]
    }

    var defaults = UserDefaults.standard

    func save(_ projects: [ProjectSummary], in scope: ProjectScope) {
        defaults.set(try? JSONEncoder().encode(Kept(scope: scope.key, projects: projects)), forKey: Self.key)
    }

    func load(in scope: ProjectScope) -> [ProjectSummary] {
        guard let data = defaults.data(forKey: Self.key), let kept = try? JSONDecoder().decode(Kept.self, from: data),
              kept.scope == scope.key else { return [] }
        return kept.projects
    }
}

/// Where the person was: the open project, if any.
enum OpenProject {
    static let key = "openProject"

    static func restored(_ defaults: UserDefaults = .standard) -> [String] {
        defaults.string(forKey: key).map { [$0] } ?? []
    }

    static func save(_ path: [String], _ defaults: UserDefaults = .standard) {
        if let id = path.last { defaults.set(id, forKey: key) } else { defaults.removeObject(forKey: key) }
    }

    /// The path once a list has been read: a project that is no longer there is left.
    static func kept(_ path: [String], listed: [String]) -> [String] {
        path.allSatisfy(listed.contains) ? path : []
    }
}

/// What one project card says.
struct ProjectCard: Equatable {
    enum Mark: Equatable {
        case fullPass
        case placed(percent: Int)
        case complete, partial, poor

        /// The engine judges a pass; the app has no line of its own. Nil from an older Studio, which
        /// says nothing, and for a state this app does not know.
        init?(_ outcome: Outcome?) {
            switch outcome?.state {
            case "complete": self = .complete
            case "partial": self = outcome?.poor == true ? .poor : .partial
            default: return nil
            }
        }

        /// As apps/studio/src/lib/passes.ts `outcomeWords` says them.
        var words: String {
            switch self {
            case .fullPass: return "Full pass"
            case .placed(let p): return "\(p)% placed"
            case .complete: return "Photographs placed"
            case .partial: return "Partial result"
            case .poor: return "Poor result"
            }
        }

        var symbol: String { self == .partial || self == .poor ? "exclamationmark.triangle" : "cube" }
        var colour: Color { self == .poor ? Ink.error : self == .partial ? Ink.warn : Ink.truth }
    }

    let name: String
    let photographs: String?
    let mark: Mark?
    let initial: String
    /// Nil when the project has neither a picture nor a photograph.
    let pictureKey: String?
    let spoken: String

    init(_ project: ProjectSummary) {
        name = project.name
        let count = project.photoCount.map { "\($0) photograph\($0 == 1 ? "" : "s")" }
        photographs = count
        if project.hasFullPass != true {
            mark = nil
        } else if let judged = Mark(project.outcome) {
            mark = judged
        } else if let share = project.placedShare {
            mark = .placed(percent: Int((share * 100).rounded()))
        } else {
            mark = .fullPass
        }
        initial = project.name.first { $0.isLetter || $0.isNumber }.map { String($0).uppercased() } ?? "?"
        pictureKey = ThumbnailStore.key(project)
        let said: String?
        switch mark {
        case .fullPass: said = "full pass"
        case .placed(let p): said = "\(p) percent placed"
        case .complete: said = "photographs placed"
        case .partial: said = "warning, partial result"
        case .poor: said = "warning, poor result"
        case nil: said = nil
        }
        spoken = [name, count, said, project.archived == true ? "archived" : nil].compactMap { $0 }.joined(separator: ", ")
    }

    /// Every project for the grid: newest activity first, narrowed by name or tag; archived ones apart.
    static func grid(_ all: [ProjectSummary], query: String) -> (current: [ProjectSummary], archived: [ProjectSummary]) {
        let found = all.filter { p in
            query.isEmpty || p.name.localizedCaseInsensitiveContains(query)
                || (p.tags ?? []).contains { $0.localizedCaseInsensitiveContains(query) }
        }.sorted { ($0.updatedAt ?? "") > ($1.updatedAt ?? "") }
        return (found.filter { $0.archived != true }, found.filter { $0.archived == true })
    }
}

/// The projects' pictures, in memory and in Caches. A key holds the project's `updated_at` and the picture's
/// own time, so a changed one is read again.
@MainActor
final class ThumbnailStore {
    static let shared = ThumbnailStore(folder: FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Recce/thumbnails", isDirectory: true))

    private let folder: URL
    private let memory = NSCache<NSString, UIImage>()

    init(folder: URL) { self.folder = folder }

    nonisolated static func key(_ project: ProjectSummary) -> String? {
        let photo = project.latestPhoto.map { "\($0.runId)/\($0.photoId)" }
        guard let taken = project.thumbnail ?? photo else { return nil }
        return "\(prefix(project.id))\(digest("\(project.updatedAt ?? "")|\(taken)"))"
    }

    private nonisolated static func prefix(_ projectID: String) -> String { digest(projectID) + "-" }

    private nonisolated static func digest(_ text: String) -> String {
        SHA256.hash(data: Data(text.utf8)).prefix(10).map { String(format: "%02x", $0) }.joined()
    }

    func kept(_ key: String) -> UIImage? {
        if let image = memory.object(forKey: key as NSString) { return image }
        guard let image = UIImage(contentsOfFile: folder.appendingPathComponent(key).path) else { return nil }
        memory.setObject(image, forKey: key as NSString)
        return image
    }

    /// The picture for this key, read with `fetch` once; an older one of the project when the Studio gives none.
    func image(for project: ProjectSummary, fetch: () async throws -> Data) async -> UIImage? {
        guard let key = Self.key(project) else { return nil }
        if let image = kept(key) { return image }
        let older = ((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [])
            .filter { $0.hasPrefix(Self.prefix(project.id)) }
        guard let data = try? await fetch(), let image = UIImage(data: data) else {
            return older.first.flatMap(kept)
        }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for name in older { try? FileManager.default.removeItem(at: folder.appendingPathComponent(name)) }
        try? data.write(to: folder.appendingPathComponent(key))
        memory.setObject(image, forKey: key as NSString)
        return image
    }
}

/// What the phone holds of one project's captures.
struct PhoneWaiting: Equatable {
    let projectID: String
    let projectName: String
    var waiting = 0
    var rejected = 0
    var damaged = 0
    var held: String?

    var words: String {
        var parts: [String] = []
        if waiting > 0 { parts.append("\(waiting) photograph\(waiting == 1 ? "" : "s") to send") }
        if rejected > 0 { parts.append("\(rejected) rejected") }
        if damaged > 0 { parts.append("\(damaged) damaged in transit") }
        if let held, waiting > 0 { parts.append(held) }
        return parts.joined(separator: " · ")
    }
}

/// A send of photographs or videos, as far as the screens care.
struct SendState: Equatable {
    let projectID: String
    let projectName: String
    var line: String
}

/// A line on the Projects screen for work the phone still holds.
struct WorkBanner: Equatable, Identifiable {
    enum Opens: Equatable {
        case send
        case project(String)
        case settings
    }

    let id: String
    let line: String
    let opens: Opens

    static func all(send: SendState?, waiting: [PhoneWaiting], listed: [String]) -> [WorkBanner] {
        var out: [WorkBanner] = send.map { send -> [WorkBanner] in
            // On a list of projects the line has to say whose it is.
            let line = send.line.contains(send.projectName) ? send.line : "\(send.projectName): \(send.line)"
            return [WorkBanner(id: "send", line: line, opens: .send)]
        } ?? []
        out += waiting.map {
            WorkBanner(id: $0.projectID, line: "\($0.projectName): \($0.words)",
                       opens: listed.contains($0.projectID) ? .project($0.projectID) : .settings)
        }
        return out
    }
}

/// GET /projects/{id}: what the project screen's header adds to the summary.
struct ProjectDetail: Decodable, Equatable {
    struct Run: Decodable, Equatable {
        let startedAt: String?
    }
    let runs: [Run]
}

/// A full pass's outcome, as the Studio states it.
struct Outcome: Codable, Hashable {
    let state: String
    var poor: Bool? = nil
}

/// GET /projects/{id}/phone, the part the project screen shows (recon.service.phone_copies).
struct PhoneSummary: Decodable, Equatable {
    /// The newest full pass asked for, while it waits or runs, or after it failed.
    struct Job: Decodable, Equatable {
        let state: String
        var progress: Double? = nil
        var error: String? = nil
    }
    struct Pass: Decodable, Equatable {
        let madeAt: String?
    }
    struct Photographs: Decodable, Equatable {
        let sent: Int
        /// Absent for a pass on the device's own poses: nothing was placed by matching.
        var placed: Int? = nil
        var added: Int? = nil
        var removed: Int? = nil
    }
    let pass: Pass?
    var photographs: Photographs? = nil
    var line: String? = nil
    var running: Bool? = nil
    /// Absent from an older Studio, which says `running` alone.
    var latestJob: Job? = nil
    var outcome: Outcome? = nil
    var offers: PhoneOffers? = nil
}

/// GET /projects/{id}/scale, what the size rests on.
struct SizeState: Decodable, Equatable {
    var state: String? = nil
    var checked: Bool? = nil
    /// Whether the model's own metres are the photographs' GPS; absent from an older Studio.
    var gps: Bool? = nil

    /// As apps/studio/src/lib/phone/results.ts `sizeWords` says it.
    var words: String {
        // Markers are trusted to have been printed at 100% and to lie flat: nothing checked that.
        if state == "scaled-by-markers" { return "sized from markers" }
        if checked == true || state == "metric-checked" { return "size checked" }
        if state == "from-reference" { return "size from a given distance" }
        if state == "from-bars" { return "size from scale bars" }
        if state == "from-points" { return "size from control points" }
        if state == "metric-from-priors" {
            return gps == true ? "size from the photographs' GPS" : "size from the phone's positions"
        }
        return "size unknown"
    }
}

/// The blocks of a project's screen, from what is known so far.
struct ProjectBlocks: Equatable {
    enum Results: Equatable {
        case view(line: String?, made: String?, outOfDate: String?)
        case noFullPass
    }

    /// A pass under way, or that the last one failed.
    struct Job: Equatable {
        let text: String
        let failed: Bool
    }

    struct Line: Equatable, Identifiable {
        enum Opens: Equatable { case send, settings }
        let id: String
        let text: String
        let opens: Opens
    }

    let header: String
    let results: Results
    let mark: ProjectCard.Mark?
    let job: Job?
    let onThisPhone: [Line]
    let canStart: Bool
    /// What the Studio offers, as it says it; nothing from a Studio that offers nothing.
    let starts: [PhoneOffers.Offer]
    let additions: [PhoneOffers.Offer]
    let stop: String?
    let seen: String?

    /// The words for a project without a pass: the Studio is named only where the phone cannot start one.
    var noPass: String { starts.isEmpty && stop == nil ? Self.noPassWords : "No full pass yet." }

    static let noPassWords = "No full pass yet. Start one in the Studio."

    init(project: ProjectSummary, detail: ProjectDetail?, phone: PhoneSummary?, size: SizeState?,
         send: SendState?, waiting: [PhoneWaiting], keptVideos: (count: Int, bytes: Int64),
         reachable: Bool, busy: Bool = false, timeZone: TimeZone = .current) {
        var head: [String] = []
        if let n = project.photoCount { head.append("\(n) photograph\(n == 1 ? "" : "s")") }
        if let runs = detail?.runs {
            head.append("\(runs.count) run\(runs.count == 1 ? "" : "s")")
            if let last = runs.compactMap({ Self.date($0.startedAt) }).max() {
                head.append("last capture " + Self.words(last, "d MMM", timeZone))
            }
        }
        header = head.joined(separator: " · ")

        // The phone's own answer is newer than the list's.
        let hasPass = phone.map { $0.pass != nil } ?? (project.hasFullPass == true)
        if hasPass {
            let placed = phone?.photographs.flatMap { p in p.placed.map { "\($0) of \(p.sent) photographs placed" } }
            let line = phone?.line ?? [placed, size?.words].compactMap { $0 }.joined(separator: " · ")
            let added = phone?.photographs?.added ?? 0, removed = phone?.photographs?.removed ?? 0
            let since = [added > 0 ? "\(added) photograph\(added == 1 ? "" : "s") added" : nil,
                         removed > 0 ? "\(removed) deleted or rejected" : nil].compactMap { $0 }
            results = .view(line: line.isEmpty ? nil : line,
                            made: Self.date(phone?.pass?.madeAt).map { Self.words($0, "d MMM HH:mm", timeZone) },
                            outOfDate: since.isEmpty ? nil : "Out of date: \(since.joined(separator: ", ")) since")
        } else {
            results = .noFullPass
        }
        // The phone's own answer where there is one; the list's before it has come.
        mark = hasPass ? ProjectCard.Mark(phone.map { $0.outcome } ?? project.outcome) : nil
        job = Self.said(phone)

        var lines: [Line] = []
        if let send, send.projectID == project.id { lines.append(Line(id: "send", text: send.line, opens: .send)) }
        for w in waiting where w.projectID == project.id {
            lines.append(Line(id: "captures", text: w.words, opens: .settings))
        }
        if keptVideos.count > 0 {
            let size = ByteCountFormatter.string(fromByteCount: keptVideos.bytes, countStyle: .file)
            lines.append(Line(id: "videos", text: "\(keptVideos.count) video cop\(keptVideos.count == 1 ? "y" : "ies") "
                              + "kept, not confirmed by the Studio · \(size)", opens: .settings))
        }
        onThisPhone = lines
        canStart = reachable && !busy
        starts = phone?.offers?.starts ?? []
        additions = hasPass ? phone?.offers?.additions ?? [] : []
        stop = phone?.offers?.stop
        seen = phone?.offers?.seen
    }

    private static func said(_ phone: PhoneSummary?) -> Job? {
        switch phone?.latestJob?.state {
        case "failed":
            let why = phone?.latestJob?.error.flatMap { $0.isEmpty ? nil : $0 } ?? "no reason given"
            return Job(text: "The last full pass failed: \(why)", failed: true)
        case "queued":
            return Job(text: "A full pass is waiting to start.", failed: false)
        case "running":
            let share = phone?.latestJob?.progress.map { " · \(Int(($0 * 100).rounded()))%" }
            return Job(text: "A full pass is running" + (share ?? "."), failed: false)
        default:
            return phone?.running == true ? Job(text: "A full pass is running.", failed: false) : nil
        }
    }

    static func date(_ text: String?) -> Date? {
        guard let text else { return nil }
        // The Studio writes some times with microseconds, which the formatter does not read.
        let whole = text.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression)
        return ISO8601DateFormatter().date(from: whole)
    }

    static func words(_ date: Date, _ format: String, _ zone: TimeZone) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.timeZone = zone
        f.dateFormat = format
        return f.string(from: date)
    }
}
