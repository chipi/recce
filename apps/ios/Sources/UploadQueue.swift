import Foundation

/// One photograph waiting to be sent: a folder of files on disk, so a lost connection or a
/// relaunch loses nothing and the queue holds no image in memory.
struct QueuedPhoto: Equatable {
    let dir: URL
    let index: Int
    let format: ImageFormat

    var imageURL: URL { dir.appendingPathComponent("image.\(format.fileExtension)") }
    /// The run this photograph belongs to: its folder's parent.
    var runID: String { dir.deletingLastPathComponent().lastPathComponent }
    var metaURL: URL { dir.appendingPathComponent("meta.json") }
    /// The name the Studio gives the photograph in its run, and the ledger's id for its files.
    var photoID: String { String(format: "%06d.%@", index, format.rawValue) }

    var depthURL: URL? { existing("depth.png") }
    var confidenceURL: URL? { existing("confidence.png") }

    private func existing(_ name: String) -> URL? {
        let url = dir.appendingPathComponent(name)
        return FileManager.default.fileExists(atPath: url.path) ? url : nil
    }

    static var base: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Recce/queue", isDirectory: true)
    }

    static func root(runID: String) -> URL {
        base.appendingPathComponent(runID, isDirectory: true)
    }

    static func dir(runID: String, index: Int) -> URL {
        root(runID: runID).appendingPathComponent(String(format: "%06d", index), isDirectory: true)
    }

    /// Photographs a previous launch left in the run's folder; rejected ones are not retried.
    static func pending(runID: String) -> [QueuedPhoto] {
        let fm = FileManager.default
        let names = (try? fm.contentsOfDirectory(atPath: root(runID: runID).path)) ?? []
        return names.sorted().compactMap { name in
            guard let index = Int(name) else { return nil }
            let dir = root(runID: runID).appendingPathComponent(name, isDirectory: true)
            for format in ImageFormat.allCases {
                let photo = QueuedPhoto(dir: dir, index: index, format: format)
                if fm.fileExists(atPath: photo.imageURL.path) { return photo }
            }
            return nil
        }
    }
}

/// What the phone keeps about a run until the Studio has all of it: `run.json` in the run's folder.
struct RunRecord: Codable, Equatable {
    var projectID: String
    var projectName: String
    var runID: String
    var startedAt: Date
    var ended = false
    var acknowledged: [String] = []   // sha256 of each photograph the Studio confirmed, in order
    var firstIntrinsics: IntrinsicsRecord?
    /// The catalog the run's project is in, and its name; nil from older builds and older Studios.
    var catalogID: String?
    var catalogName: String?
    /// The run is closed (ended, or its end refused) while photographs were still here: it is not asked again.
    var endRefused: Bool?
    /// Photographs the background uploader is not handed again until the app leaves the front anew.
    var givenUp: [Int]?
    /// Every file the app made for the run; nil from older builds.
    var ledger: [LedgerItem]?
    /// What the Studio said it holds when the run ended; nil from an older Studio.
    var inventory: RunInventory?
    /// Nothing was taken: the run is removed at the Studio instead of ended.
    var empty: Bool?
    /// The person's own word for this run over mobile data: yes or no; nil while not asked.
    var mobile: Bool?
    /// The Studio the run was made on (its pin, else its address) and its name; nil from older builds.
    var studio: String?
    var studioName: String?

    static func url(runID: String) -> URL { QueuedPhoto.root(runID: runID).appendingPathComponent("run.json") }

    static func load(runID: String) -> RunRecord? {
        guard let data = try? Data(contentsOf: url(runID: runID)) else { return nil }
        return try? JSONDecoder().decode(RunRecord.self, from: data)
    }

    func save() {
        try? FileManager.default.createDirectory(at: QueuedPhoto.root(runID: runID), withIntermediateDirectories: true)
        if let data = try? JSONEncoder().encode(self) { try? data.write(to: Self.url(runID: runID), options: .atomic) }
    }
}

extension RunRecord {
    /// A record of an earlier build lacks what was added since: only what names the run is required.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        projectID = try c.decode(String.self, forKey: .projectID)
        projectName = try c.decodeIfPresent(String.self, forKey: .projectName) ?? ""
        runID = try c.decode(String.self, forKey: .runID)
        startedAt = try c.decodeIfPresent(Date.self, forKey: .startedAt) ?? .distantPast
        ended = try c.decodeIfPresent(Bool.self, forKey: .ended) ?? false
        acknowledged = try c.decodeIfPresent([String].self, forKey: .acknowledged) ?? []
        firstIntrinsics = try? c.decodeIfPresent(IntrinsicsRecord.self, forKey: .firstIntrinsics)
        catalogID = try c.decodeIfPresent(String.self, forKey: .catalogID)
        catalogName = try c.decodeIfPresent(String.self, forKey: .catalogName)
        endRefused = try c.decodeIfPresent(Bool.self, forKey: .endRefused)
        givenUp = try c.decodeIfPresent([Int].self, forKey: .givenUp)
        // A ledger this build cannot read is dropped, not the run with it.
        ledger = try? c.decodeIfPresent([LedgerItem].self, forKey: .ledger)
        inventory = try? c.decodeIfPresent(RunInventory.self, forKey: .inventory)
        empty = try c.decodeIfPresent(Bool.self, forKey: .empty)
        studio = try c.decodeIfPresent(String.self, forKey: .studio)
        studioName = try c.decodeIfPresent(String.self, forKey: .studioName)
        mobile = try c.decodeIfPresent(Bool.self, forKey: .mobile)
    }
}

/// Folders whose record cannot be read and that still hold photographs: kept, and listed for the person.
struct SetAside: Identifiable, Equatable {
    let id: String
    let files: [URL]
    let bytes: Int64

    static let pictures: Set<String> = ["heic", "jpg", "jpeg"]

