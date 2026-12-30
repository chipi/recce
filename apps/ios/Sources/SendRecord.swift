import Foundation

/// One photograph of a send, as far as it got.
struct SendItem: Codable, Equatable {
    enum State: Codable, Equatable {
        case waiting
        /// Its multipart body is on disk.
        case prepared
        /// Handed to the system's uploader, under this task.
        case uploading(Int)
        /// The Studio's word for what it did with it.
        case sent(String)
        case refused(UploadReport.Why)
        case damaged
        case failed(UploadReport.Why)

        /// Nothing more happens to it.
        var isFinal: Bool {
            switch self {
            case .waiting, .prepared, .uploading: return false
            case .sent, .refused, .damaged, .failed: return true
            }
        }
    }

    /// Its place in the batch, from 1.
    let index: Int
    /// The picker's label until the file has been opened.
    var name: String
    var bytes: Int?
    var bodyBytes: Int?
    var sha256: String?
    var boundary: String?
    /// How a file from Files is found again after a relaunch.
    var bookmark: Data?
    /// A library photograph's identifier; reading it again would need Photos permission, which is not asked.
    var libraryID: String?
    /// The content types the picker offered, kept to diagnose a photograph that was not read as expected.
    var offered: [String]?
    var rawLost: RawLost?
    /// Nil for a photograph.
    var video: Bool?
    var duration: Double?
    var state = State.waiting
    /// Sends that failed and were counted against the retry limit.
    var attempts = 0
    /// Which handover to the uploader is the latest, so that a late answer to an earlier one is told apart.
    var serial = 0
    var notBefore: Date?

    var isHeld: Bool {
        switch state {
        case .prepared, .uploading: return true
        default: return false
        }
    }
}

/// A task the system's uploader knows about.
struct TransportTask: Equatable {
    let id: Int
    let sendID: String
    let index: Int
    let serial: Int
    /// What the system's task may travel over, where it says; not part of which task it is.
    var network: NetworkRule?

    static func == (a: TransportTask, b: TransportTask) -> Bool {
        (a.id, a.sendID, a.index, a.serial) == (b.id, b.sendID, b.index, b.serial)
    }

    /// Carried in the task's description, which the system keeps with the task.
    var label: String { "\(sendID)|\(index)|\(serial)" }

    init(id: Int, sendID: String, index: Int, serial: Int) {
        self.id = id
        self.sendID = sendID
        self.index = index
        self.serial = serial
    }

    init?(id: Int, label: String?) {
        let parts = (label ?? "").split(separator: "|").map(String.init)
        guard parts.count == 3, let index = Int(parts[1]), let serial = Int(parts[2]) else { return nil }
        self.init(id: id, sendID: parts[0], index: index, serial: serial)
    }
}

enum TransportResult: Equatable {
    case answer(Int, Data)
    case failed(StudioFailure)
    /// The system dropped the task (the app was swiped away, or background work was switched off).
    case interrupted
}

enum StudioFailure: Equatable {
    case unreachable(String)
    case pinMismatch

    var error: StudioError {
        switch self {
        case .unreachable(let why): return .transport(why)
        case .pinMismatch: return .pinMismatch
        }
    }
}

/// Tries for one file, and the waits between them.
struct RetryPolicy {
    var delays: [TimeInterval] = [10, 60, 300]
}

/// What one answer means for one file.
enum ItemOutcome: Equatable {
    case sent(String, bytes: Int64)
    case retry(after: TimeInterval)
    case refused(UploadReport.Why, problem: String)
    case damaged(problem: String)
    case failed(UploadReport.Why, problem: String)
    /// Nothing more is sent.
    case stop(String, problem: String)
    case gone

