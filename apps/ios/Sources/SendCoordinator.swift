import CryptoKit
import Foundation
import UIKit

/// One file to hand to the uploader.
struct UploadJob: Equatable {
    let url: URL
    let token: String?
    let contentType: String
    let body: URL
    let earliest: Date?
    let sendID: String
    let index: Int
    let serial: Int
    var network = NetworkRule.wifiOnly
}

/// The system's background uploader, or a stand-in for it in tests.
@MainActor
protocol UploadTransport: AnyObject {
    var onComplete: ((TransportTask, TransportResult) -> Void)? { get set }
    /// The task whose bytes are leaving now, and how many of its body have left.
    var onSending: ((TransportTask, Int64) -> Void)? { get set }
    /// Hands the job over and gives the task's identifier.
    func start(_ job: UploadJob) -> Int
    func tasks() async -> [TransportTask]
    func cancel(_ tasks: [TransportTask])
    func cancel(sendID: String)
}

/// What the coordinator asks of the app it runs in.
@MainActor
struct SendHost {
    /// False while the app is not in front: a file that cannot be read then may only be out of reach for now.
    var isInFront: () -> Bool = { true }
    var freeBytes: () -> Int64 = { Prefs.freeBytes() }
    /// Keeps the screen on while files are prepared.
    var keepAwake: (Bool) -> Void = { _ in }
    /// Asks for time behind the front; the closure returned gives it back.
    var borrowTime: () -> () -> Void = { {} }

    static var application: SendHost {
        SendHost(
            isInFront: { UIApplication.shared.applicationState != .background },
            keepAwake: { Awake.shared.set("send", $0) },
            borrowTime: {
                var borrowed = UIBackgroundTaskIdentifier.invalid
                let giveBack = {
                    guard borrowed != .invalid else { return }
                    UIApplication.shared.endBackgroundTask(borrowed)
                    borrowed = .invalid
                }
                borrowed = UIApplication.shared.beginBackgroundTask(withName: "Preparing photographs") { giveBack() }
                return giveBack
            })
    }
}

/// Sends picked photographs to a project, one send at a time: prepares bodies ahead while the app can, hands
/// them to the background uploader, and finishes the upload once every file is accounted for. Every step is in
/// the record on disk, so a relaunch carries on from it.
@MainActor
final class SendCoordinator: ObservableObject {
    @Published private(set) var record: SendRecord?
    /// Between Send and the Studio's answer that the upload is open.
    @Published private(set) var starting = false
    /// The place in the batch of the file the uploader last said it is sending.
    @Published private var active: Int?
    /// Bytes of the active video that have left.
    @Published private(set) var flowing: Int64 = 0

    private let store: SendStore
    private let transport: UploadTransport
    private let client: () -> StudioClient?
    private let host: SendHost
    private let policy: RetryPolicy
    private let window: PreparationWindow
    private let network: NetworkWatch
    private let defaults: UserDefaults
    /// The waits before each further try of the finish, and before each look at the running import.
    private let delays: [TimeInterval]
    private let checks: [TimeInterval]
    /// The waits between looks at a run that is taking frames; past them it is looked at again in front.
    private let frameChecks: [TimeInterval]
    /// The waits while the Studio does not answer, as across its restart; they use up none of the looks.
    private let outages: [TimeInterval]
    private var checking: Task<Void, Never>?
    /// What was picked, for as long as this process lives.
    private var sources: [Int: PhotoSource] = [:]
    private var recovered = false
    private var unsaved = false
    private var savedAt = Date.distantPast
    private var work: Task<Void, Never>?
    private var counting: Task<Void, Never>?

    init(store: SendStore, transport: UploadTransport, client: @escaping () -> StudioClient?,
         host: SendHost? = nil, policy: RetryPolicy = RetryPolicy(),
         window: PreparationWindow = PreparationWindow(), delays: [TimeInterval] = [1, 3, 9],
         checks: [TimeInterval] = Array(repeating: 1, count: 60),
         frameChecks: [TimeInterval] = Array(repeating: 3, count: 2400),
         outages: [TimeInterval] = Array(repeating: 5, count: 1440), now: Date = Date(),
         network: NetworkWatch? = nil, defaults: UserDefaults = .standard) {
        self.store = store
        self.transport = transport
        self.client = client
        self.host = host ?? SendHost()
        self.policy = policy
        self.window = window
        self.network = network ?? NetworkWatch()
        self.defaults = defaults
        self.delays = delays
        self.checks = checks
        self.frameChecks = frameChecks
        self.outages = outages
        record = store.load()
        if record?.isStale(at: now) == true { record = nil; store.retire() }
        try? FileManager.default.removeItem(at: PickScratch.folder)
        transport.onComplete = { [weak self] task, result in self?.completed(task, result) }
        transport.onSending = { [weak self] task, sent in
            guard let self, task.sendID == record?.id else { return }
            if active != task.index {
                active = task.index
                flowing = sent
            } else if record?.isVideo == true, abs(sent - flowing) >= 1 << 20 {
                flowing = sent
            }
        }
        self.network.onChange { [weak self] in self?.objectWillChange.send() }
        work = Task { await recover() }
    }