    static func photographs(in folder: URL) -> [URL] {
        let all = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: nil)?.allObjects as? [URL]
        return (all ?? []).filter { pictures.contains($0.pathExtension.lowercased()) && $0.lastPathComponent.hasPrefix("image") }
            .sorted { $0.path < $1.path }
    }

    static func all(base: URL = QueuedPhoto.base) -> [SetAside] {
        let fm = FileManager.default
        return ((try? fm.contentsOfDirectory(atPath: base.path)) ?? []).sorted().compactMap { name in
            let folder = base.appendingPathComponent(name, isDirectory: true)
            guard (try? Data(contentsOf: folder.appendingPathComponent("run.json")))
                .flatMap({ try? JSONDecoder().decode(RunRecord.self, from: $0) }) == nil else { return nil }
            let files = photographs(in: folder)
            guard !files.isEmpty else { return nil }
            let bytes = files.reduce(Int64(0)) { $0 + Int64((try? $1.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0) }
            return SetAside(id: name, files: files, bytes: bytes)
        }
    }

    /// Folders with no record and nothing of the person's in them go; one with a photograph is never removed.
    static func sweep(base: URL = QueuedPhoto.base) {
        let fm = FileManager.default
        for name in (try? fm.contentsOfDirectory(atPath: base.path)) ?? [] {
            let folder = base.appendingPathComponent(name, isDirectory: true)
            let record = (try? Data(contentsOf: folder.appendingPathComponent("run.json")))
                .flatMap { try? JSONDecoder().decode(RunRecord.self, from: $0) }
            if record == nil && photographs(in: folder).isEmpty { try? fm.removeItem(at: folder) }
        }
    }
}

/// What a run holds on the phone, for "On this phone" in Settings.
struct StoredRun: Identifiable, Equatable {
    let id: String
    let projectName: String
    let ended: Bool
    let waiting: Int
    let rejected: Int
    /// Kept after arriving damaged every time.
    let damaged: Int
    let bytes: Int64
    /// Why nothing of the run is being sent or ended for now; nil when nothing holds it.
    let held: String?
    var startedAt = Date.distantPast
    /// Made for another Studio than the paired one, named here.
    var madeFor: String?
}

/// Sends queued photographs one at a time, oldest run first, retrying with a growing delay while the
/// Studio is unreachable. Every run's photographs stay on the phone until the Studio acknowledges them;
/// then their folder is deleted. A run ended on the phone is ended at the Studio once its last photograph
/// is there, and its folder goes. A photograph the Studio rejects is parked (`.rejected`) until the person
/// deletes it in Settings.
///
/// A photograph is deleted only once the Studio vouches for each of its files. One that arrives damaged is
/// sent again, three times, and then parked (`.damaged`); nothing deletes it. The run's record keeps a
/// ledger of every file, which the end of the run declares.
///
/// A run is held when the Studio answers 404 to one of its photographs or its end: the Studio answers for the
/// catalog it has open, and for the runs that were open when it left one. Nothing of a held run is parked or
/// deleted, and it is tried again when the open catalog changes, on re-pairing, at launch and in the foreground.
///
/// In front, the queue sends over its own session. When the app enters the background, what is unsent goes to the
/// system's background uploader, one body file per photograph; its answers are held to the same rules. When the
/// app is active again those tasks are called off and the queue sends what is left. What was handed over is not
/// written down: the run's folder says what is unsent, and each task's name says whose it is.
@MainActor
class UploadQueue: ObservableObject {
    @Published private(set) var waiting = 0
    @Published private(set) var sent = 0
    @Published private(set) var rejected = 0
    @Published private(set) var lastError: String?
    @Published private(set) var pairingLost = false
    /// The pairing was lost because the Studio presents another key than the pinned one.
    @Published private(set) var keyChanged = false
    /// Waiting photographs of runs other than the current one.
    @Published private(set) var waitingElsewhere = 0
    /// Why none of those is being sent, when all of them are held.
    @Published private(set) var heldElsewhere: String?
    /// What the capture screen says while the current run is held.
    @Published private(set) var heldCurrent: String?
    /// The photographs that wait for another network.
    @Published private(set) var mobileWait: MobileWait?
    /// The current run waits for another network: frames are kept without holding the capture back.
    @Published private(set) var currentWaits = false
    /// A capture began with only mobile data there: the person is asked once how its photographs go.
    @Published var asksMobile: String?
    /// What became of each run's photographs, once there is something to say.
    @Published private(set) var tallies: [String: RunTally] = [:]

    /// Called on the main actor with the photograph and the Studio's acknowledgement.
    var onAck: ((QueuedPhoto, PhotoAck) -> Void)?
    /// Called when a run has been ended at the Studio and its folder removed.
    var onRunEnded: ((RunRecord) -> Void)?

    private var client: StudioClient?
    /// The paired Studio's identity; runs of another are held until the person says so.
    private(set) var studio: String?
    private var studioName: String?
    /// Photographs being taken or written, by run: such a run is neither ended nor removed.
    private var inFlight: [String: Int] = [:]
    private(set) var currentRunID: String?
    private var items: [QueuedPhoto] = []
    private var records: [String: RunRecord] = [:]
    private var task: Task<Void, Never>?
    private var generation = 0
    /// Nil when unknown, or with a Studio without catalogs.
    private var openCatalogID: String?
    private var held: Set<String> = []
    /// Counts the retries, so a 404 that one of them overtook does not hold the run.
    private var retries = 0
    /// The first wait before a retry; it doubles.
    private let firstDelay: TimeInterval
    private static let resends = 3, endRounds = 3
    /// Sends of each photograph that arrived damaged, and incomplete answers to each run's end.
    private var damagedSends: [URL: Int] = [:]
    private var rounds: [String: Int] = [:]

    private let transport: UploadTransport?
    private let host: SendHost
    private let policy: RetryPolicy
    private let window: PreparationWindow
    private let network: NetworkWatch
    private let defaults: UserDefaults
    /// The files' sizes, by photograph folder: asked for on every change of the queue.
    private var sizes: [URL: Int64] = [:]
    /// Behind the front: photographs go only by the background uploader.
    private var away = false
    /// False after a launch behind the front until the system has delivered every answer it held: a photograph
    /// whose answer is still on its way must not be handed over again.
    private var settled = true
    private var recovered = false
    private var recovery: Task<Void, Never>?
    private var handing: Task<Void, Never>?
    private var ending = false
    /// By photograph (`key`): the task that has it now, what its next one carries, and those left for the front.
    private var handed: [String: (task: TransportTask, bytes: Int64)] = [:]
    private var next: [String: (tries: Int, earliest: Date)] = [:]
    /// The photograph whose body is being written now.
    private var writing: String?
    /// Runs held because the Studio showed another key than the pairing's.
    private var wrongKey: Set<String> = []
    private var calledOff: Set<String> = []
    /// Tasks already answered, so a list of the system's tasks read earlier does not bring one back.
    private var answered: Set<String> = []
    private var lastSerial = 0

