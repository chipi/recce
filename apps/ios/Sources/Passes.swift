import SwiftUI

/// What the Studio offers to start, add and stop (ADR-0036), in its order and its words; the app
/// draws it and names an offer back. Absent from an older Studio, and while its switch is off.
struct PhoneOffers: Decodable, Equatable {
    struct Offer: Decodable, Equatable, Identifiable {
        let id: String
        let label: String
        let confirm: String
        var reason: String? = nil
        /// What went wrong when the last pass tried to make it.
        var failed: String? = nil
    }

    /// The newest pass the Studio knows of, sent back with a request: a request made from an
    /// older reading starts nothing.
    var seen: String? = nil
    var stop: String? = nil
    var starts: [Offer] = []
    var additions: [Offer] = []
}

/// One thing a person asks for, with what the Studio had said when they were asked to confirm it.
struct PassAsk: Equatable, Identifiable {
    enum What: Equatable {
        case start(String), add(String), stop(String)

        var path: String {
            switch self {
            case .start(let id): return "start/\(id)"
            case .add(let id): return "add/\(id)"
            case .stop(let job): return "stop/\(job)"
            }
        }
    }

    let what: What
    let seen: String?
    let title: String
    let message: String

    var id: String { what.path }

    var yes: String {
        if case .stop = what { return "Stop" }
        return "Start"
    }

    static func start(_ offer: PhoneOffers.Offer, seen: String?) -> PassAsk {
        PassAsk(what: .start(offer.id), seen: seen, title: offer.label, message: offer.confirm)
    }

    static func add(_ offer: PhoneOffers.Offer, seen: String?) -> PassAsk {
        PassAsk(what: .add(offer.id), seen: seen, title: "+ \(offer.label)", message: offer.confirm)
    }

    static func stop(_ job: String) -> PassAsk {
        PassAsk(what: .stop(job), seen: nil, title: "Stop the pass?",
                message: "Finished stages are reused by the next full pass.")
    }

    /// Whether a reading taken afterwards shows that it was done.
    func done(_ read: PhoneSummary) -> Bool {
        if case .stop(let job) = what {
            return read.offers.map { $0.stop != job } ?? (read.running != true)
        }
        return read.offers.map { $0.seen != seen } ?? (read.running == true)
    }

    var notDone: String {
        if case .stop = what { return "The pass was not stopped: the Studio did not get the request." }
        return "Nothing was started: the Studio did not get the request."
    }

    var unknown: String {
        if case .stop = what { return "Could not tell whether the pass stopped. Look again when the Studio is back." }
        return "Could not tell whether it started. Look again when the Studio is back."
    }

    var askingWords: String {
        if case .stop = what { return "The connection was lost. Asking the Studio whether the pass stopped…" }
        return "The connection was lost. Asking the Studio whether it started…"
    }
}

protocol PassCalls: Sendable {
    func askPass(projectID: String, _ ask: PassAsk) async throws
    func phoneSummary(projectID: String) async throws -> PhoneSummary
}

extension StudioClient: PassCalls {}

/// Sends one request at a time, and after a lost connection goes on until it is known whether it
/// was done, the screen goes, or the Studio has stayed away too long. Sending it again is safe: the Studio starts nothing from a reading that is out of date.
@MainActor
final class PassSender: ObservableObject {
    /// How long after the tap the request is still sent again; after that the Studio is only read.
    nonisolated static let resendFor: TimeInterval = 30
    /// How long after the tap a Studio that stays away is still asked.
    nonisolated static let giveUpAfter: TimeInterval = 300

    @Published private(set) var sending = false
    @Published private(set) var message: String?
    /// The request on its way, kept so that it can end with the screen.
    private(set) var task: Task<Void, Never>?
    private let now: () -> Date
    private let pause: () async -> Void

    init(now: @escaping () -> Date = Date.init,
         pause: @escaping () async -> Void = { try? await Task.sleep(for: .seconds(2)) }) {
        self.now = now
        self.pause = pause
    }

    /// `send` for a screen: `then` gets the reading, unless the screen has gone.
    func begin(_ ask: PassAsk, projectID: String, to studio: any PassCalls,
               then: @escaping (PhoneSummary?) -> Void) {
        guard task == nil else { return }
        task = Task {
            let read = await send(ask, projectID: projectID, to: studio)
            guard !Task.isCancelled else { return }
            task = nil
            then(read)
        }
    }

    func cancel() {
        task?.cancel()
        task = nil
        message = nil
    }

    /// The newest reading of the project; nil when this request was not sent or nothing was read.
    func send(_ ask: PassAsk, projectID: String, to studio: any PassCalls) async -> PhoneSummary? {
        // Set before the first wait: a second tap finds it set.
        guard !sending else { return nil }
        sending = true
        defer { sending = false }
        message = nil
        let tapped = now()
        var lost = false
        while !Task.isCancelled {
            if !lost || now().timeIntervalSince(tapped) < Self.resendFor {
                do {
                    try await studio.askPass(projectID: projectID, ask)
                    message = nil
                    return try? await studio.phoneSummary(projectID: projectID)
                } catch StudioError.transport(_) {
                    lost = true
                } catch {
                    let read = try? await studio.phoneSummary(projectID: projectID)
                    // The first try may be what the second is refused for.
                    if lost, let read, ask.done(read) {
                        message = nil
                    } else if case StudioError.http(_, let detail) = error {
                        message = detail
                    } else {
                        message = error.localizedDescription
                    }
                    return read
                }
            } else if let read = try? await studio.phoneSummary(projectID: projectID) {
                message = ask.done(read) ? nil : ask.notDone
                return read
            }
            if Task.isCancelled { break }
            if now().timeIntervalSince(tapped) >= Self.giveUpAfter {
                message = ask.unknown
                return nil
            }
            message = ask.askingWords
            await pause()
        }
        message = nil
        return nil
    }
}

