import Foundation

/// The files one photograph is made of.
enum ItemRole: String, Codable, CaseIterable {
    case image, depth, confidence

    var fileWords: String {
        switch self {
        case .image: return "image"
        case .depth: return "depth map"
        case .confidence: return "confidence map"
        }
    }

    /// The keys of `meta` that declare this file.
    var metaKeys: (sha256: String, bytes: String) {
        self == .image ? ("sha256", "bytes") : ("\(rawValue)_sha256", "\(rawValue)_bytes")
    }
}

/// One file the app made, hashed when it was written (RFC-0022 §2). It stays in the run's record whatever
/// becomes of it.
struct LedgerItem: Codable, Equatable {
    enum Status: String, Codable {
        /// The person dropped it; the Studio refused it; it kept arriving damaged; it is on neither side.
        case dropped, rejected, damaged, lost
    }

    let id: String
    let role: ItemRole
    let bytes: Int
    let sha256: String
    var status: Status?
    var reason: String?

    /// The contract's shape: the phone declares only `dropped` or `rejected`, for what it will not send.
    var wire: [String: Any] {
        var object: [String: Any] = ["id": id, "role": role.rawValue, "bytes": bytes, "sha256": sha256]
        switch status {
        case nil: break
        case .rejected: object["status"] = "rejected"; object["reason"] = reason
        case .dropped: object["status"] = "dropped"; object["reason"] = reason
        case .damaged: object["status"] = "dropped"; object["reason"] = "damaged in transit"
        case .lost: object["status"] = "dropped"; object["reason"] = "not on the phone"
        }
        return object
    }
}

enum Ledger {
    /// A photograph's items from what was hashed when it was captured.
    static func items(of record: PhotoRecord, id: String) -> [LedgerItem] {
        var items: [LedgerItem] = []
        func add(_ role: ItemRole, _ sha256: String?, _ bytes: Int?) {
            if let sha256, let bytes { items.append(LedgerItem(id: id, role: role, bytes: bytes, sha256: sha256)) }
        }
        add(.image, record.sha256, record.bytes)
        add(.depth, record.depthSha256, record.depthBytes)
        add(.confidence, record.confidenceSha256, record.confidenceBytes)
        return items
    }

    /// The same from the files on disk: `meta`'s hashes where it has them; a photograph an older build
    /// wrote is hashed now.
    static func read(_ photo: QueuedPhoto) -> [LedgerItem] {
        let meta = (try? Data(contentsOf: photo.metaURL))
            .flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let files: [(ItemRole, URL?)] = [(.image, photo.imageURL), (.depth, photo.depthURL),
                                         (.confidence, photo.confidenceURL)]
        return files.compactMap { role, url in
            guard let url else { return nil }
            if let sha256 = meta[role.metaKeys.sha256] as? String, let bytes = meta[role.metaKeys.bytes] as? Int {
                return LedgerItem(id: photo.photoID, role: role, bytes: bytes, sha256: sha256)
            }
            guard let data = try? Data(contentsOf: url) else { return nil }
            return LedgerItem(id: photo.photoID, role: role, bytes: data.count,
                              sha256: meta[role.metaKeys.sha256] as? String ?? FrameEncoder.sha256(data))
        }
    }

    /// New entries, leaving alone what the ledger already has.
    static func adding(_ new: [LedgerItem], to ledger: [LedgerItem]) -> [LedgerItem] {
        let ids = Set(new.map(\.id))
        let known = Set(ledger.filter { ids.contains($0.id) }.map { "\($0.id) \($0.role)" })
        return ledger + new.filter { !known.contains("\($0.id) \($0.role)") }
    }

    /// Whether every photograph the Studio acknowledged is in the ledger. A run an older build began is
    /// not, and then the ledger says less than the Studio holds.
    static func covers(_ record: RunRecord) -> Bool {
        let hashes = Set((record.ledger ?? []).map(\.sha256))
        return record.acknowledged.allSatisfy(hashes.contains)
    }

    /// `meta` with the hashes and sizes of the files sent; a record that has them already goes byte for byte.
    static func meta(_ data: Data, declaring sent: [LedgerItem]) -> Data {
        guard var object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return data }
        var changed = false
        for item in sent {
            let keys = item.role.metaKeys
            if object[keys.sha256] == nil { object[keys.sha256] = item.sha256; changed = true }
            if object[keys.bytes] == nil { object[keys.bytes] = item.bytes; changed = true }
        }
        guard changed, let out = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]) else {
            return data
        }
        return out
    }

    /// Why the Studio's answer does not vouch for what was sent; nil when it does. An answer that lists no
    /// files is not arrival: the phone's copy may be the only one.
    static func doubt(_ ack: PhotoAck, sent: [LedgerItem]) -> String? {
        guard let files = ack.files else {
            return sent.isEmpty ? nil : "the Studio's answer does not say which files arrived: update the Studio"
        }
        for item in sent {
            let vouched = files.contains {
                $0.role == item.role.rawValue && ["verified", "duplicate"].contains($0.status) && $0.sha256 == item.sha256
            }
            if !vouched { return "the Studio's answer does not match the phone's \(item.role.fileWords)" }
        }
        return nil
    }
}