    init(firstDelay: TimeInterval = 1.0, transport: UploadTransport? = nil, host: SendHost? = nil,
         policy: RetryPolicy = RetryPolicy(), window: PreparationWindow = PreparationWindow(),
         network: NetworkWatch? = nil, defaults: UserDefaults = .standard) {
        self.firstDelay = firstDelay
        self.transport = transport
        self.host = host ?? SendHost()
        self.policy = policy
        self.window = window
        self.network = network ?? NetworkWatch()
        self.defaults = defaults
        self.network.onChange { [weak self] in self?.networkChanged() }
        guard let transport else { return }
        away = !self.host.isInFront()
        settled = !away
        transport.onComplete = { [weak self] task, result in self?.completed(task, result) }
        recovery = Task { await recover() }
    }

    /// Loads every run a previous launch left, oldest first, and starts sending.
    func load(client: StudioClient?, studio: String? = nil, studioName: String? = nil) {
        self.client = client
        self.studio = studio
        self.studioName = studioName
        let fm = FileManager.default
        let runs = ((try? fm.contentsOfDirectory(atPath: QueuedPhoto.base.path)) ?? []).compactMap { RunRecord.load(runID: $0) }
            .sorted { $0.startedAt < $1.startedAt }
        records = Dictionary(uniqueKeysWithValues: runs.map { ($0.runID, $0) })
        items = runs.flatMap { QueuedPhoto.pending(runID: $0.runID) }
        // Records from before the identity was kept were made for the Studio paired then, which is this one.
        stamp(studio, name: studioName)
        for r in runs { retally(r.runID) }
        sweepBodies()
        retryHeld()
    }

    private func stamp(_ studio: String?, name: String?) {
        guard let studio else { return }
        for var r in records.values where r.studio == nil {
            r.studio = studio
            r.studioName = name
            records[r.runID] = r
            r.save()
        }
    }

    private static let unknownStudio = "unknown"

    /// Whether the run belongs to another Studio than the paired one; with none paired, any Studio's does.
    private func elsewhere(_ runID: String) -> Bool {
        guard let made = records[runID]?.studio else { return false }
        return made != studio
    }

    /// The person's explicit yes for one run.
    func sendHere(runID: String) {
        guard var r = records[runID], let studio else { return }
        r.studio = studio
        r.studioName = studioName
        records[runID] = r
        r.save()
        retryHeld()
    }

    /// Nothing is sent until a client is given again.
    func suspend() {
        stop()
        callOff(handed.values.map(\.task))
        handed = [:]
        client = nil
    }

    func captureBegan(runID: String) { inFlight[runID, default: 0] += 1 }

    func captureEnded(runID: String) {
        inFlight[runID] = max(0, inFlight[runID, default: 0] - 1)
        if inFlight[runID] == 0 { inFlight[runID] = nil }
        counts()
        pump()
    }

    func capturing(runID: String) -> Int { inFlight[runID] ?? 0 }

    /// Returns once the run's photographs are all written.
    func whenCaptured(runID: String) async {
        while capturing(runID: runID) > 0 { try? await Task.sleep(nanoseconds: 20_000_000) }
    }

    /// Photographs waiting whose run has no record.
    var orphans: Int { items.count { records[$0.runID] == nil } }

    func begin(_ record: RunRecord) {
        var record = record
        if record.studio == nil { record.studio = studio; record.studioName = studioName }
        record.save()
        records[record.runID] = record
        currentRunID = record.runID
        sent = 0
        rejected = 0
        counts()
        if record.mobile == nil, !defaults.bool(forKey: Prefs.uploadLaterKey), waits(record.runID) != nil {
            asksMobile = record.runID
        }
    }

    // MARK: Mobile data

    private func rule(_ runID: String) -> NetworkRule {
        NetworkRule.of(batchAllowed: records[runID]?.mobile == true, defaults: defaults)
    }

    private func waits(_ runID: String) -> NetworkWait? { rule(runID).waits(on: network.path) }

    private func allowMobile(_ runID: String, _ yes: Bool) {
        guard var r = records[runID] else { return }
        r.mobile = yes
        records[runID] = r
        r.save()
    }

    /// The answer to the question at the start of a capture.
    func answerMobile(runID: String, send: Bool) {
        asksMobile = nil
        allowMobile(runID, send)
        rulesChanged()
    }

    /// The person's tap: what waits now goes over the network there is.
    func sendNowOverMobile() {
        for runID in Set(items.map(\.runID)) where waits(runID) != nil { allowMobile(runID, true) }
        rulesChanged()
    }

    /// The setting was changed. Turning it off takes back every batch's permission too.
    func mobileSettingChanged() {
        if !defaults.bool(forKey: Prefs.mobileDataKey) {
            for r in records.values where r.mobile == true { allowMobile(r.runID, false) }
        }
        rulesChanged()
    }

    /// What is on its way was made under another rule: it is called off and handed over again.
    private func rulesChanged() {
        if !ending { stop() }
        callOff(handed.values.map(\.task))
        handed = [:]
        counts()
        topUp()
        pump()
    }

    private func networkChanged() {
        // What was said of a send that failed on the network now gone says nothing of this one.
        if items.contains(where: { waits($0.runID) != nil }) { lastError = nil }
        counts()
        topUp()
        pump()
    }

