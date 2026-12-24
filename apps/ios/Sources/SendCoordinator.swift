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
}

/// The system's background uploader, or a stand-in for it in tests.
@MainActor
protocol UploadTransport: AnyObject {
    var onComplete: ((TransportTask, TransportResult) -> Void)? { get set }
    /// The task whose bytes are leaving now.
    var onSending: ((TransportTask) -> Void)? { get set }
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
            keepAwake: { UIApplication.shared.isIdleTimerDisabled = $0 },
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

    private let store: SendStore
    private let transport: UploadTransport
    private let client: () -> StudioClient?
    private let host: SendHost
    private let policy: RetryPolicy
    private let window: PreparationWindow
    /// The waits before each further try of the finish, and before each look at the running import.
    private let delays: [TimeInterval]
    private let checks: [TimeInterval]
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
         checks: [TimeInterval] = Array(repeating: 1, count: 60), now: Date = Date()) {
        self.store = store
        self.transport = transport
        self.client = client
        self.host = host ?? SendHost()
        self.policy = policy
        self.window = window
        self.delays = delays
        self.checks = checks
        record = store.load()
        if record?.isStale(at: now) == true { record = nil; store.retire() }
        try? FileManager.default.removeItem(at: PickScratch.folder)
        transport.onComplete = { [weak self] task, result in self?.completed(task, result) }
        transport.onSending = { [weak self] task in
            guard let self, task.sendID == record?.id, active != task.index else { return }
            active = task.index
        }
        work = Task { await recover() }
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
        record = SendRecord(
            id: UUID().uuidString, projectID: projectID, projectName: projectName, uploadID: uploadID,
            createdAt: now, updatedAt: now,
            items: picked.enumerated().map { offset, source in
                SendItem(index: offset + 1, name: source.label, bytes: looked[offset].declared?.bytes,
                         bookmark: looked[offset].bookmark, libraryID: source.libraryID, offered: source.offered)
            })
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
        kick()
    }

    /// The result has been seen: forget the send.
    func acknowledge() {
        guard record?.isDone == true else { return }
        discard()
    }

    /// Forgets the send whatever its state, as when the phone is unpaired.
    func discard() {
        if let record { transport.cancel(sendID: record.id) }
        counting?.cancel()
        counting = nil
        record = nil
        sources = [:]
        store.retire()
    }

    /// The app is in front again, or the system woke it: prepare more, and ask again for what was not answered.
    func resume() {
        // A pause is not part of the rate.
        update { $0.recent = [] }
        kick()
    }

    /// Returns when nothing more can be done until a task answers.
    func settle() async {
        await settleWork()
        await counting?.value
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
        let tasks = await transport.tasks()
        if var current = record {
            let leftover = current.relaunched(tasks: tasks, bodies: store.bodyIndices(sendID: current.id))
            record = current
            save()
            transport.cancel(leftover)
        } else {
            transport.cancel(tasks)
        }
        store.sweep(keeping: record)
        recovered = true
        await step()
    }

    private func kick() {
        let previous = work
        work = Task {
            await previous?.value
            await step()
        }
    }

    private func completed(_ task: TransportTask, _ result: TransportResult) {
        guard var current = record, current.completed(task, result, policy: policy, now: Date()),
              let item = current.item(task.index) else { return }
        record = current
        save()
        if current.stopped != nil || current.isDone {
            transport.cancel(sendID: current.id)
            store.sweep(keeping: current)
        } else if item.state.isFinal {
            // A late success leaves the later handover of the same file to be called off.
            if task.serial != item.serial {
                transport.cancel([TransportTask(id: -1, sendID: current.id, index: task.index, serial: item.serial)])
            }
            try? FileManager.default.removeItem(at: store.body(sendID: current.id, index: task.index))
        }
        // At once, so that a retry does not wait behind a file being prepared.
        handOver()
        kick()
    }

    private func handOver(soon: Bool = false) {
        guard recovered, var current = record, !current.isDone, let client = client() else { return }
        let url = client.base.appendingPathComponent(
            "projects/\(current.projectID)/uploads/\(current.uploadID)/files")
        var handed = false
        for item in current.items where item.state == .prepared {
            guard let boundary = item.boundary, let serial = current.handingOver(item.index) else { continue }
            let task = transport.start(UploadJob(
                url: url, token: client.token, contentType: UploadBody.contentType(boundary: boundary),
                body: store.body(sendID: current.id, index: item.index), earliest: item.notBefore,
                sendID: current.id, index: item.index, serial: serial))
            current.started(item.index, task: task)
            handed = true
        }
        guard handed else { return }
        record = current
        save(soon: soon)
    }

    private func step() async {
        guard recovered, record?.isDone == false else { return countIfDue() }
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
        while let current = record, !current.isDone, let next = current.items.first(where: { $0.state == .waiting }) {
            let estimate = current.items.compactMap(\.bytes).max().map(Int64.init)
            let ready = window.count(next: [next.bytes.map(Int64.init)], estimate: estimate, held: current.heldBytes,
                                     heldCount: current.held, free: host.freeBytes())
            if ready == 0 {
                if current.held == 0 {
                    update { $0.stop("Not enough free space on this phone to prepare a photograph.") }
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
            let body = store.body(sendID: current.id, index: next.index)
            let picture = store.thumbnail(sendID: current.id, index: next.index)
            do {
                let made = try await Self.write(source, index: next.index, to: body, picture: picture)
                guard record?.id == current.id, record?.item(next.index)?.state == .waiting else {
                    try? FileManager.default.removeItem(at: body)
                    continue
                }
                update(soon: true) {
                    $0.prepared(next.index, name: made.name, bytes: made.bytes, bodyBytes: made.bodyBytes,
                                sha256: made.sha256, boundary: made.boundary, rawLost: made.rawLost)
                }
                handOver(soon: true)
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
    }

    nonisolated private static func write(_ source: PhotoSource, index: Int, to body: URL,
                                          picture: URL) async throws -> Made {
        let file = try await source.open()
        defer { file.release() }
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
            Thumbnail.write(of: file.url, to: picture)
            return Made(name: file.filename, bytes: bytes, bodyBytes: bodyBytes, sha256: sha256, boundary: boundary,
                        rawLost: file.rawLost)
        }.value
    }

    // MARK: The finish

    /// Finishes the upload when every file is accounted for. True when the Studio asks for files again.
    private func close() async -> Bool {
        guard let current = record, case .finish(let partial) = current.closing, let client = client() else {
            return false
        }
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
                outcome = .finished(finished)
            case .missing(let indices):
                let inMemory = Set(sources.keys)
                update { $0.studioLacks(indices) { inMemory.contains($0.index) || $0.bookmark != nil } }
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
        guard counting == nil, let current = record, current.imported == .pending, host.isInFront(),
              case .finished(let finished) = current.outcome, let client = client() else { return }
        let wanted = Set((finished.runs ?? []).map(\.runId))
        guard !wanted.isEmpty else { return }
        counting = Task {
            let imported = await count(wanted, of: current.projectID, with: client)
            guard !Task.isCancelled, record?.id == current.id else { return }
            update { $0.imported = imported }
            counting = nil
        }
    }

    /// Waits for the import's runs to end and reports their counts.
    private func count(_ wanted: Set<String>, of projectID: String, with client: StudioClient) async
        -> UploadReport.Import {
        for wait in checks {
            try? await Task.sleep(nanoseconds: UInt64(wait * 1e9))
            if Task.isCancelled { break }
            let runs: [ImportRun]
            do {
                runs = try await client.importRuns(projectID: projectID)
            } catch StudioError.http(404, _) {
                break
            } catch {
                continue
            }
            let ours = runs.filter { wanted.contains($0.runId) }
            guard ours.count == wanted.count,
                  ours.allSatisfy({ $0.endedAt != nil && $0.import?.stored != nil }) else { continue }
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
        }
        return .unconfirmed
    }
}