    static func of(_ result: TransportResult, name: String, attempts: Int, policy: RetryPolicy) -> ItemOutcome {
        let error: StudioError
        switch result {
        case .interrupted:
            return .retry(after: 0)
        case .answer(let status, let data) where (200..<300).contains(status):
            if let ack = StudioClient.ack(data) { return .sent(ack.status ?? "received", bytes: ack.bytes) }
            error = .transport("unexpected answer")
        case .answer(let status, let data):
            error = StudioClient.failure(status: status, data: data, damaged: ["hash_mismatch", "size_mismatch"])
        case .failed(let failure):
            error = failure.error
        }
        // The app is too old for the Studio: the file waits, however long that is.
        if case .http(426, _) = error { return .retry(after: 60) }
        var mismatched = false
        if case .mismatch = error { mismatched = true }
        var wrongKey = false
        if case .pinMismatch = error { wrongKey = true }
        let worthAnotherTry = mismatched || (!error.isPermanent && !error.isAuth && !wrongKey)
        if worthAnotherTry, attempts < policy.delays.count { return .retry(after: policy.delays[attempts]) }
        var problem = UploadReport.words(for: error)
        switch FileVerdict.of(error, name: name) {
        case .skip(.damaged):
            return .damaged(problem: problem)
        case .skip(let why):
            if case .http(_, let detail) = error, error.isPermanent {
                problem = "The Studio refused \(name): \(detail)"
            }
            if case .failed = why { return .failed(why, problem: problem) }
            return .refused(why, problem: problem)
        case .stop(let message):
            return .stop(message, problem: problem)
        case .gone:
            return .gone
        }
    }
}

/// How many bodies are kept ready on disk: what the system can go on sending while the app is away.
struct PreparationWindow {
    var cap: Int64 = 2_000_000_000
    /// Of the free space, counting what the ready bodies already take.
    var share: Int64 = 5
    /// Tasks held at once, whatever their size: the system's uploader is not built for thousands.
    var most = 500
    /// Left free when the only file is larger than the window.
    var margin: Int64 = 300_000_000
    /// For a library photograph, whose size is unknown until it is copied out: a large ProRAW.
    var assumed: Int64 = 75_000_000

    func budget(held: Int64, free: Int64) -> Int64 {
        guard free < Int64.max - held else { return cap }
        return min(cap, (free + held) / share)
    }

    /// How many of the files waiting, in order, can be prepared now.
    func count(next sizes: [Int64?], estimate: Int64? = nil, held: Int64, heldCount: Int, free: Int64) -> Int {
        let budget = budget(held: held, free: free)
        var total = held, left = free, count = 0
        for size in sizes {
            let bytes = size ?? estimate ?? assumed
            let alone = heldCount + count == 0
            guard heldCount + count < most, left - bytes >= margin, alone || total + bytes <= budget else { break }
            total += bytes
            left -= bytes
            count += 1
        }
        return count
    }
}

/// How a send ended.
enum SendOutcome: Codable, Equatable {
    case finished(UploadFinished)
    /// The finish was refused or could not be asked for.
    case closeFailed(String)
    /// Nothing arrived, so there is nothing to import.
    case nothing
    /// The Studio no longer has the upload.
    case gone
}

/// What the phone keeps about one send of picked photographs, written to disk at every step.
struct SendRecord: Codable, Equatable {
    var id: String
    var projectID: String
    var projectName: String
    var uploadID: String
    var createdAt: Date
    var updatedAt: Date
    var items: [SendItem]
    var cancelled = false
    /// Why nothing more is sent.
    var stopped: String?
    /// What last went wrong, in plain words.
    var problem: String?
    /// The files the Studio said it lacked have been sent once more.
    var resent = false
    var outcome: SendOutcome?
    var imported = UploadReport.Import.pending
    /// When the latest files were answered for, with the app in front; for the rate.
    var recent: [Date] = []
    /// The SHA-256 of the token that opened the upload: the Studio takes nothing for it under another.
    var owner: String?
    /// The send waits: the Studio is full and this phone's unfinished uploads there can be cleared.
    var full: StudioFull?
    /// The Studio the upload was opened on (its pin, else its address).
    var studio: String?
    /// The person's "send now over mobile data", for this send alone.
    var mobile: Bool?