    private func bytes(of photo: QueuedPhoto) -> Int64 {
        if let known = sizes[photo.dir] { return known }
        let files = [photo.imageURL, photo.depthURL, photo.confidenceURL].compactMap { $0 }
        let total = files.reduce(Int64(0)) {
            $0 + Int64((try? $1.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
        }
        if total > 0 { sizes[photo.dir] = total }
        return total
    }

    private func countWaiting() {
        let kept = items.filter { !held.contains($0.runID) && !elsewhere($0.runID) && waits($0.runID) != nil }
        let why = kept.first.flatMap { waits($0.runID) }
        let names = Set(kept.compactMap { records[$0.runID]?.projectName })
        let found = why.map {
            MobileWait(why: $0, count: kept.count, bytes: kept.reduce(0) { $0 + bytes(of: $1) },
                       project: names.count == 1 ? names.first : nil)
        }
        if found != mobileWait { mobileWait = found }
        let current = currentRunID.map { waits($0) != nil } ?? false
        if current != currentWaits { currentWaits = current }
    }

    func resume(runID: String) {
        currentRunID = runID
        sent = records[runID]?.acknowledged.count ?? 0
        counts()
    }

    func record(_ runID: String) -> RunRecord? { records[runID] }

    var isSending: Bool { task != nil }

    /// The catalog the Studio has open, told on every read; held runs are tried again only when it changed.
    func openCatalog(_ id: String?) {
        guard id != openCatalogID else { return }
        openCatalogID = id
        retryHeld()
    }

    /// One more request for each held run.
    func retryHeld() {
        held = []
        wrongKey = []
        retries += 1
        counts()
        pump()
    }

    private func hold(_ runID: String, unlessRetriedSince asked: Int) {
        if asked == retries { held.insert(runID) }
        counts()
    }

    static func heldWording(catalogID: String?, catalogName: String?, open: String?) -> String {
        if let catalogID, let open, catalogID != open, let catalogName { return "waits for the Studio to open \(catalogName)" }
        return notFoundWording
    }

    private static let notFoundWording = "waits: the Studio does not find it"
    private static let wrongKeyWording = "waits: the Studio's key does not match its pairing code"

    /// Why nothing of the run is being sent or ended; nil when nothing holds it.
    func heldNote(runID: String) -> String? {
        if let r = records[runID], elsewhere(runID) { return "made for \(r.studioName ?? "another Studio")" }
        guard let r = records[runID], held.contains(runID), r.endRefused != true else { return nil }
        if wrongKey.contains(runID) { return Self.wrongKeyWording }
        return Self.heldWording(catalogID: r.catalogID, catalogName: r.catalogName, open: openCatalogID)
    }

    private func captureNote(_ r: RunRecord) -> String {
        if wrongKey.contains(r.runID) { return "The Studio's key does not match: photographs stay on the phone" }
        let changed = r.catalogID != nil && openCatalogID != nil && r.catalogID != openCatalogID
        return (changed ? "The Studio changed catalog" : "Not found by the Studio") + ": photographs stay on the phone"
    }

    private static func holdsPhotographs(runID: String) -> Bool {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: QueuedPhoto.root(runID: runID).path)) ?? []
        return names.contains { $0.hasSuffix(".rejected") || $0.hasSuffix(".damaged") }
            || !QueuedPhoto.pending(runID: runID).isEmpty
    }

    func noteIntrinsics(_ k: IntrinsicsRecord, runID: String) {
        guard var r = records[runID], r.firstIntrinsics == nil else { return }
        r.firstIntrinsics = k
        records[runID] = r
        r.save()
    }

    func updateClient(_ client: StudioClient, studio: String? = nil, studioName: String? = nil) {
        // What was made before this pairing keeps the identity it was made under. A run with none, loaded by a
        // phone that was not paired, is not known to be this Studio's: it waits for "Send here".
        stamp(self.studio ?? (studio == nil ? nil : Self.unknownStudio), name: self.studioName)
        if let studio {
            self.studio = studio
            self.studioName = studioName
        }
        self.client = client
        pairingLost = false
        keyChanged = false
        retryHeld()
    }

    /// `ledger` is what was hashed at capture; without it the files are read when their turn comes.
    func enqueue(_ photo: QueuedPhoto, ledger: [LedgerItem] = []) {
        note(ledger, runID: photo.runID)
        items.append(photo)
        counts()
        pump()
        topUp()
    }

    /// No photograph of the run was ever stored: nothing queued, sent, listed or parked.
    func isUntouched(runID: String) -> Bool {
        guard let r = records[runID], capturing(runID: runID) == 0 else { return false }
        return r.acknowledged.isEmpty && (r.ledger ?? []).isEmpty && !Self.holdsPhotographs(runID: runID)
            && !items.contains { $0.runID == runID }
    }

    /// Removes a run with nothing in it from the Studio; an older Studio gets it ended.
    func discard(runID: String) {
        guard var r = records[runID] else { return }
        r.empty = true
        records[runID] = r
        end(runID: runID)
    }

    /// A run the Studio made for a capture that is gone by the time it answers.
    func discardOrphan(_ record: RunRecord) {
        var r = record
        if r.studio == nil { r.studio = studio; r.studioName = studioName }
        r.empty = true
        r.ended = true
        r.save()
        records[r.runID] = r
        pump()
    }

    /// The run is over on the phone: it ends at the Studio as soon as its last photograph is there.
    func end(runID: String) {
        guard var r = records[runID] else { return }
        r.ended = true
        records[runID] = r
        r.save()
        // A question left open with the capture is not put to the next one.
        if asksMobile == runID { asksMobile = nil }
        if currentRunID == runID { currentRunID = nil }
        counts()
        pump()
    }

    /// Drops a run's unsent photographs (the person chose to); an ended run then ends at the Studio
    /// with what it has.
    /// The photographs a run still holds: waiting, refused and damaged.
    func files(runID: String) -> [URL] { SetAside.photographs(in: QueuedPhoto.root(runID: runID)) }

    /// Refused and damaged photographs go back in the queue.
    func tryAgain(runID: String) {
        guard var r = records[runID] else { return }
        let fm = FileManager.default
        let root = QueuedPhoto.root(runID: runID)
        var back: [String] = []
        for name in (try? fm.contentsOfDirectory(atPath: root.path)) ?? [] {
            for suffix in [".rejected", ".damaged"] where name.hasSuffix(suffix) {
                let plain = String(name.dropLast(suffix.count))
                if (try? fm.moveItem(at: root.appendingPathComponent(name), to: root.appendingPathComponent(plain))) != nil {
                    back.append(plain)
                }
            }
        }
        r.endRefused = nil
        if var ledger = r.ledger {
            for i in ledger.indices where back.contains(where: { ledger[i].id.hasPrefix($0) })
                && (ledger[i].status == .rejected || ledger[i].status == .damaged) {
                ledger[i].status = nil
                ledger[i].reason = nil
            }
            r.ledger = ledger
        }
        records[runID] = r
        r.save()
        items += QueuedPhoto.pending(runID: runID).filter { photo in !items.contains(photo) }
        damagedSends = [:]
        retryHeld()
    }

    func dropWaiting(runID: String) {
        stop()
        let dropped = items.filter { $0.runID == runID }
        mark(dropped, runID: runID, .dropped, "dropped on the phone")
        for photo in dropped { try? FileManager.default.removeItem(at: photo.dir) }
        items.removeAll { $0.runID == runID }
        counts()
        pump()
    }

    func deleteRejected() {
        deleteParked(".rejected")
        rejected = 0
    }

