import Foundation
import os
import simd

/// What the Studio has said about one photograph.
enum PhotoStatus: Equatable {
    case sent, placed, confirmed, held(String)

    var label: String {
        switch self {
        case .sent: return "sent"
        case .placed: return "placed"
        case .confirmed: return "confirmed"
        case .held(let reason): return HeldWords.short[reason].map { "held · \($0)" } ?? "held"
        }
    }
}

/// Why the Studio holds a photograph, by the engine's code. A code with no words here is never shown.
enum HeldWords {
    static let short = [
        "pose_not_solved": "pose not solved", "no_pairs_matched": "no match",
        "too_few_matches": "few matches", "not_checked": "not checked",
        "too_few_tracks": "few shared points", "disagrees_with_device": "pose disagrees",
        "component_not_aligned": "separate piece",
    ]

    private static let long = [
        "pose_not_solved": "the pose did not solve", "no_pairs_matched": "no photograph matched it",
        "too_few_matches": "too few matches", "not_checked": "not checked yet",
        "too_few_tracks": "too few points are shared with the others",
        "disagrees_with_device": "it disagrees with the phone's pose",
        "component_not_aligned": "it is in a separate piece that did not join",
    ]

    /// The end of a run's line: each reason once, the most frequent first.
    static func sentence(_ held: [String: Int]) -> String {
        let counted = held.reduce(into: [String: Int]()) { $0[long[$1.key] ?? "another reason", default: 0] += $1.value }
        let said = counted.sorted { ($1.value, $0.key) < ($0.value, $1.key) }.map { "\($0.key) (\($0.value))" }
        return "Held because " + said.joined(separator: ", ") + "."
    }
}

/// One open gap from the Studio's list, with its centre in ARKit's world (the phone's own frame).
struct GapItem: Identifiable, Equatable {
    let id: String
    let kind: String
    let score: Double
    let centre: SIMD3<Float>?
    let radius: Float
    let title: String
    let where_: String?
    let instruction: String?
    /// The Studio's own few words for what to do (about 34 characters), when it sends them.
    let studioShort: String?
    /// The centre in the Studio's world (z up), and the photographs that saw the gap.
    let studioCentre: SIMD3<Double>?
    let photos: [String]
    let runs: [String]
    /// The kind in plain words, what goes wrong if the gap stays, and the nearest photograph: a newer
    /// Studio's.
    let label: String?
    let why: String?
    let from: Anchor?

    /// The boundary of the missing area, in the Studio's world; empty from a Studio that sends none.
    let outline: [SIMD3<Double>]
    /// Where the Studio says to stand and look.
    let viewpoints: [Viewpoint]
    /// A Studio that sends the list, even empty, has judged where it is safe to stand: the phone does not guess.
    let sendsViewpoints: Bool

    struct Viewpoint: Equatable {
        let position: SIMD3<Double>
        let lookAt: SIMD3<Double>
    }

    struct Anchor: Equatable {
        let photoID: String
        let runID: String
    }

    /// The Studio's world is ARKit's with z up (`YUP_TO_ZUP` in `recon.capture_set`): x, -z, y.
    /// Back to ARKit's y-up world: x, z, -y.
    static func arkit(fromStudio c: [Double]) -> SIMD3<Float>? {
        guard c.count == 3 else { return nil }
        return SIMD3(Float(c[0]), Float(c[2]), Float(-c[1]))
    }

