import Foundation
import UIKit

/// The run in progress, persisted so a relaunch resumes it with its queue.
struct RunState: Codable, Equatable {
    var projectID: String
    var projectName: String
    /// Nil until the first photograph: only then is the run made at the Studio.
    var runID: String?
    var nextIndex = 1
    var acknowledged: [String] = []  // read only from saves before RunRecord, which now keeps the list
    var firstIntrinsics: IntrinsicsRecord?
    var withDepth: Bool
}

@MainActor
final class AppState: ObservableObject {
    enum Stage { case splash, pair, start, capture, end }

    /// What the end-of-run screen shows; kept after the run itself is closed.
    struct RunSummary {
        let projectID: String
        let projectName: String
        let runID: String
        let taken: Int
        let reached: Int
        let confirmed: Int
        let placed: Int
        let held: [String: Int]
        /// Photographs still on the phone when the run ended; the queue sends them and then ends the run.
        let sending: Int
        let gaps: [GapItem]
        /// Where the phone was at End, for the floor map.
        var you: Standing? = nil
    }

    @Published var stage: Stage = .splash
    @Published var project: ProjectSummary?
    @Published private(set) var summary: RunSummary?
    /// The Studio's advice for the next capture, loaded on the end-of-run screen.
    @Published private(set) var advice: Advice?
    /// Capturing the gaps of the run just ended: the capture screen guides to one gap at a time.
    @Published var guided = false
    /// The gap the guide shows first, when one was asked for.
    private(set) var wantedGap: String?
    /// While the run is being made at the Studio; End waits for the answer, so no empty run is left.
    @Published private(set) var openingRun = false
    private var opening = RunOpening()
    /// The runs begun in this ARKit world. A relaunch starts another, so a resumed run is not one.
    private(set) var runsInThisWorld: Set<String> = []
    let live = LiveRun()
    /// One ARKit session for the app's life: a gap run continues the world of the run that found the gaps,
    /// so the Studio's gap centres land where they are. A relaunch starts a new world.
    let capture = CaptureController()
    private var afterSplash: Stage = .pair
    @Published var address: String
    @Published var studioName: String?
    @Published var projects: [ProjectSummary] = []
    /// The open project over the list of projects; kept across launches.
    @Published var path: [String] = OpenProject.restored() {
        didSet { OpenProject.save(path) }
    }
    /// Why the last read of the Studio's projects failed; nil while it answers.
    @Published private(set) var unreachable: String?
    private let recents = RecentProjects()
    private let listCache = ProjectListCache()
    /// The catalog the Studio has open, as last read; nil from a Studio without catalogs.
    @Published private(set) var catalog: OpenCatalog?
    /// Says that the Studio opened another catalog, until the next action.
    @Published var catalogNotice: String?
    @Published private(set) var run: RunState?
    @Published var message: String?
    @Published var busy = false
    /// After a typed-code pairing: the pin the phone accepted, for the person to compare with the Studio's page.
    @Published var pinToCompare: String?

    let queue = Sends.queue
    private var hold = CatalogHold()
    private var catalogEvents: Task<Void, Never>?
    private var lastSync: Task<Void, Error>?
    private(set) var token: String?
    private(set) var scheme: String
    private let pinning: PinningDelegate
    private let session: URLSession