    var isDone: Bool { outcome != nil }
    /// A send holds photographs or videos, never both.
    var isVideo: Bool { items.first?.video == true }
    /// The videos arrived and the Studio is not through with their frames.
    var awaitingFrames: Bool {
        guard isVideo, imported == .pending, case .finished(let finished) = outcome else { return false }
        return finished.runs?.isEmpty == false
    }
    var total: Int { items.count }
    var sent: Int { items.count { if case .sent = $0.state { return true }; return false } }
    var held: Int { items.count(where: \.isHeld) }
    var heldBytes: Int64 { items.filter(\.isHeld).reduce(0) { $0 + Int64($1.bodyBytes ?? 0) } }
    var toPrepare: Int { items.count { $0.state == .waiting } }
    var notSent: Int { total - sent - held - toPrepare }

    func item(_ index: Int) -> SendItem? { items.first { $0.index == index } }

    private mutating func change(_ index: Int, _ edit: (inout SendItem) -> Void) {
        guard let at = items.firstIndex(where: { $0.index == index }) else { return }
        edit(&items[at])
    }

    // MARK: Transitions

    mutating func prepared(_ index: Int, name: String, bytes: Int, bodyBytes: Int, sha256: String, boundary: String,
                           rawLost: RawLost? = nil, duration: Double? = nil) {
        change(index) {
            guard $0.state == .waiting else { return }
            $0.name = name
            $0.bytes = bytes
            $0.bodyBytes = bodyBytes
            $0.sha256 = sha256
            $0.boundary = boundary
            $0.rawLost = rawLost
            $0.duration = duration
            $0.state = .prepared
        }
    }

    /// The serial the new task carries; nil when the item is not ready to be handed over.
    mutating func handingOver(_ index: Int) -> Int? {
        var serial: Int?
        change(index) {
            guard $0.state == .prepared else { return }
            $0.serial += 1
            serial = $0.serial
        }
        return serial
    }

    mutating func started(_ index: Int, task: Int) {
        change(index) { if $0.state == .prepared { $0.state = .uploading(task) } }
    }

    mutating func unreadable(_ index: Int, why: String) {
        guard let item = item(index), !item.state.isFinal else { return }
        change(index) { $0.state = .failed(.unreadable) }
        problem = why
    }

    /// A file the phone itself does not prepare.
    mutating func leftOut(_ index: Int, _ why: UploadReport.Why, problem words: String) {
        guard let item = item(index), !item.state.isFinal else { return }
        change(index) { $0.state = .failed(why) }
        problem = words
    }

    /// The source did not survive a relaunch.
    mutating func lostSource(_ index: Int) {
        guard let item = item(index), !item.state.isFinal else { return }
        change(index) { $0.state = .failed(.chooseAgain) }
    }

    /// Takes one task's answer. False when it says nothing new: an item already settled, or a late failure of
    /// an earlier handover. A late success counts.
    @discardableResult
    mutating func completed(_ task: TransportTask, _ result: TransportResult, policy: RetryPolicy,
                            now: Date) -> Bool {
        guard task.sendID == id, !isDone, let item = item(task.index), !item.state.isFinal,
              item.state != .waiting else { return false }
        // The upload is being finished and takes nothing more: no file is at fault, and the finish's answer
        // says what it holds.
        if case .answer(409, _) = result {
            guard task.serial == item.serial else { return false }
            drop(.missing)
            return true
        }
        var outcome = ItemOutcome.of(result, name: item.name, attempts: item.attempts, policy: policy)
        if item.video == true {
            if case .answer(404, let data) = result, StudioClient.isMissingRoute(data) {
                let words = "This Studio does not take videos. Update it."
                outcome = .stop(words, problem: words)
            } else if case .refused(.tooLarge, let words) = outcome {
                outcome = .refused(.refused("over 8 GB"), problem: words)
            }
        }
        if task.serial != item.serial {
            guard case .sent = outcome else { return false }
        }
        switch outcome {
        case .sent(let status, _):
            change(item.index) { $0.state = .sent(status) }
            recent = Array((recent + [now]).suffix(SendPace.sample))
        case .retry(let delay):
            change(item.index) {
                $0.state = .prepared
                if result != .interrupted { $0.attempts += 1 }
                $0.notBefore = delay > 0 ? now.addingTimeInterval(delay) : nil
            }
        case .refused(let why, let words):
            change(item.index) { $0.state = .refused(why) }
            problem = words
        case .damaged(let words):
            change(item.index) { $0.state = .damaged }
            problem = words
        case .failed(let why, let words):
            change(item.index) { $0.state = .failed(why) }
            problem = words
        case .stop(let message, let words):
            problem = words
            stop(message)
        case .gone:
            problem = UploadReport.goneMessage
            drop(.stopped)
            self.outcome = .gone
        }
        return true
    }

