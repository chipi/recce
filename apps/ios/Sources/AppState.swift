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
    /// End waits for the last photograph to be written.
    @Published private(set) var saving = false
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
        didSet { if demo == nil { OpenProject.save(path) } }
    }
    /// Why the last read of the Studio's projects failed; nil while it answers.
    @Published private(set) var unreachable: String?
    /// The Studio did not answer because it presents another key than the pinned one.
    @Published private(set) var keyChanged = false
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
    /// A pairing that waits for the person's yes.
    @Published private(set) var pairQuestion: PairQuestion?
    private var agreed: (() async -> Void)?

    private(set) var queue: UploadQueue = Sends.queue
    /// The demo ("Try without a Studio"): set, it answers instead of a Studio and nothing is sent. It is not
    /// kept across launches, and nothing done in it is written to the preferences.
    @Published private(set) var demo: DemoStudio?
    private var hold = CatalogHold()
    private var catalogEvents: Task<Void, Never>?
    private var lastSync: Task<Void, Error>?
    private(set) var token: String?
    private let pinning: PinningDelegate
    private let session: URLSession

    init() {
        PlainPairing.dropStored()
        address = UserDefaults.standard.string(forKey: Prefs.addressKey) ?? ""
        studioName = UserDefaults.standard.string(forKey: Prefs.studioNameKey)
        let stored = Keychain.load()
        token = PairQuestion.paired(token: stored, address: UserDefaults.standard.string(forKey: Prefs.addressKey) ?? "")
            ? stored : nil
        DemoPrefs.restore()
        pinning = PinningDelegate(pin: Keychain.load(Keychain.pinAccount))
        session = URLSession(configuration: .default, delegate: pinning, delegateQueue: nil)
        queue.onAck = { [weak self] photo, ack in
            self?.live.acknowledged(index: photo.index, photoID: ack.photoId)
        }
        project = Self.savedProject()
        catalog = Self.savedCatalog()
        let saved = UserDefaults.standard.data(forKey: Prefs.runKey).flatMap { try? JSONDecoder().decode(RunState.self, from: $0) }
        Self.migrate(saved)
        queue.openCatalog(catalog?.id)  // the one a later read is compared with
        let unconfirmed = UserDefaults.standard.bool(forKey: Prefs.pinUnconfirmedKey)
        queue.load(client: token == nil || unconfirmed ? nil : client,
                   studio: token == nil || unconfirmed ? nil : identity, studioName: studioName)
        if unconfirmed { pinToCompare = pinning.pin }
        if token == nil { message = PlainPairing.words(held: heldPhotographs) }
        guard token != nil else { return }
        projects = listCache.load(in: scope)
        afterSplash = .start
        if let saved, let runID = saved.runID, let client {
            // A relaunch starts another ARKit world, and one run holds one world's poses: the run before is
            // ended with what it has, and the capture goes on in a new one.
            queue.end(runID: runID)
            run = RunState(projectID: saved.projectID, projectName: saved.projectName, withDepth: saved.withDepth)
            persist()
            afterSplash = .capture
            live.start(client: client, projectID: saved.projectID, runID: nil)
            message = "The app was closed: a new run starts here, because the room has to be found again."
        }
        followCatalog()
    }

    private static func savedProject() -> ProjectSummary? {
        UserDefaults.standard.data(forKey: Prefs.projectKey)
            .flatMap { try? JSONDecoder().decode(ProjectSummary.self, from: $0) }
    }

    private static func savedCatalog() -> OpenCatalog? {
        UserDefaults.standard.data(forKey: Prefs.catalogKey)
            .flatMap { try? JSONDecoder().decode(OpenCatalog.self, from: $0) }
    }

    /// The Studio the screens read from: the demo's, else the paired one.
    var studio: (any StudioBrowsing)? {
        if let demo { return demo }
        return client
    }

    var isDemo: Bool { demo != nil }

    /// Photographs of runs still on the phone, those set aside included.
    var heldPhotographs: Int {
        queue.stored().reduce(0) { $0 + $1.waiting + $1.rejected + $1.damaged }
            + SetAside.all().reduce(0) { $0 + $1.files.count }
    }

    /// Offered only to a phone that is not paired, so the demo never stands beside a real Studio's work.
    func enterDemo() {
        guard token == nil, demo == nil else { return }
        let sample: DemoStudio
        do { sample = try DemoStudio() } catch {
            message = error.localizedDescription
            return
        }
        DemoPrefs.keep()
        demo = sample
        queue = DemoQueue()
        clearScreens()
        projects = [sample.sample.project]
        project = nil
        catalog = nil
        stage = .start
    }

    /// Back to pairing, with what the phone had before the demo.
    func leaveDemo() {
        guard demo != nil else { return }
        DemoPrefs.restore()
        demo = nil
        queue = Sends.queue
        clearScreens()
        projects = []
        project = Self.savedProject()
        catalog = Self.savedCatalog()
        stage = .pair
    }

    private func clearScreens() {
        live.clear()
        run = nil
        summary = nil
        advice = nil
        guided = false
        message = nil
        unreachable = nil
        keyChanged = false
        catalogNotice = nil
        path = []
    }

    var scope: ProjectScope { ProjectScope(studio: studioName ?? "", catalog: catalog?.id ?? "") }

    var recentProjects: [ProjectSummary] { RecentProjects.row(projects, opened: recents.ids(in: scope)) }

    /// Opens a project's screen; capture and uploads then go into it.
    func enter(_ project: ProjectSummary) {
        choose(project)
        if demo == nil { recents.opened(project.id, in: scope) }
        path = [project.id]
    }

    var client: StudioClient? {
        guard demo == nil, let base = StudioClient.apiBase(from: address) else { return nil }
        return StudioClient(base: base, token: token, session: session)
    }

    var identity: String { StudioIdentity.of(pin: pinning.pin, address: address) }

    /// Where a project's results page is read from, with what the web view needs to read it.
    var resultsSite: ResultsSite? {
        guard let token, let base = client?.base else { return nil }
        return ResultsSite(apiBase: base, token: token, pin: pinning.pin)
    }

    private func persist() {
        guard demo == nil else { return }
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

    private func question(name: String, address newAddress: String) -> PairQuestion {
        let now = token == nil ? nil : PairQuestion.Current(
            name: studioName ?? "a Studio", address: address,
            sending: Sends.coordinator.record.map { $0.isDone ? 0 : $0.total - $0.sent } ?? 0,
            waiting: queue.waiting + queue.waitingElsewhere)
        return PairQuestion(newName: name, newAddress: newAddress, replaces: now)
    }

    private func ask(_ question: PairQuestion, then: @escaping () async -> Void) async {
        guard question.needsAsking else { return await then() }
        agreed = then
        pairQuestion = question
    }

    func answerPairing(_ yes: Bool) {
        let then = agreed
        agreed = nil
        pairQuestion = nil
        if yes, let then { Task { await then() } }
    }

    /// Pairing has a session of its own: the one the queue and the screens use keeps its pin and token until
    /// the new pairing has succeeded.
    private func pairingSession(pin: String?) -> (StudioClient.Session, PinningDelegate) {
        let delegate = PinningDelegate(pin: pin)
        return (URLSession(configuration: .ephemeral, delegate: delegate, delegateQueue: nil), delegate)
    }

    /// A typed address and code: HTTPS only, and the first key seen is kept only if the pairing answer
    /// names the same one.
    func pair(code: String, address typedAddress: String) async {
        if typedAddress.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().hasPrefix("http://") {
            message = StudioError.plainHTTPWords
            return
        }
        await ask(question(name: "the Studio", address: typedAddress)) { [weak self] in
            await self?.attempt {
                guard let base = StudioClient.apiBase(from: typedAddress) else { throw StudioError.badAddress }
                guard let self else { return }
                let (session, delegate) = self.pairingSession(pin: nil)
                let result = try await StudioClient(base: base, session: session)
                    .pair(code: code, clientName: UIDevice.current.name)
                guard let seen = delegate.lastSeen, result.fingerprint == seen else { throw StudioError.pinMismatch }
                self.paired(result, address: typedAddress, pin: seen, compare: true)
            }
        }
    }

    /// A pair URL from the Studio's QR code: the pin is known before the first byte, and each address is
    /// tried in the Studio's order.
    func pair(link: PairLink) async {
        await ask(question(name: link.name ?? "a Studio", address: link.addresses.first ?? "")) { [weak self] in
            await self?.attempt {
                guard let self else { return }
                var lastError: Error = StudioError.badAddress
                for addr in link.addresses {
                    guard let base = StudioClient.apiBase(from: addr) else { continue }
                    let (session, delegate) = self.pairingSession(pin: link.pin)
                    do {
                        let result = try await StudioClient(base: base, session: session)
                            .pair(code: link.code, clientName: UIDevice.current.name)
                        guard result.fingerprint == link.pin else { throw StudioError.pinMismatch }
                        self.paired(result, address: addr, pin: link.pin, compare: false)
                        return
                    } catch let error as StudioError {
                        guard case .transport = error else { throw error }
                        // A cancelled handshake is the pin refusing a key, not a lost connection.
                        if let seen = delegate.lastSeen, seen != link.pin { throw StudioError.pinMismatch }
                        lastError = error
                    }
                }
                throw lastError
            }
        }
    }

    func open(_ url: URL) {
        do {
            let link = try PairLink(url: url)
            leaveDemo()
            Task { await pair(link: link) }
        } catch {
            message = error.localizedDescription
        }
    }

    private func paired(_ result: PairResult, address: String, pin: String, compare: Bool) {
        // A capture begun for another Studio ends here: its project is not at this one.
        if let current = run, StudioIdentity.of(pin: pin, address: address) != identity {
            if let runID = current.runID { queue.end(runID: runID) }
            run = nil
            live.stop()
        }
        if run == nil { UserDefaults.standard.removeObject(forKey: Prefs.runKey) }
        UserDefaults.standard.removeObject(forKey: PlainPairing.droppedKey)
        keyChanged = false
        Keychain.save(token: result.token)
        Keychain.save(pin, as: Keychain.pinAccount)
        if result.studioName != studioName || address != self.address { forgetProject(); forgetCatalog() }
        catalogEvents?.cancel()
        queue.suspend()
        StudioStanding.shared.heard(api: result.api, minAppApi: result.minAppApi)
        pinning.pin = pin
        token = result.token
        self.address = address
        studioName = result.studioName
        UserDefaults.standard.set(address, forKey: Prefs.addressKey)
        UserDefaults.standard.set("https", forKey: Prefs.schemeKey)
        UserDefaults.standard.set(result.studioName, forKey: Prefs.studioNameKey)
        UserDefaults.standard.set(compare, forKey: Prefs.pinUnconfirmedKey)
        stage = run == nil ? .start : .capture
        if compare {
            pinToCompare = pin
        } else {
            activate()
        }
    }

    /// The pairing is the person's: the queue and the sends may use it.
    private func activate() {
        UserDefaults.standard.set(false, forKey: Prefs.pinUnconfirmedKey)
        if let client { queue.updateClient(client, studio: identity, studioName: studioName) }
        // A send opened under the old pairing ends now, with a line that says why.
        Sends.coordinator.resume()
        followCatalog()
    }

    func confirmPin() {
        pinToCompare = nil
        activate()
    }

    /// Back to the pairing screen, keeping this pairing and what it is sending until another succeeds.
    func pairAnother() {
        message = nil
        stage = .pair
    }

    var isPaired: Bool { token != nil }

    func cancelPairing() {
        guard token != nil else { return }
        stage = run == nil ? .start : .capture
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
        if demo == nil, let data = try? JSONEncoder().encode(p) { UserDefaults.standard.set(data, forKey: Prefs.projectKey) }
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
                if asked == token {
                    unreachable = error.localizedDescription
                    if case StudioError.pinMismatch = error { keyChanged = true } else { keyChanged = false }
                }
                throw error
            }
        }
        lastSync = next
        try await next.value
    }

    /// The Studio's two numbers, read at every connect; a Studio that answers none blocks nothing.
    private func hearStudio(_ client: StudioClient) async {
        guard let health = try? await client.health(), client.base == self.client?.base else { return }
        let standing = StudioStanding.shared
        let was = standing.blocks
        standing.heard(api: health.api, minAppApi: health.minAppApi)
        if was, !standing.blocks {
            queue.retryHeld()
            Sends.coordinator.resume()
        }
    }

    private func readCatalog() async throws {
        guard let client, token != nil else { return }
        let applies = hold.mayApply(capturing: run != nil)
        await hearStudio(client)
        let open = try await client.catalogs()
        guard client.base == self.client?.base, client.token == token else { return }
        unreachable = nil
        keyChanged = false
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
        StudioStanding.shared.reset()
        live.stop()
        Sends.coordinator.discard()
        queue.suspend()
        UserDefaults.standard.set(false, forKey: Prefs.pinUnconfirmedKey)
        pinToCompare = nil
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
        guard studio != nil else { return }
        opening = RunOpening()
        run = RunState(projectID: project.id, projectName: project.name, withDepth: withDepth)
        persist()
        capture.newRun(keepCoverage: guided)
        follow(projectID: project.id)
        stage = .capture
    }

    /// The Studio's side of a run; the demo has none.
    private func follow(projectID: String) {
        if let client { live.start(client: client, projectID: projectID, runID: nil) } else { live.clear() }
    }

    /// The run the next photograph goes into, made at the Studio if there is none yet.
    func openRun() async throws -> String {
        guard let wanted = run, let studio else { throw StudioError.transport("no capture is running") }
        if let id = wanted.runID { return id }
        let lastKnown = catalog
        let opening = self.opening
        openingRun = true
        defer { openingRun = false }
        let made = try await opening.open {
            try await studio.startRun(projectID: wanted.projectID, device: UIDevice.current.name,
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
    /// record. A folder without a readable one goes only when it holds no photograph; else it is set aside.
    private static func migrate(_ saved: RunState?) {
        if let saved, let runID = saved.runID, RunRecord.load(runID: runID) == nil {
            RunRecord(projectID: saved.projectID, projectName: saved.projectName, runID: runID, startedAt: Date(),
                      acknowledged: saved.acknowledged, firstIntrinsics: saved.firstIntrinsics).save()
        }
        SetAside.sweep()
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
        guard let started = run, !saving else { return }
        if let runID = started.runID, queue.capturing(runID: runID) > 0 {
            // The photograph the shutter just took is still being written.
            saving = true
            await queue.whenCaptured(runID: runID)
            saving = false
        }
        guard let current = run else { return }
        guard let runID = current.runID else { return leaveEmptyCapture() }
        // A run was made and nothing came of it, as when the first photograph could not be stored.
        if queue.isUntouched(runID: runID) {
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

    /// ARKit did not find the room again: the run in the old world ends and the capture goes on in a new one.
    func newWorld() {
        guard let current = run, studio != nil else { return }
        if let runID = current.runID { queue.end(runID: runID) }
        runsInThisWorld = []
        capture.resetWorld()
        opening = RunOpening()
        run = RunState(projectID: current.projectID, projectName: current.projectName, withDepth: current.withDepth)
        persist()
        capture.newRun(keepCoverage: false)
        follow(projectID: current.projectID)
        message = "The room was not found again: a new run starts here."
    }

    func isInRoom(_ gap: GapItem) -> Bool { GapGeometry.isInRoom(gap, runsOfThisWorld: runsInThisWorld) }

    nonisolated static func stageAfterEmptyCapture(hasReport: Bool) -> Stage { hasReport ? .end : .start }
}

extension RunState {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        projectID = try c.decode(String.self, forKey: .projectID)
        projectName = try c.decodeIfPresent(String.self, forKey: .projectName) ?? ""
        runID = try c.decodeIfPresent(String.self, forKey: .runID)
        nextIndex = try c.decodeIfPresent(Int.self, forKey: .nextIndex) ?? 1
        acknowledged = try c.decodeIfPresent([String].self, forKey: .acknowledged) ?? []
        firstIntrinsics = try? c.decodeIfPresent(IntrinsicsRecord.self, forKey: .firstIntrinsics)
        withDepth = try c.decodeIfPresent(Bool.self, forKey: .withDepth) ?? false
    }
}