    /// Photographs that kept arriving damaged are the only copies: they go only when the person says so.
    func deleteDamaged() { deleteParked(".damaged") }

    private func deleteParked(_ suffix: String) {
        let fm = FileManager.default
        for run in (try? fm.contentsOfDirectory(atPath: QueuedPhoto.base.path)) ?? [] {
            let dir = QueuedPhoto.root(runID: run)
            for name in (try? fm.contentsOfDirectory(atPath: dir.path)) ?? [] where name.hasSuffix(suffix) {
                try? fm.removeItem(at: dir.appendingPathComponent(name))
            }
        }
        for r in records.values where r.endRefused == true && !Self.holdsPhotographs(runID: r.runID) { finish(r) }
    }

    private func note(_ new: [LedgerItem], runID: String) {
        guard !new.isEmpty, var r = records[runID] else { return }
        r.ledger = Ledger.adding(new, to: r.ledger ?? [])
        records[runID] = r
        r.save()
    }

    /// Says in the ledger why some of a run's photographs are not being sent any further.
    private func mark(_ photos: [QueuedPhoto], runID: String, _ status: LedgerItem.Status, _ reason: String) {
        let known = Set((records[runID]?.ledger ?? []).map(\.id))
        note(photos.filter { !known.contains($0.photoID) }.flatMap(Ledger.read), runID: runID)
        guard var r = records[runID], var ledger = r.ledger else { return }
        let marked = Set(photos.map(\.photoID))
        for i in ledger.indices where marked.contains(ledger[i].id) {
            ledger[i].status = status
            ledger[i].reason = reason
        }
        r.ledger = ledger
        records[runID] = r
        r.save()
        retally(runID)
    }

    private func retally(_ runID: String) {
        guard let r = records[runID] else { return }
        let tally = RunTally(r, waiting: Set(items.filter { $0.runID == runID }.map(\.photoID)))
        if tally.damaged > 0 || tally.confirmed != nil { tallies[runID] = tally }
    }

    /// The photograph's ledger entries, hashing its files off the main actor when the ledger has none.
    private func entries(of photo: QueuedPhoto) async -> [LedgerItem] {
        let known = (records[photo.runID]?.ledger ?? []).filter { $0.id == photo.photoID }
        if !known.isEmpty { return known }
        let read = await Task.detached(priority: .userInitiated) { Ledger.read(photo) }.value
        note(read, runID: photo.runID)
        return read
    }

    /// Takes the photograph out of the queue and keeps its folder under another name.
    private func park(_ photo: QueuedPhoto, as status: LedgerItem.Status, reason: String) {
        try? FileManager.default.removeItem(at: Self.body(of: photo))
        items.removeAll { $0 == photo }
        counts()
        mark([photo], runID: photo.runID, status, reason)
        let parked = photo.dir.deletingLastPathComponent()
            .appendingPathComponent(photo.dir.lastPathComponent + "." + status.rawValue)
        try? FileManager.default.moveItem(at: photo.dir, to: parked)
    }

    /// Queues what the Studio lacks and the phone still has, and records what neither has. False when
    /// another end would get the same answer.
    private func recover(_ runID: String, missing: [ItemRef], mismatch: [ItemRef]) -> Bool {
        rounds[runID, default: 0] += 1
        guard rounds[runID, default: 0] <= Self.endRounds, var r = records[runID] else { return false }
        let onDisk = QueuedPhoto.pending(runID: runID)
        let names = (try? FileManager.default.contentsOfDirectory(atPath: QueuedPhoto.root(runID: runID).path)) ?? []
        func number(_ name: String) -> Int? { Int(name.prefix { $0 != "." }) }
        let parked = Set(names.filter { $0.contains(".") }.compactMap(number))
        var ledger = r.ledger ?? []
        var progressed = false
        for (ref, isMissing) in missing.map({ ($0, true) }) + mismatch.map({ ($0, false) }) {
            let i = ledger.firstIndex { $0.id == ref.id && $0.role.rawValue == ref.role }
            // Declared as not to be sent: the answer will not change that.
            if let i, ledger[i].status != nil { continue }
            if let photo = onDisk.first(where: { $0.photoID == ref.id }) {
                if !items.contains(photo) { items.append(photo) }
                progressed = true
            } else if let i, !parked.contains(number(ref.id) ?? -1) {
                ledger[i].status = isMissing ? .lost : .damaged
                ledger[i].reason = isMissing ? "not on the phone" : "damaged at the Studio"
                progressed = true
            }
        }
        r.ledger = ledger
        records[runID] = r
        r.save()
        retally(runID)
        counts()
        return progressed
    }