    /// What is with the uploader is taken back, to be handed over again as new tasks: the old ones are
    /// returned, to be cancelled. A late success of one of them still counts.
    mutating func takeBack() -> [TransportTask] {
        var gone: [TransportTask] = []
        for at in items.indices {
            guard case .uploading(let task) = items[at].state else { continue }
            gone.append(TransportTask(id: task, sendID: id, index: items[at].index, serial: items[at].serial))
            items[at].serial += 1
            items[at].state = .prepared
            items[at].notBefore = nil
        }
        return gone
    }

    /// A task of an earlier launch is cancelled: what it still answers says nothing.
    mutating func outdated(_ task: TransportTask) {
        change(task.index) { if $0.serial == task.serial { $0.serial += 1 } }
    }

    /// The files still to go, and how much that is: where some are not read yet, at the others' size.
    func waiting(_ why: NetworkWait) -> MobileWait? {
        let left = items.filter { !$0.state.isFinal }
        guard !left.isEmpty else { return nil }
        let sizes = left.compactMap(\.bytes)
        let known = sizes.reduce(Int64(0)) { $0 + Int64($1) }
        let unknown = Int64(left.count - sizes.count)
        let all = items.compactMap(\.bytes)
        let mean = all.isEmpty ? 0 : Int64(all.reduce(0, +) / all.count)
        return MobileWait(why: why, count: left.count, bytes: known + unknown * mean,
                          approximate: unknown > 0 && mean > 0, noun: isVideo ? "video" : "photograph",
                          project: projectName.isEmpty ? nil : projectName)
    }

    /// Nothing is handed over until the person decides; what was going goes again from its body.
    mutating func wait(for full: StudioFull) {
        self.full = full
        problem = nil
        for at in items.indices {
            if case .uploading = items[at].state { items[at].state = .prepared }
        }
    }

    mutating func stop(_ message: String) {
        full = nil
        stopped = message
        drop(.stopped)
    }

    mutating func cancel() {
        guard !isDone else { return }
        cancelled = true
        full = nil
        drop(.cancelled)
    }

    private mutating func drop(_ why: UploadReport.Why) {
        for at in items.indices where !items[at].state.isFinal { items[at].state = .failed(why) }
    }

    /// The app was started anew: what the record says is squared with the tasks the system still has and the
    /// bodies still on disk. Returns the tasks to cancel.
    mutating func relaunched(tasks: [TransportTask], bodies: Set<Int>) -> [TransportTask] {
        var leftover: [TransportTask] = []
        var live: [Int: TransportTask] = [:]
        for task in tasks {
            guard task.sendID == id, !isDone, let item = item(task.index), !item.state.isFinal,
                  item.serial == task.serial, bodies.contains(task.index) else {
                leftover.append(task)
                continue
            }
            live[task.index] = task
        }
        for at in items.indices where !items[at].state.isFinal {
            let index = items[at].index
            if let task = live[index] {
                items[at].state = .uploading(task.id)
            } else if items[at].isHeld && bodies.contains(index) {
                items[at].state = .prepared
            } else if items[at].bookmark != nil {
                items[at].state = .waiting
            } else {
                items[at].state = .failed(.chooseAgain)
            }
        }
        return leftover
    }