/// The Results part of a project's screen: the pass, what can be started or added, and Stop.
struct ResultsBlock: View {
    let blocks: ProjectBlocks
    let sending: Bool
    let said: String?
    let reachable: Bool
    let view: () -> Void
    let ask: (PassAsk) -> Void
    @State private var asking: PassAsk?
    @Environment(\.dynamicTypeSize) private var type

    init(blocks: ProjectBlocks, sending: Bool, said: String?, reachable: Bool,
         asking: PassAsk? = nil, view: @escaping () -> Void, ask: @escaping (PassAsk) -> Void) {
        self.blocks = blocks
        self.sending = sending
        self.said = said
        self.reachable = reachable
        self.view = view
        self.ask = ask
        _asking = State(initialValue: asking)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            content
        }
        .alert(asking?.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }),
               presenting: asking) { wanted in
            Button(wanted.yes) { ask(wanted) }
            Button("Cancel", role: .cancel) {}
        } message: { Text($0.message) }
    }

    @ViewBuilder private var content: some View {
        switch blocks.results {
        case .noFullPass:
            if let job = blocks.job { jobLine(job) }
            if blocks.job == nil {
                Text(blocks.noPass).font(.footnote).foregroundStyle(Ink.dim)
            }
            actions
        case .view(let line, let made, let outOfDate):
            VStack(alignment: .leading, spacing: 8) {
                if let line { Text(line).font(.subheadline) }
                if let mark = blocks.mark {
                    Label(mark.words, systemImage: mark.symbol).font(.footnote.weight(.semibold))
                        .foregroundStyle(mark.colour)
                }
                if let made { Text(made).font(.footnote).foregroundStyle(Ink.dim) }
                if let outOfDate {
                    Label(outOfDate, systemImage: "exclamationmark.triangle").font(.footnote).foregroundStyle(Ink.warn)
                }
                if let job = blocks.job { jobLine(job) }
                Button(action: view) {
                    Label("View results", systemImage: "cube.transparent")
                        .font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 50)
                        .background(Ink.raised, in: Capsule())
                }
                .buttonStyle(.plain)
                .disabled(!reachable)
                .opacity(reachable ? 1 : 0.5)
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Ink.panel, in: RoundedRectangle(cornerRadius: 22))
            .overlay(RoundedRectangle(cornerRadius: 22).stroke(Ink.line))
            actions
        }
    }

    @ViewBuilder private var actions: some View {
        let open = blocks.canStart && !sending
        if let said {
            Label(said, systemImage: "info.circle").font(.footnote).foregroundStyle(Ink.warn)
        }
        if sending { ProgressView().frame(maxWidth: .infinity) }
        if let job = blocks.stop {
            wide("Stop", "stop.fill", colour: Ink.error, open: open) { asking = .stop(job) }
        }
        if !blocks.starts.isEmpty {
            let layout = type.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 10))
                : AnyLayout(HStackLayout(alignment: .top, spacing: 10))
            layout {
                ForEach(blocks.starts) { offer in
                    offered(offer, offer.label, icon: offer.id == "first-look" ? "eye" : "play.fill",
                            primary: offer.id == "first-look", open: open) {
                        asking = .start(offer, seen: blocks.seen)
                    }
                }
            }
        }
        ForEach(blocks.additions) { offer in
            offered(offer, offer.label, icon: "plus", primary: false, open: open) {
                asking = .add(offer, seen: blocks.seen)
            }
        }
    }

    private func offered(_ offer: PhoneOffers.Offer, _ title: String, icon: String, primary: Bool, open: Bool,
                         action: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            wide(title, icon, colour: primary ? Ink.onAccent : .white, fill: primary ? Ink.accent : Ink.raised,
                 open: open && offer.reason == nil, action: action)
            if let failed = offer.failed { Text(failed).font(.caption).foregroundStyle(Ink.error) }
            if let reason = offer.reason { Text(reason).font(.caption).foregroundStyle(Ink.dim) }
        }
    }

    private func wide(_ title: String, _ icon: String, colour: Color, fill: Color = Ink.raised, open: Bool,
                      action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: icon)
                .font(.headline)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 10)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, minHeight: 56)
                .background(fill, in: Capsule())
                .foregroundStyle(colour)
        }
        .buttonStyle(.plain)
        .disabled(!open)
        .opacity(open ? 1 : 0.5)
    }

    private func jobLine(_ job: ProjectBlocks.Job) -> some View {
        Label(job.text, systemImage: job.failed ? "exclamationmark.triangle" : "clock")
            .font(.footnote.monospacedDigit())
            .foregroundStyle(job.failed ? Ink.error : Ink.dim)
    }
}