    /// Every run on the phone with its waiting, rejected and damaged photographs and its size.
    func stored() -> [StoredRun] {
        let fm = FileManager.default
        return records.values.sorted { $0.startedAt < $1.startedAt }.map { r in
            let dir = QueuedPhoto.root(runID: r.runID)
            let names = (try? fm.contentsOfDirectory(atPath: dir.path)) ?? []
            var bytes: Int64 = 0
            if let e = fm.enumerator(at: dir, includingPropertiesForKeys: [.fileSizeKey]) {
                for case let url as URL in e { bytes += Int64((try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0) }
            }
            return StoredRun(id: r.runID, projectName: r.projectName, ended: r.ended,
                             waiting: items.filter { $0.runID == r.runID }.count,
                             rejected: names.filter { $0.hasSuffix(".rejected") }.count,
                             damaged: names.filter { $0.hasSuffix(".damaged") }.count, bytes: bytes,
                             held: heldNote(runID: r.runID), startedAt: r.startedAt,
                             madeFor: elsewhere(r.runID) ? r.studioName ?? "another Studio" : nil)
        }
    }

    /// Per project, what its runs still hold, oldest run's project first.
    func waitingByProject() -> [PhoneWaiting] {
        var out: [PhoneWaiting] = []
        for r in records.values.sorted(by: { $0.startedAt < $1.startedAt }) {
            let names = (try? FileManager.default.contentsOfDirectory(atPath: QueuedPhoto.root(runID: r.runID).path)) ?? []
            let waiting = items.filter { $0.runID == r.runID }.count
            let rejected = names.filter { $0.hasSuffix(".rejected") }.count
            let damaged = names.filter { $0.hasSuffix(".damaged") }.count
            guard waiting + rejected + damaged > 0 else { continue }
            let at = out.firstIndex { $0.projectID == r.projectID }
                ?? { out.append(PhoneWaiting(projectID: r.projectID, projectName: r.projectName)); return out.count - 1 }()
            out[at].waiting += waiting
            out[at].rejected += rejected
            out[at].damaged += damaged
            out[at].held = out[at].held ?? heldNote(runID: r.runID) ?? waits(r.runID)?.inLine
        }
        return out
    }

    func stop() {
        task?.cancel()
        task = nil
        generation += 1
    }

    private func counts() {
        countWaiting()
        waiting = items.filter { $0.runID == currentRunID }.count
        waitingElsewhere = items.count - waiting
        let others = Set(items.map(\.runID)).subtracting([currentRunID].compactMap { $0 })
        let notes = others.map { heldNote(runID: $0) }
        let distinct = Set(notes.compactMap { $0 })
        if distinct.isEmpty || notes.contains(nil) { heldElsewhere = nil }
        else { heldElsewhere = distinct.count == 1 ? distinct.first : Self.notFoundWording }
        heldCurrent = currentRunID.flatMap { records[$0] }.flatMap { held.contains($0.runID) ? captureNote($0) : nil }
    }

    private func pump() {
        guard task == nil, client != nil, !pairingLost else { return }
        generation += 1
        let mine = generation
        task = Task { await self.run(generation: mine) }
    }

    private func run(generation mine: Int) async {
        var delay = firstDelay
        while let client, !Task.isCancelled, !StudioStanding.shared.blocks {
            if !away, let photo = items.first(where: {
                !held.contains($0.runID) && !elsewhere($0.runID) && waits($0.runID) == nil
            }) {
                // A photograph is never dropped for want of a record: it is read again, else it waits.
                guard let r = records[photo.runID] ?? RunRecord.load(runID: photo.runID) else {
                    held.insert(photo.runID); counts(); continue
                }
                records[photo.runID] = r
                let asked = retries
                do {
                    let declared = await entries(of: photo)
                    if Task.isCancelled { break }
                    let ack = try await client.uploadPhoto(projectID: r.projectID, runID: r.runID, photo: photo,
                                                           sent: declared, network: rule(r.runID))
                    if Task.isCancelled { break }
                    // A background answer for it may have arrived meanwhile.
                    if !items.contains(photo) { continue }
                    if let doubt = Ledger.doubt(ack, sent: declared) { throw StudioError.mismatch(doubt) }
                    accept(photo, ack)
                    delay = firstDelay
                } catch StudioError.mismatch(let why) {
                    if Task.isCancelled { break }
                    if !items.contains(photo) { continue }
                    damagedSends[photo.dir, default: 0] += 1
                    if damagedSends[photo.dir, default: 0] > Self.resends {
                        parkDamaged(photo, why)
                        delay = firstDelay
                    } else {
                        lastError = "Photograph \(photo.index) arrived damaged. Sending it again in \(Int(delay)) s."
                        try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
                        delay = min(delay * 2, 30)
                    }
                } catch let err as StudioError where err.isNotFound {
                    // Says nothing about the photograph: the run is not where the Studio looks now.
                    hold(r.runID, unlessRetriedSince: asked)
                    lastError = "\(err.localizedDescription) The photographs stay on the phone."
                } catch let err as StudioError where err.isPermanent {
                    if items.contains(photo) { reject(photo, err) }
                } catch let err as StudioError where err.isAuth {
                    losePairing()
                    break
                } catch StudioError.pinMismatch {
                    loseKey()
                    break
                } catch {
                    if Task.isCancelled { break }
                    if !items.contains(photo) { continue }
                    lastError = "\(error.localizedDescription) Retrying in \(Int(delay)) s."
                    try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
                    delay = min(delay * 2, 30)
                }
                continue
            }
            // Nothing left to send: end the runs that are over on the phone.
            let pendingRuns = Set(items.map(\.runID))
            guard let r = records.values.sorted(by: { $0.startedAt < $1.startedAt })
                .first(where: { rec in
                    rec.ended && rec.endRefused != true && !held.contains(rec.runID) && !pendingRuns.contains(rec.runID)
                        && rec.runID != currentRunID && inFlight[rec.runID] == nil && !elsewhere(rec.runID)
                })
            else { break }
            let asked = retries
            ending = true
            defer { ending = false }
            do {
                if r.empty == true {
                    do {
                        try await client.deleteRun(projectID: r.projectID, runID: r.runID)
                        finish(r)
                        continue
                    } catch let err as StudioError where err.isPermanent {
                        // An older Studio: the run is ended as any other.
                    }
                }
                var cameras: [String: Any] = [:]
                if let k = r.firstIntrinsics {
                    cameras["cam0"] = ["model": "pinhole", "width": k.width, "height": k.height,
                                       "fx": k.fx, "fy": k.fy, "cx": k.cx, "cy": k.cy] as [String: Any]
                }
                let reply = try await client.endRun(
                    projectID: r.projectID, runID: r.runID, sha256: r.acknowledged,
                    items: Ledger.covers(r) ? r.ledger ?? [] : nil, cameras: cameras)
                switch reply {
                case .ended(let inventory):
                    var done = records[r.runID] ?? r
                    done.inventory = inventory
                    records[r.runID] = done
                    done.save()
                    retally(r.runID)
                    close(done)
                case .incomplete(let missing, let mismatch, let message):
                    if !recover(r.runID, missing: missing, mismatch: mismatch) {
                        lastError = "Run \(r.runID) could not be ended: \(message)"
                        close(records[r.runID] ?? r)
                    } else {
                        topUp()
                    }
                }
            } catch let err as StudioError where err.isPermanent {
                lastError = "Run \(r.runID) could not be ended: \(err.localizedDescription)"
                // The Studio will not end it (already ended, or the list differs). Photographs still here
                // are never deleted for that.
                if err.isNotFound {
                    // Sent in full but not ended: it is ended once the Studio finds it.
                    hold(r.runID, unlessRetriedSince: asked)
                } else {
                    close(records[r.runID] ?? r)
                }
            } catch StudioError.pinMismatch {
                loseKey()
                break
            } catch {
                if Task.isCancelled { break }
                // Behind the front one try: the system waits to be told the app is done.
                if away {
                    lastError = error.localizedDescription
                    break
                }
                lastError = "\(error.localizedDescription) Retrying in \(Int(delay)) s."
                // Only waiting now, so the app coming or going may stop the wait.
                ending = false
                try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
                delay = min(delay * 2, 30)
            }
        }
        if generation == mine { task = nil }
    }

    /// The Studio vouches for the photograph's files.
    private func accept(_ photo: QueuedPhoto, _ ack: PhotoAck) {
        guard items.contains(photo), var r = records[photo.runID] else { return }
        items.removeAll { $0 == photo }
        // The record first: the folder goes only once the phone has written down why.
        if !r.acknowledged.contains(ack.sha256) { r.acknowledged.append(ack.sha256) }
        records[photo.runID] = r
        r.save()
        try? FileManager.default.removeItem(at: photo.dir)
        if photo.runID == currentRunID { sent += 1 }
        counts()
        lastError = nil
        onAck?(photo, ack)
    }

    private func reject(_ photo: QueuedPhoto, _ error: StudioError) {
        if photo.runID == currentRunID { rejected += 1 }
        lastError = "Photograph \(photo.index) rejected. \(error.localizedDescription)"
        var why = error.localizedDescription
        if case .http(_, let detail) = error { why = detail }
        park(photo, as: .rejected, reason: why)
    }

    private func parkDamaged(_ photo: QueuedPhoto, _ why: String) {
        park(photo, as: .damaged, reason: why)
        lastError = "Photograph \(photo.index) arrives damaged; it stays on the phone."
    }

    private func losePairing() {
        pairingLost = true
        lastError = "The Studio no longer accepts this phone. Pair again."
    }

    /// Another key at the Studio's address: nothing is tried again until the phone is paired again.
    private func loseKey() {
        pairingLost = true
        keyChanged = true
        lastError = "\(StudioError.pinMismatch.localizedDescription) The photographs stay on the phone."
    }

    /// Nothing more is asked of the Studio for this run. Photographs still here (refused or damaged) are
    /// the only copies: the folder stays and is not asked about again; refused ones go when the person
    /// deletes them.
    private func close(_ r: RunRecord) {
        guard Self.holdsPhotographs(runID: r.runID) else { return finish(r) }
        var kept = r
        kept.endRefused = true
        records[r.runID] = kept
        kept.save()
        counts()
    }

    /// The run's folder goes: nothing of it is left on the phone.
    private func finish(_ r: RunRecord) {
        // A photograph that arrived meanwhile keeps its run.
        guard inFlight[r.runID] == nil, !Self.holdsPhotographs(runID: r.runID) else { return }
        records[r.runID] = nil
        try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: r.runID))
        counts()
        onRunEnded?(r)
    }

    // MARK: Behind the front

    /// The app enters the background: the unsent photographs go to the background uploader, the one going now too.
    func leave() {
        guard transport != nil, !away else { return }
        away = true
        settled = true
        // Taken before returning, or the system may suspend the app before a body is written.
        let giveBack = host.borrowTime()
        for var r in records.values where r.givenUp != nil {
            r.givenUp = nil
            records[r.runID] = r
            r.save()
        }
        // A run's end is let finish: its answer says what the Studio holds.
        if !ending { stop() }
        topUp()
        pump()
        Task {
            await settleHandover()
            giveBack()
        }
    }

    /// The app is active again: the tasks are called off and the queue sends what is left itself. One the
    /// Studio had already taken is sent again, and answered as a duplicate.
    func comeBack() {
        guard transport != nil, away else { return }
        away = false
        settled = true
        callOff(handed.values.map(\.task))
        handed = [:]
        next = [:]
        sweepBodies()
        // A loop waiting to end a run again must not keep the photographs waiting with it.
        if !ending { stop() }
        pump()
    }

    /// The system has handed over every answer it held: hand over more, and end the runs that are done, in the
    /// time it gives.
    func delivered() async {
        guard transport != nil else { return }
        await recovery?.value
        settled = true
        topUp()
        await handing?.value
        pump()
        await task?.value
        await handing?.value
    }

    /// Returns when nothing more is being handed over.
    func settleHandover() async {
        await recovery?.value
        await handing?.value
    }

    private static func key(_ runID: String, _ index: Int) -> String { "\(runID)/\(index)" }
    private static func key(_ photo: QueuedPhoto) -> String { key(photo.runID, photo.index) }
    private static let bodyName = "upload.body"
    private static func body(of photo: QueuedPhoto) -> URL { photo.dir.appendingPathComponent(bodyName) }
    private static func runID(of task: TransportTask) -> String {
        String(task.sendID.dropFirst(TransportSplit.livePrefix.count))
    }

    /// A task's serial is unique, so calling one off never takes its successor, and ends in what the next launch
    /// must know: how often the photograph arrived damaged, and how often it was tried.
    private func serial(damaged: Int, tries: Int) -> Int {
        lastSerial = max(lastSerial + 1, Int(Date().timeIntervalSince1970 * 1000))
        return lastSerial * 100 + min(damaged, 9) * 10 + min(tries, 9)
    }

    private func callOff(_ tasks: [TransportTask]) {
        calledOff.formUnion(tasks.map(\.label))
        transport?.cancel(tasks)
        for task in tasks {
            let dir = QueuedPhoto.dir(runID: Self.runID(of: task), index: task.index)
            try? FileManager.default.removeItem(at: dir.appendingPathComponent(Self.bodyName))
        }
    }

    /// What the system still has from before this launch.
    private func recover() async {
        guard let transport else { return }
        let tasks = await transport.tasks()
        recovered = true
        // A task made for another network than its run's now, as by a build from before the setting, is
        // called off: the photograph is handed over again.
        let stale = tasks.filter { task in
            task.network.map { $0 != rule(Self.runID(of: task)) } ?? false
        }
        callOff(stale)
        let kept = tasks.filter { !stale.contains($0) }
        guard away else {
            let ours = Set(handed.values.map(\.task.label))
            callOff(kept.filter { !ours.contains($0.label) })
            return sweepBodies()
        }
        for task in kept where !answered.contains(task.label) {
            let key = Self.key(Self.runID(of: task), task.index)
            let body = QueuedPhoto.dir(runID: Self.runID(of: task), index: task.index)
                .appendingPathComponent(Self.bodyName)
            let bytes = (try? body.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init) ?? 0
            if handed[key] == nil { handed[key] = (task, bytes) }
        }
        sweepBodies()
        topUp()
    }

    /// Removes the bodies no task reads. Only once the system's tasks are known.
    private func sweepBodies() {
        guard transport != nil, recovered else { return }
        for photo in items where handed[Self.key(photo)] == nil && writing != Self.key(photo) {
            try? FileManager.default.removeItem(at: Self.body(of: photo))
        }
    }

    private func topUp() {
        guard transport != nil, away, settled, recovered else { return }
        let previous = handing
        handing = Task {
            await previous?.value
            await handOver()
        }
    }

    private func handOver() async {
        guard let transport, away else { return }
        let giveBack = host.borrowTime()
        defer { giveBack() }
        while away, !pairingLost, !StudioStanding.shared.blocks, let client,
              let photo = items.first(where: { photo in
                  let key = Self.key(photo)
                  return !held.contains(photo.runID) && !elsewhere(photo.runID) && handed[key] == nil
                      && records[photo.runID]?.givenUp?.contains(photo.index) != true
              }) {
            let key = Self.key(photo)
            let size = (try? photo.imageURL.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init)
            guard window.count(next: [size], estimate: nil, held: handed.values.reduce(0) { $0 + $1.bytes },
                               heldCount: handed.count, free: host.freeBytes()) > 0 else { return }
            let declared = await entries(of: photo)
            let body = Self.body(of: photo)
            writing = key
            defer { writing = nil }
            let written = await Task.detached(priority: .userInitiated) { () -> (String, Int64)? in
                guard let form = try? StudioClient.photoForm(photo, sent: declared),
                      (try? form.body.write(to: body, options: .atomic)) != nil else { return nil }
                // The photograph it repeats is the copy that matters.
                var file = body
                var values = URLResourceValues()
                values.isExcludedFromBackup = true
                try? file.setResourceValues(values)
                return (form.contentType, Int64(form.body.count))
            }.value
            guard away, items.contains(photo), handed[key] == nil, let r = records[photo.runID] else {
                try? FileManager.default.removeItem(at: body)
                continue
            }
            guard let (contentType, bytes) = written else {
                giveUp(photo)
                continue
            }
            let again = next.removeValue(forKey: key)
            let job = UploadJob(
                url: client.base.appendingPathComponent(
                    StudioClient.photosPath(projectID: r.projectID, runID: r.runID)),
                token: client.token, contentType: contentType, body: body, earliest: again?.earliest,
                sendID: TransportSplit.livePrefix + photo.runID, index: photo.index,
                serial: serial(damaged: damagedSends[photo.dir] ?? 0, tries: again?.tries ?? 0),
                network: rule(photo.runID))
            let id = transport.start(job)
            handed[key] = (TransportTask(id: id, sendID: job.sendID, index: job.index, serial: job.serial), bytes)
        }
    }

    /// One task's answer. The folder says whether it still matters: a photograph already verified, parked or
    /// dropped is not on it, so a second answer for it changes nothing.
    private func completed(_ task: TransportTask, _ result: TransportResult) {
        let runID = Self.runID(of: task)
        let key = Self.key(runID, task.index)
        let current = handed[key]?.task.label == task.label
        // A later task has the photograph: only a success of this one still counts.
        let superseded = !current && handed[key] != nil
        if current { handed[key] = nil }
        answered.insert(task.label)
        let ours = calledOff.remove(task.label) != nil
        // Its body goes with it, unless a later task or the writing of one has the file.
        if current || (!superseded && recovered && writing != key) {
            let dir = QueuedPhoto.dir(runID: runID, index: task.index)
            try? FileManager.default.removeItem(at: dir.appendingPathComponent(Self.bodyName))
        }
        guard let photo = items.first(where: { $0.runID == runID && $0.index == task.index }) else { return }
        defer {
            topUp()
            pump()
        }
        switch result {
        case .answer(let status, let data) where (200..<300).contains(status):
            guard let ack = StudioClient.photoAck(data) else {
                if !superseded { tryAgain(photo, task, counted: true) }
                return
            }
            let declared = (records[runID]?.ledger ?? []).filter { $0.id == photo.photoID }
            let sent = declared.isEmpty ? Ledger.read(photo) : declared
            if let why = Ledger.doubt(ack, sent: sent) {
                if !superseded { arrivedDamaged(photo, task, why) }
                return
            }
            if let other = handed.removeValue(forKey: key) { callOff([other.task]) }
            note(sent, runID: runID)
            accept(photo, ack)
        case .answer(let status, let data):
            guard !superseded else { return }
            let error = StudioClient.failure(status: status, data: data, damaged: StudioClient.damagedCodes)
            if case .mismatch(let why) = error {
                arrivedDamaged(photo, task, why)
            } else if error.isNotFound {
                // In front the queue asks for itself, and a catalog may have opened since this was sent.
                guard away else { return }
                lastError = "\(error.localizedDescription) The photographs stay on the phone."
                hold(runID, unlessRetriedSince: retries)
            } else if case .http(426, _) = error {
                tryAgain(photo, task, counted: false)
            } else if error.isPermanent {
                reject(photo, error)
            } else if error.isAuth {
                if away { losePairing() }
            } else {
                tryAgain(photo, task, counted: true)
            }
        case .failed(.pinMismatch):
            // Trying again meets the same key: the run waits, as for a 404.
            guard !superseded, !ours, away else { return }
            lastError = "\(StudioError.pinMismatch.localizedDescription) The photographs stay on the phone."
            giveUp(photo)
            wrongKey.insert(runID)
            hold(runID, unlessRetriedSince: retries)
        case .failed, .interrupted:
            guard !superseded, !ours else { return }
            tryAgain(photo, task, counted: result != .interrupted)
        }
    }

    private func giveUp(_ photo: QueuedPhoto) {
        guard var r = records[photo.runID], r.givenUp?.contains(photo.index) != true else { return }
        r.givenUp = (r.givenUp ?? []) + [photo.index]
        records[photo.runID] = r
        r.save()
    }

    private func arrivedDamaged(_ photo: QueuedPhoto, _ task: TransportTask, _ why: String) {
        let times = max(task.serial / 10 % 10, damagedSends[photo.dir] ?? 0) + 1
        damagedSends[photo.dir] = times
        if times > Self.resends { parkDamaged(photo, why) }
    }

    /// A few more tries with a wait; then it is left for the queue in front.
    private func tryAgain(_ photo: QueuedPhoto, _ task: TransportTask, counted: Bool) {
        guard away else { return }
        let key = Self.key(photo)
        let tries = task.serial % 10
        guard counted else {
            next[key] = (tries, Date())
            return
        }
        guard tries < policy.delays.count else {
            giveUp(photo)
            return
        }
        next[key] = (tries + 1, Date().addingTimeInterval(policy.delays[tries]))
    }
}