    // MARK: Mobile data

    private var rule: NetworkRule { NetworkRule.of(batchAllowed: record?.mobile == true, defaults: defaults) }

    /// What of this send waits for another network; nil when nothing does.
    var mobileWait: MobileWait? {
        guard let record, !record.isDone, record.full == nil, let why = rule.waits(on: network.path)
        else { return nil }
        return record.waiting(why)
    }

    /// The send's line on the projects and project screens.
    var state: SendState? {
        guard var state = record?.state else { return nil }
        if let wait = mobileWait { state.line += " · " + wait.why.inLine }
        return state
    }

    /// The person's tap: this send, and no other, goes over the network there is.
    func sendNowOverMobile() {
        update { $0.mobile = true }
        rehand()
    }

    /// The setting was changed. Turning it off takes back this send's permission too.
    func mobileSettingChanged() {
        if !defaults.bool(forKey: Prefs.mobileDataKey) { update { $0.mobile = nil } }
        rehand()
    }

    /// What is on its way was made under another rule: it is cancelled and handed over again.
    private func rehand() {
        guard var current = record, !current.isDone else { return }
        let gone = current.takeBack()
        record = current
        save()
        transport.cancel(gone)
        handOver()
        kick()
    }

    var isSending: Bool { starting || record.map { !$0.isDone } ?? false }

    /// The place in the batch going now: as the uploader says, else the first it holds.
    var sendingIndex: Int? {
        guard let record, !record.isDone else { return nil }
        let going = { (item: SendItem) in if case .uploading = item.state { return true }; return false }
        if let active, let item = record.item(active), going(item) { return active }
        return record.items.first(where: going)?.index
    }

    func thumbnail(_ index: Int) -> URL { store.thumbnail(sendID: record?.id ?? "", index: index) }

    /// Bytes of the video going now that have left; 0 when none is going.
    var bytesFlowing: Int64 {
        guard let record, record.isVideo, let index = sendingIndex, active == index else { return 0 }
        return min(flowing, Int64(record.item(index)?.bytes ?? 0))
    }

    /// The copies of videos the Studio has not yet confirmed, of sends that are over.
    var keptVideos: (count: Int, bytes: Int64) {
        let kept = store.copies().filter { !isSendingCopy($0) }
        return (kept.count, kept.reduce(0) { $0 + store.bytes(of: $1) })
    }

    /// The photographs' bodies still here for a finish to confirm.
    private var kept: [KeptBody] {
        guard let record, !record.isDone, !record.isVideo else { return [] }
        let onDisk = store.bodyIndices(sendID: record.id)
        return record.items.compactMap { item in
            guard case .sent = item.state, onDisk.contains(item.index) else { return nil }
            return KeptBody(index: item.index, bytes: Int64(item.bodyBytes ?? 0),
                            rereadable: sources[item.index] != nil || item.bookmark != nil)
        }
    }

    var keptBodies: (count: Int, bytes: Int64) {
        let kept = self.kept
        return (kept.count, kept.reduce(0) { $0 + $1.bytes })
    }

    /// A full phone lets kept bodies go so that the send can go on. Gives the bytes freed.
    private func makeRoom(for bytes: Int64) -> Int64 {
        guard let record else { return 0 }
        let kept = self.kept
        let gone = KeptBody.toDrop(kept, free: host.freeBytes(), need: bytes + window.margin)
        for index in gone { try? FileManager.default.removeItem(at: store.body(sendID: record.id, index: index)) }
        return kept.filter { gone.contains($0.index) }.reduce(0) { $0 + $1.bytes }
    }