/// An item as the Studio names it in an answer to the end of a run.
struct ItemRef: Decodable, Equatable {
    let id: String
    let role: String
}

/// What the Studio says it holds of a run.
struct RunInventory: Codable, Equatable {
    struct Item: Codable, Equatable {
        let id: String
        let role: String
        let status: String
        var reason: String?

        var confirms: Bool { status == "verified" || status == "duplicate" }
    }

    var declared: Int?
    var received: Int?
    var verified: Int?
    var items: [Item]
}

/// A run counted in photographs, for the lines that say what became of it.
struct RunTally: Equatable {
    var captured = 0
    /// Nil until the Studio sent an inventory, and for a run whose ledger does not cover it.
    var confirmed: Int?
    var rejected = 0
    var damaged = 0
    var onPhone = 0
    var lostPhotographs = 0
    var lostMaps = 0
    var rejectedReason: String?
    var damagedReason: String?

    init(captured: Int = 0, confirmed: Int? = nil, rejected: Int = 0, damaged: Int = 0, onPhone: Int = 0,
         lostPhotographs: Int = 0, lostMaps: Int = 0, rejectedReason: String? = nil, damagedReason: String? = nil) {
        self.captured = captured
        self.confirmed = confirmed
        self.rejected = rejected
        self.damaged = damaged
        self.onPhone = onPhone
        self.lostPhotographs = lostPhotographs
        self.lostMaps = lostMaps
        self.rejectedReason = rejectedReason
        self.damagedReason = damagedReason
    }

    /// `waiting` are the ids of the run's photographs still to be sent.
    init(_ record: RunRecord, waiting: Set<String>) {
        let ledger = record.ledger ?? []
        let inventory = Ledger.covers(record) ? record.inventory : nil
        let held = inventory?.items ?? []
        let ids = Set(ledger.map(\.id))
        func having(_ status: LedgerItem.Status) -> Set<String> { Set(ledger.filter { $0.status == status }.map(\.id)) }
        let rejectedIDs = having(.rejected).union(held.filter { $0.status == "rejected" }.map(\.id))
        let damagedIDs = having(.damaged).union(held.filter { $0.status == "mismatch" }.map(\.id))
        let lost = Set(ledger.filter { $0.status == .lost && $0.role == .image }.map(\.id))

        captured = ids.count
        rejected = rejectedIDs.count
        damaged = damagedIDs.subtracting(rejectedIDs).count
        onPhone = waiting.subtracting(rejectedIDs).subtracting(damagedIDs).count
        lostPhotographs = lost.count
        lostMaps = ledger.filter { $0.status == .lost && $0.role != .image && !lost.contains($0.id) }.count
        rejectedReason = ledger.first { $0.status == .rejected }?.reason
            ?? held.first { $0.status == "rejected" }?.reason
        damagedReason = ledger.first { $0.status == .damaged }?.reason
            ?? held.first { $0.status == "mismatch" }?.reason
        guard inventory != nil else { return }
        let verified = Set(held.filter(\.confirms).map { "\($0.id) \($0.role)" })
        let unconfirmed = ledger.filter { $0.status != nil || !verified.contains("\($0.id) \($0.role.rawValue)") }
        confirmed = ids.subtracting(unconfirmed.map(\.id)).count
    }

    /// "12 captured · 11 confirmed · 1 rejected (why)"; nil without an inventory.
    var line: String? {
        guard let confirmed else { return nil }
        var parts = ["\(captured) captured", "\(confirmed) confirmed"]
        if rejected > 0 { parts.append("\(rejected) rejected" + (rejectedReason.map { " (\($0))" } ?? "")) }
        if damaged > 0 {
            // One reason inline: the first.
            let why = rejected > 0 ? nil : damagedReason
            parts.append("\(damaged) damaged" + (why.map { " (\($0))" } ?? ""))
        }
        if onPhone > 0 { parts.append("\(onPhone) still on the phone") }
        if lostPhotographs > 0 {
            parts.append(lostPhotographs == 1 ? "1 photograph is on neither the phone nor the Studio"
                         : "\(lostPhotographs) photographs are on neither the phone nor the Studio")
        }
        if lostMaps > 0 {
            parts.append(lostMaps == 1 ? "1 depth or confidence map is on neither the phone nor the Studio"
                         : "\(lostMaps) depth or confidence maps are on neither the phone nor the Studio")
        }
        return parts.joined(separator: " · ")
    }

    /// The end-of-run screen's title: the inventory when the Studio sent one, else what reached it.
    static func title(taken: Int, reached: Int, sending: Int, held: Bool, tally: RunTally?) -> String {
        if let line = tally?.line { return line }
        let base: String
        if sending > 0 {
            base = held ? "Photographs stay on the phone" : "Sending to the Studio"
        } else {
            base = reached == taken ? "All photographs reached the Studio" : "\(reached) of \(taken) reached the Studio"
        }
        guard let damaged = tally?.damaged, damaged > 0 else { return base }
        return base + " · \(damaged) damaged in transit"
    }
}