    init() {
        address = UserDefaults.standard.string(forKey: Prefs.addressKey) ?? ""
        studioName = UserDefaults.standard.string(forKey: Prefs.studioNameKey)
        scheme = UserDefaults.standard.string(forKey: Prefs.schemeKey) ?? "http"
        token = Keychain.load()
        pinning = PinningDelegate(pin: Keychain.load(Keychain.pinAccount))
        session = URLSession(configuration: .default, delegate: pinning, delegateQueue: nil)
        queue.onAck = { [weak self] photo, ack in
            self?.live.acknowledged(index: photo.index, photoID: ack.photoId)
        }
        if let data = UserDefaults.standard.data(forKey: Prefs.projectKey),
           let saved = try? JSONDecoder().decode(ProjectSummary.self, from: data) { project = saved }
        catalog = UserDefaults.standard.data(forKey: Prefs.catalogKey)
            .flatMap { try? JSONDecoder().decode(OpenCatalog.self, from: $0) }
        let saved = UserDefaults.standard.data(forKey: Prefs.runKey).flatMap { try? JSONDecoder().decode(RunState.self, from: $0) }
        Self.migrate(saved)
        queue.openCatalog(catalog?.id)  // the one a later read is compared with
        queue.load(client: token == nil ? nil : client)
        guard token != nil else { return }
        projects = listCache.load(in: scope)
        afterSplash = .start
        if let saved, let runID = saved.runID, let client {
            run = saved
            afterSplash = .capture
            queue.resume(runID: runID)
            live.start(client: client, projectID: saved.projectID, runID: runID)
        }
        followCatalog()
    }

    var scope: ProjectScope { ProjectScope(studio: studioName ?? "", catalog: catalog?.id ?? "") }

    var recentProjects: [ProjectSummary] { RecentProjects.row(projects, opened: recents.ids(in: scope)) }

    /// Opens a project's screen; capture and uploads then go into it.
    func enter(_ project: ProjectSummary) {
        choose(project)
        recents.opened(project.id, in: scope)
        path = [project.id]
    }

    var client: StudioClient? {
        guard let base = StudioClient.apiBase(from: address, scheme: scheme) else { return nil }
        return StudioClient(base: base, token: token, session: session)
    }

    /// Where a project's results page is read from, with what the web view needs to read it.
    var resultsSite: ResultsSite? {
        guard let token, let base = client?.base else { return nil }
        return ResultsSite(apiBase: base, token: token, pin: pinning.pin)
    }

    private func persist() {
        // A capture with nothing taken is not one to come back to.
        if let run, run.runID != nil, let data = try? JSONEncoder().encode(run) {
            UserDefaults.standard.set(data, forKey: Prefs.runKey)
        } else {
            UserDefaults.standard.removeObject(forKey: Prefs.runKey)
        }
    }

    /// Runs a network step with the busy flag and a message on failure.
    private func attempt(_ work: () async throws -> Void) async {
        busy = true
        message = nil
        defer { busy = false }
        do { try await work() } catch { message = error.localizedDescription }
    }

    /// A typed address and code: HTTPS unless the address says `http://`, and the first key seen is kept
    /// only if the pairing answer names the same one.
    func pair(code: String) async {
        await attempt {
            let typed = address.lowercased().hasPrefix("http://") ? "http" : "https"
            guard let base = StudioClient.apiBase(from: address, scheme: typed) else { throw StudioError.badAddress }
            pinning.pin = nil
            pinning.forget()
            var done = false
            defer { if !done { pinning.pin = Keychain.load(Keychain.pinAccount) } }
            let result = try await StudioClient(base: base, session: session)
                .pair(code: code, clientName: UIDevice.current.name)
            var pin: String?
            if typed == "https" {
                guard let seen = pinning.lastSeen, result.fingerprint == seen else { throw StudioError.pinMismatch }
                pin = seen
            }
            paired(result, address: address, scheme: typed, pin: pin)
            done = true
            pinToCompare = pin
        }
    }

    /// A pair URL from the Studio's QR code: the pin is known before the first byte, and each address is
    /// tried in the Studio's order.
    func pair(link: PairLink) async {
        await attempt {
            var lastError: Error = StudioError.badAddress
            var done = false
            defer { if !done { pinning.pin = Keychain.load(Keychain.pinAccount) } }
            for addr in link.addresses {
                guard let base = StudioClient.apiBase(from: addr, scheme: link.scheme) else { continue }
                pinning.pin = link.pin
                pinning.forget()
                do {
                    let result = try await StudioClient(base: base, session: session)
                        .pair(code: link.code, clientName: UIDevice.current.name)
                    guard result.fingerprint == link.pin else { throw StudioError.pinMismatch }
                    address = addr
                    paired(result, address: addr, scheme: link.scheme, pin: link.pin)
                    done = true
                    return
                } catch let error as StudioError {
                    guard case .transport = error else { throw error }
                    // A cancelled handshake is the pin refusing a key, not a lost connection.
                    if let seen = pinning.lastSeen, seen != link.pin { throw StudioError.pinMismatch }
                    lastError = error
                }
            }
            throw lastError
        }
    }