    // MARK: The finish

    enum Close: Equatable { case wait, finish(partial: Bool), done }

    var closing: Close {
        if isDone { return .done }
        if items.contains(where: { !$0.state.isFinal }) { return .wait }
        return .finish(partial: sent < total)
    }

    /// The Studio still waits for files. The first time they are sent once more, from the body kept where
    /// there is one; after that they count as missing and the finish takes what there is.
    mutating func studioLacks(_ indices: [Int], hasBody: (SendItem) -> Bool = { _ in false },
                              canReadAgain: (SendItem) -> Bool) {
        let again = !resent && !cancelled && stopped == nil
        resent = true
        for index in indices {
            guard let item = item(index), case .sent = item.state else { continue }
            change(index) {
                if again && (hasBody(item) || canReadAgain(item)) {
                    $0.state = hasBody(item) ? .prepared : .waiting
                    $0.attempts = 0
                    $0.notBefore = nil
                } else {
                    $0.state = .failed(.missing)
                }
            }
        }
    }

    // MARK: The words

    var report: UploadReport {
        var report = UploadReport(total: total)
        report.video = isVideo
        report.imported = imported
        report.message = stopped
        report.downgraded = items.compactMap { item in
            guard case .sent = item.state, let lost = item.rawLost else { return nil }
            return .init(name: item.name, lost: lost)
        }
        report.notSent = items.compactMap { item in
            let why: UploadReport.Why
            switch item.state {
            case .refused(let reason), .failed(let reason): why = reason
            case .damaged: why = .damaged
            default: return nil
            }
            let named = why != .cancelled && why != .stopped
            return .init(why: why, name: named ? item.name : nil, index: item.index)
        }
        switch outcome {
        case .finished(let finished): report.account(for: finished)
        case .closeFailed(let why):
            report.closeFailed = true
            if report.message == nil { report.message = "The Studio did not close the upload. " + why }
        case .gone: report.gone = true
        case .nothing, nil: break
        }
        return report
    }

    /// As `note`, where nothing leaves the phone for want of another network.
    func note(waiting wait: MobileWait?) -> String? {
        guard wait != nil, note != nil else { return note }
        if toPrepare == 0 { return "All are prepared. They are sent when the wait is over." }
        return "Keep Recce open while it prepares the rest. They are sent when the wait is over."
    }

    /// What goes on without the app in front.
    var note: String? {
        guard !isDone, full == nil, held + toPrepare > 0 else { return nil }
        let noun = isVideo ? "videos" : "photographs"
        if toPrepare == 0 { return "All are prepared: sending continues in the background." }
        if held == 0 { return "Keep Recce open while it prepares the \(noun)." }
        return "Sending continues in the background for the \(noun) already prepared (\(held)). "
            + "Open Recce to prepare the rest."
    }

    var state: SendState { SendState(projectID: projectID, projectName: projectName, line: startLine) }

    /// The one line on the projects and project screens.
    var startLine: String {
        if isDone { return report.headline(project: projectName) }
        let line = "Sending \(sent) of \(total) to \(projectName)"
        return full == nil ? line : line + " · waits: the Studio's disk is full"
    }

    /// Old, and nothing left to do with it.
    func isStale(at now: Date) -> Bool { isDone && now.timeIntervalSince(updatedAt) > 7 * 24 * 3600 }
}