    /// The person's tap: this phone's unfinished uploads are removed from the Studio, and the send goes on.
    func clearUnfinished() async {
        guard let current = record, !current.isDone, let full = current.full, let client = client() else { return }
        for upload in full.uploads where upload.uploadId != current.uploadID {
            do {
                try await client.deleteUpload(projectID: upload.projectId, uploadID: upload.uploadId)
            } catch let error as StudioError where error.isNotFound {
                continue
            } catch {
                guard record?.id == current.id else { return }
                update { $0.problem = "They were not cleared. " + UploadReport.words(for: error) }
                return
            }
        }
        guard record?.id == current.id else { return }
        update { $0.full = nil; $0.problem = nil }
        kick()
    }

    func keptVideos(projectID: String) -> (count: Int, bytes: Int64) {
        let kept = store.copies().filter { $0.projectID == projectID && !isSendingCopy($0) }
        return (kept.count, kept.reduce(0) { $0 + store.bytes(of: $1) })
    }

    func deleteKeptVideos() {
        store.removeCopies { !isSendingCopy($0) }
    }

    private func isSendingCopy(_ copy: VideoCopy) -> Bool {
        record.map { !$0.isDone && $0.id == copy.sendID } ?? false
    }

    // MARK: What the person does

    /// Opens the upload at the Studio and begins. Returns why it did not start.
    func send(_ picked: [PhotoSource], to projectID: String, named projectName: String, device: String,
              workflow: String?) async -> String? {
        guard !isSending else {
            return "Photographs are still being sent to \(record?.projectName ?? "a project"). Cancel that send first."
        }
        guard !picked.isEmpty else { return nil }
        guard let client = client() else { return "This phone is not paired with a Studio." }
        starting = true
        defer { starting = false }
        await work?.value
        let looked = await Task.detached(priority: .userInitiated) {
            picked.map { (declared: $0.declared?(), bookmark: $0.bookmark?()) }
        }.value
        // Every file, or none: the Files ones are known before they are opened, the library's are not.
        let declared = looked.enumerated().compactMap { offset, look in
            look.declared.map { DeclaredFile(index: offset + 1, name: $0.name, bytes: $0.bytes) }
        }
        let uploadID: String
        do {
            uploadID = try await client.startUpload(
                projectID: projectID, device: device, count: picked.count,
                items: declared.count == picked.count ? declared : [], workflow: workflow)
        } catch {
            return UploadReport.words(for: error)
        }
        discard()
        sources = Dictionary(uniqueKeysWithValues: picked.enumerated().map { ($0 + 1, $1) })
        let now = Date()
        var made = SendRecord(
            id: UUID().uuidString, projectID: projectID, projectName: projectName, uploadID: uploadID,
            createdAt: now, updatedAt: now,
            items: picked.enumerated().map { offset, source in
                SendItem(index: offset + 1, name: source.label, bytes: looked[offset].declared?.bytes,
                         bookmark: looked[offset].bookmark, libraryID: source.libraryID, offered: source.offered,
                         video: source.video ? true : nil)
            })
        made.owner = client.token.map(Self.hash)
        made.studio = StudioIdentity.of(pin: Keychain.load(Keychain.pinAccount), address: client.base.host ?? "")
        record = made
        if let record { store.keepBookmarks(of: record) }
        save()
        kick()
        return nil
    }

    /// Cancels the tasks and finishes the upload with what arrived.
    func cancel() {
        guard var current = record, !current.isDone else { return }
        current.cancel()
        record = current
        save()
        transport.cancel(sendID: current.id)
        store.sweep(keeping: current)
        store.removeCopies { copy in
            guard copy.sendID == current.id else { return false }
            if case .sent = current.item(copy.index)?.state { return false }
            return true
        }
        kick()
    }

    /// The result has been seen: forget the send.
    func acknowledge() {
        guard let record, record.isDone, !record.awaitingFrames else { return }
        discard()
    }

    /// Forgets the send whatever its state, as when the phone is unpaired.
    func discard() {
        if let record { transport.cancel(sendID: record.id) }
        counting?.cancel()
        counting = nil
        active = nil
        flowing = 0
        record = nil
        sources = [:]
        store.retire()
    }

    /// The app is in front again, or the system woke it: prepare more, and ask again for what was not answered.
    func resume() {
        // A pause is not part of the rate.
        update { $0.recent = [] }
        kick()
        lookForFrames()
    }

    /// Returns when nothing more can be done until a task answers.
    func settle() async {
        await settleWork()
        await counting?.value
        await checking?.value
    }