    func open(_ url: URL) {
        do {
            let link = try PairLink(url: url)
            Task { await pair(link: link) }
        } catch {
            message = error.localizedDescription
        }
    }

    private func paired(_ result: PairResult, address: String, scheme: String, pin: String?) {
        Keychain.save(token: result.token)
        if let pin { Keychain.save(pin, as: Keychain.pinAccount) } else { Keychain.delete(Keychain.pinAccount) }
        if result.studioName != studioName || address != self.address { forgetProject(); forgetCatalog() }
        pinning.pin = pin
        token = result.token
        self.scheme = scheme
        studioName = result.studioName
        UserDefaults.standard.set(address, forKey: Prefs.addressKey)
        UserDefaults.standard.set(scheme, forKey: Prefs.schemeKey)
        UserDefaults.standard.set(result.studioName, forKey: Prefs.studioNameKey)
        if let client { queue.updateClient(client) }
        stage = run == nil ? .start : .capture
        // A send opened under the old pairing ends now, with a line that says why.
        Sends.coordinator.resume()
        followCatalog()
    }

    func splashDone() {
        guard stage == .splash else { return }
        stage = afterSplash
    }

    func choose(_ p: ProjectSummary) {
        catalogNotice = nil
        remember(p)
    }

    private func remember(_ p: ProjectSummary) {
        project = p
        if let data = try? JSONEncoder().encode(p) { UserDefaults.standard.set(data, forKey: Prefs.projectKey) }
    }

    /// Opens the capture screen for the chosen project, or for a new one named for today when none is chosen.
    func startCapture(guided: Bool = false, gap: String? = nil) async {
        catalogNotice = nil
        message = nil
        await holdingCatalog {
            guard let project = await projectForPhotographs() else { return }
            self.guided = guided
            wantedGap = gap
            beginCapture(in: project, withDepth: CaptureController.depthSupported)
        }
    }

    /// The chosen project, or a new one named for today when none is chosen; a new one takes `workflow`.
    func projectForPhotographs(workflow: String? = nil) async -> ProjectSummary? {
        if project == nil, let client {
            await attempt {
                let name = ProjectName.forToday()
                let id = try await client.createProject(name: name, workflow: workflow)
                choose(ProjectSummary(id: id, name: name, photoCount: 0))
            }
        }
        return project
    }

    /// Re-reads the chosen project, so its photograph count is current; silent when the Studio is away.
    func refreshProject() async {
        try? await syncCatalog()
    }

    /// Reads which catalog the Studio has open, then its projects; one read at a time, in the order asked.
    private func syncCatalog() async throws {
        let previous = lastSync
        let next = Task {
            _ = await previous?.result
            let asked = token
            do { try await readCatalog() } catch {
                if asked == token { unreachable = error.localizedDescription }
                throw error
            }
        }
        lastSync = next
        try await next.value
    }

    private func readCatalog() async throws {
        guard let client, token != nil else { return }
        let applies = hold.mayApply(capturing: run != nil)
        let open = try await client.catalogs()
        guard client.base == self.client?.base, client.token == token else { return }
        unreachable = nil
        // Told even while the reload waits: a change is when the upload queue tries held runs again.
        queue.openCatalog(open?.id)
        guard applies else { return }
        let list = try await client.projects()
        // Another Studio, or a capture started, while the answer was on its way.
        guard client.base == self.client?.base, client.token == token, hold.mayApply(capturing: run != nil) else { return }
        let was = catalog
        setCatalog(open)
        projects = list
        listCache.save(list, in: scope)
        let kept = OpenProject.kept(path, listed: list.map(\.id))
        if kept != path { path = kept }
        if OpenCatalog.dropsProject(project?.id, was: was?.id, now: open?.id, listed: list.map(\.id)) {
            forgetProject()
        } else if let now = list.first(where: { $0.id == project?.id }) {
            remember(now)
        }
        if let was, let open, was.id != open.id { catalogNotice = "The Studio opened \(open.name)" }
    }

