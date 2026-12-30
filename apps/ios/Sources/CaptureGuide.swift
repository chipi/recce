import simd
import SwiftUI

/// Makes the run at the Studio when the first photograph is taken, once however often it is asked. A failed
/// attempt is forgotten, so the next photograph asks again.
@MainActor
final class RunOpening {
    private var task: Task<StartedRun, Error>?

    func open(_ start: @escaping () async throws -> StartedRun) async throws -> StartedRun {
        if let task { return try await task.value }
        let made = Task { try await start() }
        task = made
        do { return try await made.value } catch {
            task = nil
            throw error
        }
    }
}

extension GapItem {
    /// The line over the camera, the arrow and the pin: the Studio's few words, else its title.
    var short: String { studioShort ?? title }

    var outlineInRoom: [SIMD3<Float>] { outline.compactMap { Self.arkit(fromStudio: [$0.x, $0.y, $0.z]) } }

    /// A region's outline is a loop; an edge's is a line unless it meets itself.
    var outlineCloses: Bool {
        guard outline.count > 2, let first = outline.first, let last = outline.last else { return false }
        if kind != "not_seen" && kind != "no_depth" { return true }
        // The Studio chains an edge's points at most 0.15 m apart, so a closed one ends that near its start.
        return simd_distance(first, last) <= 0.16
    }

    /// The card's tag: the Studio's label, else, from an older Studio, its word for the kind.
    var tag: String { label ?? Self.labels[kind] ?? "Gap" }

    /// `recon.gaps.words.LABELS`.
    private static let labels = [
        "not_seen": "Hidden side", "no_depth": "Shiny spot", "few_photos": "Few photos",
        "grazing": "Slanted view", "far": "Too far", "thin_angle": "One side",
        "photo_not_joined": "Not used", "pose_disagreement": "Misplaced",
    ]

    /// A card's lines: what to do, how many and from where, the measured place and why. No sentence twice.
    var lines: (title: String, instruction: String?, place: String?, why: String?) {
        let instruction = self.instruction.flatMap { $0 == title ? nil : $0 }
        let why = self.why.flatMap { $0 == title || $0 == instruction ? nil : $0 }
        return (title, instruction, where_, why)
    }

    /// `photo 19` for the numbered files of the phone and the Studio, else the file's own name.
    static func photoName(_ id: String) -> String {
        let stem = (id as NSString).deletingPathExtension
        guard !stem.isEmpty, stem.allSatisfy({ $0.isASCII && $0.isNumber }), let n = Int(stem) else { return id }
        return "photo \(n)"
    }

    /// What is written under the picture: which photograph it is, unless the place line has said it.
    func caption(for photoID: String) -> String? {
        let name = Self.photoName(photoID)
        // "photo 1" is not said by "photo 19".
        let said = where_?.range(of: NSRegularExpression.escapedPattern(for: name) + "(?![0-9])",
                                 options: .regularExpression) != nil
        return said ? nil : name
    }
}

/// What everything on the capture screen means, behind its "i".
struct CaptureLegend: View {
    /// Without LiDAR there is no shading and no share of the room, so neither is explained.
    var depth = true
    let debug: () -> Void
    @Environment(\.dismiss) private var dismiss

    struct Entry: Identifiable {
        let id: String
        let symbol: String
        var colour = Color.white
        let meaning: String
    }

    static let safety = "Look where you walk: the markers do not know about steps, edges or obstacles."