    /// As `settle`, without waiting for the import to be counted: what there is time for on a wake.
    func prepareAndClose() async {
        kick()
        await settleWork()
    }

    private func settleWork() async {
        while let current = work {
            await current.value
            if current == work { break }
        }
    }

    // MARK: The work

    /// `soon` for the steps of preparing, which come fast: written at most twice a second, and at its end.
    /// What such a step loses with the app is prepared or sent again.
    private func save(soon: Bool = false) {
        guard record != nil else { return }
        record?.updatedAt = Date()
        unsaved = soon && Date().timeIntervalSince(savedAt) < 0.5
        guard !unsaved, let record else { return }
        store.save(record)
        savedAt = Date()
    }

    private func update(soon: Bool = false, _ edit: (inout SendRecord) -> Void) {
        guard var current = record else { return }
        edit(&current)
        record = current
        save(soon: soon)
    }

    private func recover() async {
        var tasks = await transport.tasks()
        // A task made for another network than now allowed, as by a build from before the setting, is
        // cancelled: its file is handed over again from the body kept.
        let stale = tasks.filter { task in task.network.map { $0 != rule } ?? false }
        transport.cancel(stale)
        tasks.removeAll { stale.contains($0) }
        if var current = record {
            for task in stale where task.sendID == current.id { current.outdated(task) }
            let leftover = current.relaunched(tasks: tasks, bodies: store.bodyIndices(sendID: current.id))
            record = current
            save()
            transport.cancel(leftover)
        } else {
            transport.cancel(tasks)
        }
        store.sweep(keeping: record)
        store.sweepCopies()
        recovered = true
        await step()
        lookForFrames()
    }

    private func kick() {
        let previous = work
        work = Task {
            await previous?.value
            await step()
        }
    }

    private func completed(_ task: TransportTask, _ result: TransportResult) {
        if case .answer(507, let data) = result, var current = record, !current.isDone, current.id == task.sendID,
           let full = StudioFull.from(data, current: current.uploadID) {
            current.wait(for: full)
            record = current
            save()
            transport.cancel(sendID: current.id)
            return
        }
        guard var current = record, current.completed(task, result, policy: policy, now: Date()),
              let item = current.item(task.index) else { return }
        record = current
        save()
        if item.video == true, case .sent = item.state, case .answer(_, let data) = result,
           let ack = StudioClient.ack(data), ack.status != "unverified", ack.sha256 == item.sha256 {
            var copies = store.copies()
            if let at = copies.firstIndex(where: { $0.sendID == current.id && $0.index == item.index }) {
                copies[at].verified = true
                store.save(copies: copies)
            }
        }
        if current.stopped != nil || current.closing != .wait {
            transport.cancel(sendID: current.id)
            store.sweep(keeping: current)
        } else if item.state.isFinal {
            var confirmable = false
            if case .sent = item.state { confirmable = true }
            // A late success leaves the later handover of the same file to be called off.
            if task.serial != item.serial {
                transport.cancel([TransportTask(id: -1, sendID: current.id, index: task.index, serial: item.serial)])
            }
            if !confirmable { try? FileManager.default.removeItem(at: store.body(sendID: current.id, index: task.index)) }
        }
        // At once, so that a retry does not wait behind a file being prepared.
        handOver()
        kick()
    }

    private func handOver(soon: Bool = false) {
        guard recovered, !StudioStanding.shared.blocks, var current = record, !current.isDone, current.full == nil,
              let client = client() else { return }
        if disown(current, client) { return }
        let url = client.base.appendingPathComponent(
            "projects/\(current.projectID)/uploads/\(current.uploadID)/\(current.isVideo ? "videos" : "files")")
        var handed = false
        for item in current.items where item.state == .prepared {
            guard let boundary = item.boundary, let serial = current.handingOver(item.index) else { continue }
            let task = transport.start(UploadJob(
                url: url, token: client.token, contentType: UploadBody.contentType(boundary: boundary),
                body: store.body(sendID: current.id, index: item.index, video: current.isVideo), earliest: item.notBefore,
                sendID: current.id, index: item.index, serial: serial, network: rule))
            current.started(item.index, task: task)
            handed = true
        }
        guard handed else { return }
        record = current
        save(soon: soon)
    }