extension SendItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        index = try c.decode(Int.self, forKey: .index)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? "Photograph \(index)"
        bytes = try c.decodeIfPresent(Int.self, forKey: .bytes)
        bodyBytes = try c.decodeIfPresent(Int.self, forKey: .bodyBytes)
        sha256 = try c.decodeIfPresent(String.self, forKey: .sha256)
        boundary = try c.decodeIfPresent(String.self, forKey: .boundary)
        bookmark = try c.decodeIfPresent(Data.self, forKey: .bookmark)
        libraryID = try c.decodeIfPresent(String.self, forKey: .libraryID)
        offered = try c.decodeIfPresent([String].self, forKey: .offered)
        rawLost = try? c.decodeIfPresent(RawLost.self, forKey: .rawLost)
        video = try c.decodeIfPresent(Bool.self, forKey: .video)
        duration = try c.decodeIfPresent(Double.self, forKey: .duration)
        state = try c.decodeIfPresent(State.self, forKey: .state) ?? .waiting
        attempts = try c.decodeIfPresent(Int.self, forKey: .attempts) ?? 0
        serial = try c.decodeIfPresent(Int.self, forKey: .serial) ?? 0
        notBefore = try c.decodeIfPresent(Date.self, forKey: .notBefore)
    }
}

extension SendRecord {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        projectID = try c.decode(String.self, forKey: .projectID)
        projectName = try c.decodeIfPresent(String.self, forKey: .projectName) ?? ""
        uploadID = try c.decode(String.self, forKey: .uploadID)
        createdAt = try c.decodeIfPresent(Date.self, forKey: .createdAt) ?? .distantPast
        updatedAt = try c.decodeIfPresent(Date.self, forKey: .updatedAt) ?? createdAt
        items = try c.decode([SendItem].self, forKey: .items)
        cancelled = try c.decodeIfPresent(Bool.self, forKey: .cancelled) ?? false
        stopped = try c.decodeIfPresent(String.self, forKey: .stopped)
        problem = try c.decodeIfPresent(String.self, forKey: .problem)
        resent = try c.decodeIfPresent(Bool.self, forKey: .resent) ?? false
        outcome = try? c.decodeIfPresent(SendOutcome.self, forKey: .outcome)
        imported = (try? c.decodeIfPresent(UploadReport.Import.self, forKey: .imported)) ?? .pending
        recent = try c.decodeIfPresent([Date].self, forKey: .recent) ?? []
        owner = try c.decodeIfPresent(String.self, forKey: .owner)
        full = try? c.decodeIfPresent(StudioFull.self, forKey: .full)
        studio = try c.decodeIfPresent(String.self, forKey: .studio)
        mobile = try c.decodeIfPresent(Bool.self, forKey: .mobile)
    }
}

/// The record and the bodies on disk.
struct SendStore {
    let root: URL