    static let sections: [(String, [Entry])] = [
        ("Top bar", [
            Entry(id: "Tracking", symbol: "circle.fill", colour: Ink.truth,
                  meaning: "Green: the phone knows where it is. Yellow: move slowly, or point at more detail."),
            Entry(id: "Distance", symbol: "ruler", meaning: "From the phone to what is in the middle of the view."),
            Entry(id: "ISO", symbol: "camera.aperture", meaning: "The camera's sensitivity: higher is noisier, so add light."),
            Entry(id: "Shutter", symbol: "timer", meaning: "How long each frame is exposed: a long one blurs when you move."),
            Entry(id: "White balance", symbol: "thermometer.medium", meaning: "The colour of the light, in kelvin."),
            Entry(id: "NEXT", symbol: "arrow.forward.circle", colour: Ink.new,
                  meaning: "The Studio's most useful thing to photograph next. Tap it for the whole text."),
        ]),
        ("In the view", [
            Entry(id: "Aim box, green", symbol: "viewfinder", colour: Ink.truth,
                  meaning: "A good distance, 0.5 to 3 m, and tracking. White: still measuring."),
            Entry(id: "Aim box, yellow", symbol: "viewfinder", colour: Ink.warn,
                  meaning: "Too near or too far, or tracking is limited."),
            Entry(id: "Aim box, red", symbol: "viewfinder", colour: Ink.error, meaning: "Tracking is lost."),
            Entry(id: "Distance bar", symbol: "minus",
                  meaning: "Under the box: fills as you move or turn, and Video keeps a frame when it is full."),
            Entry(id: "Dot", symbol: "circle.fill",
                  meaning: "The last photograph: white sent, blue placed, green confirmed, yellow held."),
            Entry(id: "Level lines", symbol: "level", meaning: "Green when the phone is upright within 2 degrees."),
            Entry(id: "Triangle arrow, “not shot”", symbol: "arrowtriangle.right.fill", colour: Ink.new,
                  meaning: "Toward the part of the room nobody has photographed yet: turn that way."),
            Entry(id: "Double chevron", symbol: "chevron.right.2", colour: Ink.warn,
                  meaning: "Toward the gap the NEXT line names, with its words and how far it is."),
            Entry(id: "Gap tags", symbol: "tag", colour: Ink.warn,
                  meaning: "What kind of gap it is, such as Hidden side, Too far, Slanted view or Few photos."),
            Entry(id: "Shading on surfaces", symbol: "square.filled.on.square",
                  meaning: "Dark: not seen. Half: seen once. Clear: seen twice or more."),
            Entry(id: "Yellow frame in the room", symbol: "viewfinder.rectangular", colour: Ink.warn,
                  meaning: "The missing part itself. Faint: something is in front of it. A tick: closed."),
            Entry(id: "Ring on the floor", symbol: "figure.stand", colour: Ink.warn,
                  meaning: "Shown where the floor is known: stand in it and face the arrowhead. It fills as you get there; green: shoot."),
            Entry(id: "Floor map", symbol: "map", meaning: "You, your path and the gaps from above. Tap to enlarge."),
        ]),
        ("Bottom", [
            Entry(id: "Ring and %", symbol: "circle.dotted", colour: Ink.truth,
                  meaning: "How much of the room found so far two or more photographs have seen."),
            Entry(id: "Photos", symbol: "photo", meaning: "Taken in this run. Waiting or stored: not yet at the Studio."),
            Entry(id: "Green count", symbol: "circle.fill", colour: Ink.truth,
                  meaning: "Confirmed: the Studio's own solve agrees where they were taken."),
            Entry(id: "Yellow count", symbol: "circle.fill", colour: Ink.warn,
                  meaning: "Held: the Studio could not place them."),
            Entry(id: "Rate", symbol: "speedometer", meaning: "The most frames Video keeps each second."),
            Entry(id: "Photo, Video, End", symbol: "record.circle",
                  meaning: "One photograph a tap, or frames as you move. End finishes the run."),
        ]),
    ]

    static func shown(_ entries: [Entry], depth: Bool) -> [Entry] {
        depth ? entries : entries.filter { !["Ring and %", "Shading on surfaces"].contains($0.id) }
    }

    var body: some View {
        NavigationStack {
            List {
                Label(Self.safety, systemImage: "figure.walk").font(.subheadline.weight(.semibold))
                ForEach(Self.sections, id: \.0) { title, entries in
                    Section(title) {
                        ForEach(Self.shown(entries, depth: depth)) { entry in
                            HStack(alignment: .firstTextBaseline, spacing: 12) {
                                Image(systemName: entry.symbol).foregroundStyle(entry.colour).frame(width: 24)
                                    .accessibilityHidden(true)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(entry.id).font(.subheadline.weight(.semibold))
                                    Text(entry.meaning).font(.footnote).foregroundStyle(.secondary)
                                }
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
                Section {
                    Button { dismiss(); debug() } label: { Label("Debug values", systemImage: "ladybug") }
                }
            }
            .navigationTitle("On this screen")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() } }
        }
    }
}
