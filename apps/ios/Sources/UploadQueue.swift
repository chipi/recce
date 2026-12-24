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
    /// Every file the app made for the run; nil from older builds.
    var ledger: [LedgerItem]?
    /// What the Studio said it holds when the run ended; nil from an older Studio.
    var inventory: RunInventory?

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
@MainActor
final class UploadQueue: ObservableObject {
    @Published private(set) var waiting = 0
    @Published private(set) var sent = 0
    @Published private(set) var rejected = 0
    @Published private(set) var lastError: String?
    @Published private(set) var pairingLost = false
    /// Waiting photographs of runs other than the current one.
    @Published private(set) var waitingElsewhere = 0
    /// Why none of those is being sent, when all of them are held.
    @Published private(set) var heldElsewhere: String?
    /// What the capture screen says while the current run is held.
    @Published private(set) var heldCurrent: String?
    /// What became of each run's photographs, once there is something to say.
    @Published private(set) var tallies: [String: RunTally] = [:]

    /// Called on the main actor with the photograph and the Studio's acknowledgement.
    var onAck: ((QueuedPhoto, PhotoAck) -> Void)?
    /// Called when a run has been ended at the Studio and its folder removed.
    var onRunEnded: ((RunRecord) -> Void)?

    private var client: StudioClient?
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

    init(firstDelay: TimeInterval = 1.0) {
        self.firstDelay = firstDelay
    }

    /// Loads every run a previous launch left, oldest first, and starts sending.
    func load(client: StudioClient?) {
        self.client = client
        let fm = FileManager.default
        let runs = ((try? fm.contentsOfDirectory(atPath: QueuedPhoto.base.path)) ?? []).compactMap { RunRecord.load(runID: $0) }
            .sorted { $0.startedAt < $1.startedAt }
        records = Dictionary(uniqueKeysWithValues: runs.map { ($0.runID, $0) })
        items = runs.flatMap { QueuedPhoto.pending(runID: $0.runID) }
        for r in runs { retally(r.runID) }
        retryHeld()
    }

    func begin(_ record: RunRecord) {
        record.save()
        records[record.runID] = record
        currentRunID = record.runID
        sent = 0
        rejected = 0
        counts()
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

    /// Why nothing of the run is being sent or ended; nil when nothing holds it.
    func heldNote(runID: String) -> String? {
        guard let r = records[runID], held.contains(runID), r.endRefused != true else { return nil }
        return Self.heldWording(catalogID: r.catalogID, catalogName: r.catalogName, open: openCatalogID)
    }

    private func captureNote(_ r: RunRecord) -> String {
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

    func updateClient(_ client: StudioClient) {
        self.client = client
        pairingLost = false
        retryHeld()
    }

    /// `ledger` is what was hashed at capture; without it the files are read when their turn comes.
    func enqueue(_ photo: QueuedPhoto, ledger: [LedgerItem] = []) {
        note(ledger, runID: photo.runID)
        items.append(photo)
        counts()
        pump()
    }

    /// The run is over on the phone: it ends at the Studio as soon as its last photograph is there.
    func end(runID: String) {
        guard var r = records[runID] else { return }
        r.ended = true
        records[runID] = r
        r.save()
        if currentRunID == runID { currentRunID = nil }
        counts()
        pump()
    }

    /// Drops a run's unsent photographs (the person chose to); an ended run then ends at the Studio
    /// with what it has.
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
                             held: heldNote(runID: r.runID))
        }
    }

    func stop() {
        task?.cancel()
        task = nil
        generation += 1
    }

    private func counts() {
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
        while let client, !Task.isCancelled {
            if let photo = items.first(where: { !held.contains($0.runID) }) {
                guard let r = records[photo.runID] else {
                    items.removeAll { $0 == photo }; counts(); continue
                }
                let asked = retries
                do {
                    let declared = await entries(of: photo)
                    if Task.isCancelled { break }
                    let ack = try await client.uploadPhoto(projectID: r.projectID, runID: r.runID, photo: photo,
                                                           sent: declared)
                    if Task.isCancelled { break }
                    if let doubt = Ledger.doubt(ack, sent: declared) { throw StudioError.mismatch(doubt) }
                    items.removeAll { $0 == photo }
                    // The record first: the folder goes only once the phone has written down why.
                    var rec = records[photo.runID] ?? r
                    if !rec.acknowledged.contains(ack.sha256) { rec.acknowledged.append(ack.sha256) }
                    records[photo.runID] = rec
                    rec.save()
                    try? FileManager.default.removeItem(at: photo.dir)
                    if photo.runID == currentRunID { sent += 1 }
                    counts()
                    lastError = nil
                    delay = firstDelay
                    onAck?(photo, ack)
                } catch StudioError.mismatch(let why) {
                    if Task.isCancelled { break }
                    damagedSends[photo.dir, default: 0] += 1
                    if damagedSends[photo.dir, default: 0] > Self.resends {
                        park(photo, as: .damaged, reason: why)
                        lastError = "Photograph \(photo.index) arrives damaged; it stays on the phone."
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
                    if photo.runID == currentRunID { rejected += 1 }
                    lastError = "Photograph \(photo.index) rejected. \(err.localizedDescription)"
                    var why = err.localizedDescription
                    if case .http(_, let detail) = err { why = detail }
                    park(photo, as: .rejected, reason: why)
                } catch let err as StudioError where err.isAuth {
                    pairingLost = true
                    lastError = "The Studio no longer accepts this phone. Pair again."
                    break
                } catch {
                    if Task.isCancelled { break }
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
                        && rec.runID != currentRunID
                })
            else { break }
            let asked = retries
            do {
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
            } catch {
                if Task.isCancelled { break }
                lastError = "\(error.localizedDescription) Retrying in \(Int(delay)) s."
                try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
                delay = min(delay * 2, 30)
            }
        }
        if generation == mine { task = nil }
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
        records[r.runID] = nil
        try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: r.runID))
        counts()
        onRunEnded?(r)
    }
}