    /// Runs work that sends or takes photographs: a catalog reload waits for it.
    func holdingCatalog(_ work: () async -> Void) async {
        hold.begin()
        await work()
        hold.end()
        applyOwedCatalog()
    }

    private func applyOwedCatalog() {
        if hold.owed { Task { try? await syncCatalog() } }
    }

    /// Follows the Studio's event stream; each (re)connection reads the catalog again.
    private func followCatalog() {
        catalogEvents?.cancel()
        guard let client, token != nil else { return }
        catalogEvents = Task { [weak self] in
            await EventStream.follow(
                open: { try await client.eventLines() },
                endsWhenMissing: true,
                connected: { try? await self?.syncCatalog() },
                event: { name, data in
                    if OpenCatalog.opened(event: name, data: data) != nil { try? await self?.syncCatalog() }
                })
        }
    }

    /// iOS drops the stream while the app is away.
    func cameToForeground() {
        queue.retryHeld()
        followCatalog()
        Task { try? await syncCatalog() }
    }

    private func setCatalog(_ new: OpenCatalog?) {
        catalog = new
        if let new, let data = try? JSONEncoder().encode(new) {
            UserDefaults.standard.set(data, forKey: Prefs.catalogKey)
        } else {
            UserDefaults.standard.removeObject(forKey: Prefs.catalogKey)
        }
    }

    private func forgetCatalog() {
        setCatalog(nil)
        catalogNotice = nil
        projects = []
        unreachable = nil
    }

    private func forgetProject() {
        project = nil
        path = []
        UserDefaults.standard.removeObject(forKey: Prefs.projectKey)
    }

    func unpair() {
        live.stop()
        Sends.coordinator.discard()
        catalogEvents?.cancel()
        forgetCatalog()
        path = []
        Keychain.delete()
        token = nil
        stage = .pair
    }

    func loadProjects() async {
        await attempt { try await syncCatalog() }
    }

    /// The new project's id; nil when the Studio did not make it.
    func createProject(named name: String) async -> String? {
        guard let client else { return nil }
        catalogNotice = nil
        var made: String?
        await attempt {
            made = try await client.createProject(name: name)
            try await syncCatalog()
        }
        return made
    }

    private func beginCapture(in project: ProjectSummary, withDepth: Bool) {
        guard let client else { return }
        opening = RunOpening()
        run = RunState(projectID: project.id, projectName: project.name, withDepth: withDepth)
        persist()
        capture.newRun(keepCoverage: guided)
        live.start(client: client, projectID: project.id, runID: nil)
        stage = .capture
    }

    /// The run the next photograph goes into, made at the Studio if there is none yet.
    func openRun() async throws -> String {
        guard let wanted = run, let client else { throw StudioError.transport("no capture is running") }
        if let id = wanted.runID { return id }
        let lastKnown = catalog
        let opening = self.opening
        openingRun = true
        defer { openingRun = false }
        let made = try await opening.open {
            try await client.startRun(projectID: wanted.projectID, device: UIDevice.current.name,
                                      header: RunHeader(withDepth: wanted.withDepth))
        }
        guard opening === self.opening, var now = run else {
            queue.discardOrphan(RunRecord(projectID: wanted.projectID, projectName: wanted.projectName,
                                          runID: made.runId, startedAt: Date()))
            throw StudioError.transport("no capture is running")
        }
        if let id = now.runID { return id }
        now.runID = made.runId
        runsInThisWorld.insert(made.runId)
        run = now
        persist()
        let into = made.catalog ?? lastKnown
        queue.begin(RunRecord(projectID: now.projectID, projectName: now.projectName, runID: made.runId,
                              startedAt: Date(), catalogID: into?.id, catalogName: into?.name))
        live.began(made.runId)
        return made.runId
    }