    static var standard: SendStore {
        SendStore(root: FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Recce/send", isDirectory: true))
    }

    private var recordURL: URL { root.appendingPathComponent("record.json") }
    /// Apart from the record, which is rewritten as the send goes: bookmarks are its bulk and never change.
    private var bookmarksURL: URL { root.appendingPathComponent("bookmarks.json") }
    var bodies: URL { root.appendingPathComponent("bodies", isDirectory: true) }
    var thumbs: URL { root.appendingPathComponent("thumbs", isDirectory: true) }
    /// Apart from `bodies`, which go with their send.
    var videos: URL { root.appendingPathComponent("videos", isDirectory: true) }
    private var copiesURL: URL { root.appendingPathComponent("videos.json") }

    func thumbnail(sendID: String, index: Int) -> URL { thumbs.appendingPathComponent("\(sendID)-\(index).jpg") }

    func body(sendID: String, index: Int, video: Bool = false) -> URL {
        (video ? videos : bodies).appendingPathComponent("\(sendID)-\(index)")
    }

    func copies() -> [VideoCopy] {
        (try? Data(contentsOf: copiesURL)).flatMap { try? JSONDecoder().decode([VideoCopy].self, from: $0) } ?? []
    }

    func save(copies: [VideoCopy]) {
        prepare()
        if let data = try? JSONEncoder().encode(copies) { try? data.write(to: copiesURL, options: .atomic) }
    }

    func removeCopies(where matches: (VideoCopy) -> Bool) {
        let all = copies()
        let gone = all.filter(matches)
        guard !gone.isEmpty else { return }
        for copy in gone {
            try? FileManager.default.removeItem(at: body(sendID: copy.sendID, index: copy.index, video: true))
        }
        save(copies: all.filter { !matches($0) })
    }

    func bytes(of copy: VideoCopy) -> Int64 {
        let url = body(sendID: copy.sendID, index: copy.index, video: true)
        return Int64((try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
    }

    /// A body half written when the app ended is in no list, and may be gigabytes.
    func sweepCopies() {
        let listed = Set(copies().map { "\($0.sendID)-\($0.index)" })
        for name in (try? FileManager.default.contentsOfDirectory(atPath: videos.path)) ?? []
        where !listed.contains(name) {
            try? FileManager.default.removeItem(at: videos.appendingPathComponent(name))
        }
    }

    func load() -> SendRecord? {
        guard let data = try? Data(contentsOf: recordURL),
              var record = try? JSONDecoder().decode(SendRecord.self, from: data) else { return nil }
        let kept = (try? Data(contentsOf: bookmarksURL))
            .flatMap { try? JSONDecoder().decode([String: Data].self, from: $0) } ?? [:]
        for at in record.items.indices { record.items[at].bookmark = kept["\(record.id)-\(record.items[at].index)"] }
        return record
    }

    /// Once, when the send is made.
    func keepBookmarks(of record: SendRecord) {
        prepare()
        let kept = Dictionary(uniqueKeysWithValues: record.items.compactMap { item in
            item.bookmark.map { ("\(record.id)-\(item.index)", $0) }
        })
        if let data = try? JSONEncoder().encode(kept) { try? data.write(to: bookmarksURL, options: .atomic) }
    }

    func save(_ record: SendRecord) {
        prepare()
        var lean = record
        for at in lean.items.indices { lean.items[at].bookmark = nil }
        if let data = try? JSONEncoder().encode(lean) { try? data.write(to: recordURL, options: .atomic) }
    }

    func prepare() {
        try? FileManager.default.createDirectory(at: bodies, withIntermediateDirectories: true)
        try? FileManager.default.createDirectory(at: thumbs, withIntermediateDirectories: true)
        try? FileManager.default.createDirectory(at: videos, withIntermediateDirectories: true)
        var folder = root
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? folder.setResourceValues(values)
    }

    var lastURL: URL { root.appendingPathComponent("last.json") }

    /// Forgets the send. Its record is kept as `last.json` until the next one, for a diagnosis.
    func retire() {
        if FileManager.default.fileExists(atPath: recordURL.path) {
            try? FileManager.default.removeItem(at: lastURL)
            try? FileManager.default.moveItem(at: recordURL, to: lastURL)
        }
        try? FileManager.default.removeItem(at: bookmarksURL)
        try? FileManager.default.removeItem(at: bodies)
        try? FileManager.default.removeItem(at: thumbs)
    }

    /// The places in the batch of `sendID` that have a whole body on disk.
    func bodyIndices(sendID: String) -> Set<Int> {
        let names = [bodies, videos].flatMap { (try? FileManager.default.contentsOfDirectory(atPath: $0.path)) ?? [] }
        return Set(names.compactMap { name in
            name.hasPrefix(sendID + "-") ? Int(name.dropFirst(sendID.count + 1)) : nil
        })
    }

    /// Removes every body the record has no more use for, a half-written one included. Until the finish is
    /// answered a sent photograph's is kept: the Studio may still ask for it.
    func sweep(keeping record: SendRecord?) {
        let wanted = Set(record.map { r in
            r.items.filter { item in
                if case .sent = item.state { return !r.isDone }
                return item.isHeld
            }.map { "\(r.id)-\($0.index)" }
        } ?? [])
        for name in (try? FileManager.default.contentsOfDirectory(atPath: bodies.path)) ?? []
        where !wanted.contains(name) {
            try? FileManager.default.removeItem(at: bodies.appendingPathComponent(name))
        }
    }
}