    nonisolated private static func hash(_ token: String) -> String {
        SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Paired again since the upload was opened: the Studio answers the new token 404 for it, so the send
    /// ends here and says why.
    private func disown(_ current: SendRecord, _ client: StudioClient) -> Bool {
        guard let owner = current.owner, let token = client.token, owner != Self.hash(token) else { return false }
        transport.cancel(sendID: current.id)
        update {
            $0.stop("This phone was paired again during this send, and the upload belongs to the old pairing. "
                + "Send again.")
            $0.outcome = .closeFailed("")
        }
        sources = [:]
        store.sweep(keeping: nil)
        return true
    }

    private func step() async {
        guard recovered, record?.isDone == false else { return countIfDue() }
        guard !StudioStanding.shared.blocks else { return }
        repeat {
            handOver()
            await prepare()
        } while await close()
        countIfDue()
    }

    private func prepare() async {
        var giveBack: (() -> Void)?
        defer {
            if unsaved { save() }
            if let giveBack {
                host.keepAwake(false)
                giveBack()
            }
        }
        while let current = record, !current.isDone, current.full == nil, let next = current.items.first(where: { $0.state == .waiting }) {
            let estimate = current.items.compactMap(\.bytes).max().map(Int64.init)
            let freed = makeRoom(for: next.bytes.map(Int64.init) ?? estimate ?? window.assumed)
            let ready = window.count(next: [next.bytes.map(Int64.init)], estimate: estimate, held: current.heldBytes,
                                     heldCount: current.held, free: host.freeBytes() + min(freed, Int64.max / 2))
            if ready == 0 {
                if current.held == 0 {
                    let noun = current.isVideo ? "video" : "photograph"
                    update { $0.stop("Not enough free space on this phone to prepare a \(noun).") }
                }
                return
            }
            guard let source = sources[next.index] ?? next.bookmark.map(PhotoSource.bookmarked) else {
                update { $0.lostSource(next.index) }
                continue
            }
            if giveBack == nil {
                giveBack = host.borrowTime()
                if host.isInFront() { host.keepAwake(true) }
            }
            store.prepare()
            let video = next.video == true
            let body = store.body(sendID: current.id, index: next.index, video: video)
            let picture = store.thumbnail(sendID: current.id, index: next.index)
            do {
                let made = try await Self.write(source, index: next.index, to: body, picture: picture,
                                                video: video, free: host.freeBytes())
                guard record?.id == current.id, record?.item(next.index)?.state == .waiting else {
                    try? FileManager.default.removeItem(at: body)
                    continue
                }
                // Listed before the record says it is prepared: an unlisted body is swept at launch.
                if video {
                    var copies = store.copies().filter { $0.sendID != current.id || $0.index != next.index }
                    copies.append(VideoCopy(sendID: current.id, index: next.index, projectID: current.projectID,
                                            name: made.name, sha256: made.sha256))
                    store.save(copies: copies)
                }
                update(soon: !video) {
                    $0.prepared(next.index, name: made.name, bytes: made.bytes, bodyBytes: made.bodyBytes,
                                sha256: made.sha256, boundary: made.boundary, rawLost: made.rawLost,
                                duration: made.duration)
                }
                handOver(soon: true)
            } catch let short as VideoRoom.Short {
                guard record?.id == current.id else { return }
                update { $0.leftOut(next.index, .noRoom, problem: short.localizedDescription) }
            } catch is VideoRoom.TooLarge {
                guard record?.id == current.id else { return }
                update { $0.leftOut(next.index, .refused("over 8 GB"), problem: "\(source.label) is over 8 GB.") }
            } catch {
                guard record?.id == current.id else { return }
                // Behind the front it stays waiting and is tried again when the app is in front.
                guard host.isInFront() else { return }
                // The reason is said: on a phone there is nowhere else to read it.
                let why = (error as? PickedName.Unreadable).map { " (\($0.localizedDescription))" } ?? ""
                update { $0.unreadable(next.index, why: "\(source.label) could not be read\(why).") }
            }
        }
    }

    private struct Made: Sendable {
        let name: String
        let bytes: Int
        let bodyBytes: Int
        let sha256: String
        let boundary: String
        let rawLost: RawLost?
        let duration: Double?
    }

    nonisolated private static func write(_ source: PhotoSource, index: Int, to body: URL, picture: URL,
                                          video: Bool, free: Int64) async throws -> Made {
        let file = try await source.open()
        defer { file.release() }
        var duration: Double?
        if video {
            let size = Int64((try? file.url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
            if size > VideoFile.largest { throw VideoRoom.TooLarge() }
            if !VideoRoom.fits(bytes: size, free: free) { throw VideoRoom.Short(bytes: size) }
            duration = await VideoFile.seconds(of: file.url)
            await VideoFile.picture(of: file.url, to: picture)
        }
        let seconds = duration
        let boundary = "recce-" + UUID().uuidString
        let part = body.appendingPathExtension("part")
        return try await Task.detached(priority: .userInitiated) {
            defer { try? FileManager.default.removeItem(at: part) }
            let sha256 = try UploadBody.write(source: file.url, filename: file.filename, index: index,
                                              boundary: boundary, to: part)
            let bodyBytes = try part.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
            let bytes = try file.url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? bodyBytes
            try? FileManager.default.removeItem(at: body)
            try FileManager.default.moveItem(at: part, to: body)
            if !video { Thumbnail.write(of: file.url, to: picture) }
            return Made(name: file.filename, bytes: bytes, bodyBytes: bodyBytes, sha256: sha256, boundary: boundary,
                        rawLost: file.rawLost, duration: seconds)
        }.value
    }

    // MARK: The finish

    /// Finishes the upload when every file is accounted for. True when the Studio asks for files again.
    private func close() async -> Bool {
        guard let current = record, case .finish(let partial) = current.closing, let client = client(),
              !disown(current, client) else { return false }
        let giveBack = host.borrowTime()
        defer { giveBack() }
        let outcome: SendOutcome
        do {
            let reply = try await retrying {
                try await client.finishUpload(projectID: current.projectID, runID: current.uploadID, partial: partial)
            }
            guard record?.id == current.id, record?.isDone == false else { return false }
            switch reply {
            case .finished(let finished):
                if current.isVideo { note(finished, of: current.id) }
                outcome = .finished(finished)
            case .missing(let indices):
                let inMemory = Set(sources.keys)
                let onDisk = store.bodyIndices(sendID: current.id)
                update {
                    $0.studioLacks(indices, hasBody: { onDisk.contains($0.index) }) {
                        inMemory.contains($0.index) || $0.bookmark != nil
                    }
                }
                // A 409 that names nothing of ours cannot be answered by sending.
                if record?.closing == .finish(partial: false) {
                    update { $0.outcome = .closeFailed("It still waits for photographs.") }
                    return false
                }
                return true
            }
        } catch {
            guard record?.id == current.id, record?.isDone == false else { return false }
            let studio = error as? StudioError ?? .transport(error.localizedDescription)
            if studio.isNotFound {
                outcome = .gone
            } else if case .http(422, _) = studio, current.sent == 0 {
                outcome = .nothing
            } else if studio.isPermanent || studio.isAuth || record?.cancelled == true {
                outcome = .closeFailed(UploadReport.words(for: studio))
            } else {
                // Left open: asked again the next time the app is in front.
                update { $0.problem = "The Studio has not closed the upload. " + UploadReport.words(for: studio) }
                return false
            }
        }
        update { $0.outcome = outcome }
        sources = [:]
        store.sweep(keeping: nil)
        return false
    }

    /// Up to three more tries for what can pass: a lost connection or a busy Studio.
    private func retrying<T>(_ work: () async throws -> T) async throws -> T {
        var waits = delays[...]
        while true {
            do { return try await work() } catch let error as StudioError {
                if error.isPermanent || error.isAuth || record?.cancelled == true { throw error }
                guard let wait = waits.popFirst() else { throw error }
                try await Task.sleep(nanoseconds: UInt64(wait * 1e9))
            }
        }
    }

    // MARK: The import

    private func countIfDue() {
        // Unconfirmed is asked again: the Studio may only have been away.
        guard counting == nil, let current = record,
              current.imported == .pending || current.imported == .unconfirmed, host.isInFront(),
              case .finished(let finished) = current.outcome, let client = client() else { return }
        let wanted = Set((finished.runs ?? []).map(\.runId))
        guard !wanted.isEmpty else { return }
        counting = Task {
            let imported = current.isVideo
                ? await frames(wanted, of: current.projectID, with: client)
                : await count(wanted, of: current.projectID, with: client)
            guard !Task.isCancelled, record?.id == current.id else { return }
            update { $0.imported = imported }
            counting = nil
        }
    }

    /// Looks at the project's runs until `read` makes something of them. Nil when the looks, or the waits for
    /// a Studio that does not answer, run out.
    private func watch(_ projectID: String, with client: StudioClient, every looks: [TimeInterval],
                       while wanted: () -> Bool = { true },
                       read: ([ImportRun]) -> UploadReport.Import?) async -> UploadReport.Import? {
        var looks = looks[...], outages = outages[...]
        var wait = looks.popFirst()
        while let now = wait {
            try? await Task.sleep(nanoseconds: UInt64(now * 1e9))
            if Task.isCancelled || !wanted() { break }
            do {
                if let found = read(try await client.importRuns(projectID: projectID)) { return found }
                wait = looks.popFirst()
            } catch StudioError.http(404, _) {
                return .unconfirmed
            } catch let error as StudioError where error.isAuth {
                break
            } catch {
                wait = outages.popFirst()
            }
        }
        return nil
    }

    /// Waits for the import's runs to end and reports their counts.
    private func count(_ wanted: Set<String>, of projectID: String, with client: StudioClient) async
        -> UploadReport.Import {
        await watch(projectID, with: client, every: checks) { runs in
            let ours = runs.filter { wanted.contains($0.runId) }
            guard ours.count == wanted.count,
                  ours.allSatisfy({ $0.endedAt != nil && $0.import?.stored != nil }) else { return nil }
            var total = UploadReport.Imported()
            for counts in ours.compactMap(\.import) {
                total.stored += counts.stored ?? 0
                total.duplicates += counts.duplicates ?? 0
                total.unreadable += counts.unreadable ?? 0
                total.failed += counts.failed ?? 0
                total.unreadableNames += counts.unreadableNames ?? []
                total.failedNames += counts.failedNames ?? []
            }
            return .counted(total)
        } ?? .unconfirmed
    }

    // MARK: Videos

    /// Two videos of one name both wait for both runs: the finish does not say which is which.
    private func note(_ finished: UploadFinished, of sendID: String) {
        // One the finish did not take gets no run, even where another video of its name has one.
        let refused = Set((finished.items ?? []).filter { !["verified", "duplicate"].contains($0.status) }
            .compactMap(\.index))
        var copies = store.copies()
        for at in copies.indices where copies[at].sendID == sendID {
            copies[at].runIDs = refused.contains(copies[at].index)
                ? [] : (finished.runs ?? []).filter { $0.video == copies[at].name }.map(\.runId)
        }
        store.save(copies: copies)
    }

    /// The states of a run that has its frames, `done_short` for a file that breaks off before its end.
    private static let taken: Set<String> = ["done", "done_short"]

    /// Removes the copies whose frames the Studio has stored.
    private func drop(confirmedBy runs: [ImportRun], of projectID: String) {
        let done = Set(runs.filter { Self.taken.contains($0.import?.video?.state ?? "") }.map(\.runId))
        store.removeCopies { copy in
            copy.projectID == projectID && copy.verified && !copy.runIDs.isEmpty && copy.runIDs.allSatisfy(done.contains)
        }
    }

    /// Asks after the copies of earlier sends.
    private func lookForFrames() {
        guard checking == nil, host.isInFront(), let client = client() else { return }
        let projects = Set(store.copies().filter { !$0.runIDs.isEmpty && $0.verified }.map(\.projectID))
        guard !projects.isEmpty else { return }
        checking = Task {
            for projectID in projects {
                if let runs = try? await client.importRuns(projectID: projectID) {
                    drop(confirmedBy: runs, of: projectID)
                }
            }
            checking = nil
        }
    }

    /// Follows the videos' runs until the Studio is through with each; `pending` when it still is not.
    private func frames(_ wanted: Set<String>, of projectID: String, with client: StudioClient) async
        -> UploadReport.Import {
        await watch(projectID, with: client, every: frameChecks, while: host.isInFront) { runs in
            drop(confirmedBy: runs, of: projectID)
            let videos = runs.filter { wanted.contains($0.runId) }.compactMap(\.import?.video)
            let ended = Self.taken.union(["refused", "failed", "cancelled"])
            guard videos.count == wanted.count, videos.allSatisfy({ ended.contains($0.state) }) else { return nil }
            let taken = videos.filter { Self.taken.contains($0.state) }
            return .frames(kept: taken.reduce(0) { $0 + ($1.kept ?? 0) }, videos: taken.count,
                           notes: videos.filter { $0.state != "done" }
                               .map { .init(name: $0.name, state: $0.state, reason: $0.reason) })
        } ?? .pending
    }
}