    init?(json g: [String: Any]) {
        guard let id = g["id"] as? String, (g["status"] as? [String: Any])?["state"] as? String == "open",
              let text = g["text"] as? [String: Any], let title = text["title"] as? String else { return nil }
        self.id = id
        kind = g["kind"] as? String ?? ""
        score = (g["severity"] as? [String: Any])?["score"] as? Double ?? 0
        let region = g["region"] as? [String: Any]
        let raw = region?["centre"] as? [Double]
        centre = raw.flatMap(Self.arkit(fromStudio:))
        studioCentre = raw.flatMap { $0.count == 3 ? SIMD3($0[0], $0[1], $0[2]) : nil }
        studioShort = (text["short"] as? String ?? g["short"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        let evidence = g["evidence"] as? [String: Any]
        photos = evidence?["photos"] as? [String] ?? []
        runs = evidence?["runs"] as? [String] ?? []
        radius = Float(region?["radius"] as? Double ?? 0.2)
        self.title = title
        where_ = text["where"] as? String
        instruction = text["instruction"] as? String
        func point(_ value: Any?) -> SIMD3<Double>? {
            (value as? [Double]).flatMap { $0.count == 3 ? SIMD3($0[0], $0[1], $0[2]) : nil }
        }
        outline = Array(((g["outline"] as? [Any]) ?? []).compactMap(point).prefix(64))
        sendsViewpoints = g["viewpoints"] != nil
        viewpoints = ((g["viewpoints"] as? [[String: Any]]) ?? []).compactMap { view in
            guard let from = point(view["position"]), let to = point(view["look_at"]) else { return nil }
            return Viewpoint(position: from, lookAt: to)
        }
        label = (text["label"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        why = text["why"] as? String
        let anchor = (g["place"] as? [String: Any])?["from"] as? [String: Any]
        if let photo = anchor?["photo_id"] as? String, let run = anchor?["run_id"] as? String {
            from = Anchor(photoID: photo, runID: run)
        } else {
            from = nil
        }
    }
}

/// The Studio's side of a run, from its event stream: each photograph's status and the open gaps.
/// The stream reconnects with a growing delay and reloads the gap list when it comes back.
@MainActor
final class LiveRun: ObservableObject {
    @Published private(set) var status: [Int: PhotoStatus] = [:]
    @Published private(set) var gaps: [GapItem] = []
    @Published private(set) var connected = false
    /// Photographs the Studio held since the last read, so the coverage veil can take their cover back.
    @Published private(set) var newlyHeld: [Int] = []

    private static let log = Logger(subsystem: "io.github.chipi.recce.capture", category: "events")
    private var indexOf: [String: Int] = [:]
    /// Events can arrive before the upload's acknowledgement names the photograph: they wait here.
    private var early: [String: PhotoStatus] = [:]
    private var task: Task<Void, Never>?
    /// The run whose photographs' events count; nil until it is made at the Studio.
    private var runID: String?

    func start(client: StudioClient, projectID: String, runID: String?) {
        stop()
        self.runID = runID
        status = [:]; gaps = []; newlyHeld = []; indexOf = [:]; early = [:]
        task = Task { [weak self] in
            await EventStream.follow(
                open: { try await client.eventLines(projectID: projectID) },
                connected: {
                    // Subscribe first, then read the list: a gaps_updated in between is not lost.
                    self?.connected = true
                    try? await self?.reloadGaps(client: client, projectID: projectID)
                    if let id = self?.runID { try? await self?.reloadPlaced(client: client, projectID: projectID, runID: id) }
                },
                event: { self?.handle($0, $1, runID: self?.runID ?? "") },
                disconnected: { self?.connected = false })
        }
    }

    func began(_ runID: String) { self.runID = runID }

    /// Stops and forgets the run's photographs and gaps.
    func clear() {
        stop()
        runID = nil
        status = [:]; gaps = []; newlyHeld = []; indexOf = [:]; early = [:]
    }

    func stop() {
        task?.cancel()
        task = nil
        connected = false
    }

    /// The queue's acknowledgement ties the Studio's photo id to the phone's index.
    func acknowledged(index: Int, photoID: String) {
        indexOf[photoID] = index
        if let s = early.removeValue(forKey: photoID) {
            status[index] = s
            if case .held = s { newlyHeld.append(index) }
        } else if status[index] == nil {
            status[index] = .sent
        }
    }

    func takeHeld() -> [Int] {
        defer { newlyHeld = [] }
        return newlyHeld
    }

    /// After a relaunch or a lost connection: the photographs the Studio has placed and held, from its
    /// preview (`cameras` and `held`).
    private func reloadPlaced(client: StudioClient, projectID: String, runID: String) async throws {
        let data = try await client.preview(projectID: projectID)
        guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let cams = obj["cameras"] as? [[String: Any]] else { return }
        for cam in cams where cam["run_id"] as? String == runID {
            guard let id = cam["photo_id"] as? String, let index = Self.index(of: id) else { continue }
            if case .held = status[index] { continue }
            status[index] = cam["confirmed"] as? Bool == true ? .confirmed : .placed
        }
        for h in (obj["held"] as? [[String: Any]]) ?? [] where h["run_id"] as? String == runID {
            guard let id = h["photo_id"] as? String, let index = Self.index(of: id) else { continue }
            status[index] = .held(h["reason"] as? String ?? "")
        }
    }

    /// The app names each upload after its index (`000042.jpg`), and the Studio keeps the name as the photo id.
    static func index(of photoID: String) -> Int? {
        Int((photoID as NSString).deletingPathExtension)
    }

    private func reloadGaps(client: StudioClient, projectID: String) async throws {
        let data = try await client.gaps(projectID: projectID)
        if let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any] { setGaps(obj["gaps"]) }
    }

    private func setGaps(_ list: Any?) {
        gaps = ((list as? [[String: Any]]) ?? []).compactMap(GapItem.init(json:)).sorted { $0.score > $1.score }
        Self.log.info("gaps: \(self.gaps.count) open")
    }

    func handle(_ event: String, _ data: String, runID: String) {
        guard let obj = try? JSONSerialization.jsonObject(with: Data(data.utf8)) as? [String: Any] else { return }
        switch event {
        case "photo_placed", "photo_confirmed", "photo_registered":
            guard let cam = obj["camera"] as? [String: Any], cam["run_id"] as? String == runID,
                  let id = cam["photo_id"] as? String else { return }
            let s: PhotoStatus = (event == "photo_confirmed" || cam["confirmed"] as? Bool == true) ? .confirmed : .placed
            guard let index = indexOf[id] ?? Self.index(of: id) else {
                if early.count > 5000 { early.removeAll() }
                if case .held = early[id] {} else { early[id] = s }
                return
            }
            if case .held = status[index] { return }
            status[index] = s
        case "photo_held":
            guard obj["run_id"] as? String == runID, let id = obj["photo_id"] as? String else { return }
            guard let index = indexOf[id] ?? Self.index(of: id) else { early[id] = .held(obj["reason"] as? String ?? ""); return }
            if case .held = status[index] {} else { newlyHeld.append(index) }
            status[index] = .held(obj["reason"] as? String ?? "")
        case "gaps_updated":
            setGaps(obj["gaps"])
        default:
            break
        }
    }
}

/// Follows one of the Studio's event streams until cancelled, reconnecting with a growing delay.
@MainActor
enum EventStream {
    private static let log = Logger(subsystem: "io.github.chipi.recce.capture", category: "events")

    /// `endsWhenMissing` gives up on a 404: a Studio that has no such stream.
    static func follow(open: @MainActor () async throws -> URLSession.AsyncBytes,
                       endsWhenMissing: Bool = false,
                       connected: @MainActor () async -> Void,
                       event: @MainActor (String, String) async -> Void,
                       disconnected: @MainActor () -> Void = {}) async {
        var delay: UInt64 = 1
        while !Task.isCancelled {
            do {
                let lines = try await open().lines
                await connected()
                delay = 1
                var parser = EventParser()
                for try await line in lines {
                    if let (name, data) = parser.feed(line) { await event(name, data) }
                }
            } catch StudioError.http(404, _) where endsWhenMissing {
                return
            } catch StudioError.pinMismatch {
                // Asking again meets the same key; pairing again starts the stream anew.
                disconnected()
                return
            } catch {
                log.error("event stream: \(error.localizedDescription, privacy: .public)")
            }
            disconnected()
            try? await Task.sleep(nanoseconds: delay * 1_000_000_000)
            delay = min(delay * 2, 30)
        }
    }
}

/// Server-sent events as the Studio writes them: `id:`, `event:`, then one `data:` line. `AsyncBytes.lines`
/// drops the blank line that ends a message, so a message ends at its `data:` line, and an `id:` or `event:`
/// line also closes one left open. A message without `event:` is a `message`.
struct EventParser {
    private var event: String?
    private var data: [String] = []

    mutating func feed(_ line: String) -> (String, String)? {
        if line.hasPrefix(":") { return nil }
        let (field, value) = Self.split(line)
        switch field {
        case "event":
            let done = flush()
            event = value
            return done
        case "id":
            return flush()
        case "data":
            data.append(value)
            return flush()
        default:
            return nil
        }
    }

    private mutating func flush() -> (String, String)? {
        guard !data.isEmpty else { return nil }
        defer { event = nil; data = [] }
        return (event ?? "message", data.joined(separator: "\n"))
    }

    private static func split(_ line: String) -> (String, String) {
        guard let colon = line.firstIndex(of: ":") else { return (line, "") }
        var value = line[line.index(after: colon)...]
        if value.first == " " { value = value.dropFirst() }
        return (String(line[..<colon]), String(value))
    }
}