    /// Builds before RunRecord kept the run in UserDefaults and left one folder per run: give the active run a
    /// record, and remove every other folder without one. Its photographs cannot be sent (nothing says which
    /// project they belong to), and they would fill the phone unseen.
    private static func migrate(_ saved: RunState?) {
        if let saved, let runID = saved.runID, RunRecord.load(runID: runID) == nil {
            RunRecord(projectID: saved.projectID, projectName: saved.projectName, runID: runID, startedAt: Date(),
                      acknowledged: saved.acknowledged, firstIntrinsics: saved.firstIntrinsics).save()
        }
        let fm = FileManager.default
        for run in (try? fm.contentsOfDirectory(atPath: QueuedPhoto.base.path)) ?? [] where RunRecord.load(runID: run) == nil {
            try? fm.removeItem(at: QueuedPhoto.root(runID: run))
        }
    }

    private func makeSummary(_ r: RunState, runID: String) -> RunSummary {
        var held: [String: Int] = [:]
        var confirmed = 0, placed = 0
        for s in live.status.values {
            switch s {
            case .confirmed: confirmed += 1
            case .placed: placed += 1
            case .held(let why): held[why, default: 0] += 1
            case .sent: break
            }
        }
        return RunSummary(projectID: r.projectID, projectName: r.projectName, runID: runID,
                          taken: r.nextIndex - 1, reached: queue.record(runID)?.acknowledged.count ?? queue.sent,
                          confirmed: confirmed, placed: placed, held: held, sending: queue.waiting, gaps: live.gaps)
    }

    /// Asks the Studio what to change next time; matching goes on after a run ends, so it can change.
    func loadAdvice() async {
        guard let s = summary, let client else { return }
        if let got = try? await client.advice(projectID: s.projectID) { advice = got }
    }

    func doneWithSummary() {
        summary = nil
        advice = nil
        stage = .start
    }

    /// Reserves the index of the next photograph.
    func takeIndex() -> Int? {
        guard var current = run else { return nil }
        let index = current.nextIndex
        current.nextIndex += 1
        run = current
        persist()
        return index
    }

    func noteIntrinsics(_ k: IntrinsicsRecord) {
        guard let runID = run?.runID else { return }
        queue.noteIntrinsics(k, runID: runID)
    }

    /// Ends the run on the phone at once: the queue sends what is left and then ends it at the Studio, with
    /// the sha256 list of what the Studio acknowledged. Unsent photographs are dropped only when the person
    /// says so.
    func endRun(dropUnsent: Bool) async {
        guard let current = run else { return }
        guard let runID = current.runID else { return leaveEmptyCapture() }
        // A run was made and nothing came of it, as when the first photograph could not be stored.
        if !capture.capturing, queue.isUntouched(runID: runID) {
            queue.discard(runID: runID)
            runsInThisWorld.remove(runID)
            return leaveEmptyCapture()
        }
        if dropUnsent { queue.dropWaiting(runID: runID) }
        summary = makeSummary(current, runID: runID)
        summary?.you = capture.standing
        queue.end(runID: runID)
        run = nil
        persist()
        guided = false
        stage = .end
        applyOwedCatalog()
    }

    /// Nothing was taken, so the Studio has no run and there is no report: back to where the capture was
    /// opened from, which is the last run's report or the project.
    private func leaveEmptyCapture() {
        live.stop()
        run = nil
        persist()
        guided = false
        stage = Self.stageAfterEmptyCapture(hasReport: summary != nil)
        applyOwedCatalog()
    }

    func isInRoom(_ gap: GapItem) -> Bool { GapGeometry.isInRoom(gap, runsOfThisWorld: runsInThisWorld) }

    nonisolated static func stageAfterEmptyCapture(hasReport: Bool) -> Stage { hasReport ? .end : .start }
}
