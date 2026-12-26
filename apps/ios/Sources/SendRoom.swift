import Foundation

/// A photograph's body the Studio has answered for and not yet confirmed at the finish.
struct KeptBody: Equatable {
    let index: Int
    let bytes: Int64
    /// The file can be read again, from Files or from the picker's choice still in memory.
    let rereadable: Bool

    /// Which to let go so that `need` bytes are free: those that can be read again first, then the earliest.
    /// None when letting all go would not be enough.
    static func toDrop(_ kept: [KeptBody], free: Int64, need: Int64) -> [Int] {
        var free = free, out: [Int] = []
        for body in kept.sorted(by: { $0.rereadable != $1.rereadable ? $0.rereadable : $0.index < $1.index }) {
            guard free < need else { break }
            free += body.bytes
            out.append(body.index)
        }
        return free < need ? [] : out
    }
}

/// The Studio's disk is full, and unfinished uploads from this phone hold room there.
struct StudioFull: Codable, Equatable {
    struct Upload: Codable, Equatable, Identifiable {
        let uploadId: String
        let projectId: String
        let bytes: Int64
        var at: String? = nil

        var id: String { uploadId }
    }

    var uploads: [Upload]

    var words: String {
        let total = ByteCountFormatter.string(fromByteCount: uploads.reduce(0) { $0 + $1.bytes }, countStyle: .file)
        let many = uploads.count == 1 ? "1 unfinished upload" : "\(uploads.count) unfinished uploads"
        return "\(many) from this phone \(uploads.count == 1 ? "holds" : "hold") \(total) there."
    }

    var confirmWords: String {
        let total = ByteCountFormatter.string(fromByteCount: uploads.reduce(0) { $0 + $1.bytes }, countStyle: .file)
        return "Delete \(uploads.count) unfinished upload\(uploads.count == 1 ? "" : "s") (\(total)) on the Studio?"
    }

    /// From a 507's body; nil when it names none but the upload being sent.
    static func from(_ data: Data, current: String) -> StudioFull? {
        struct Body: Decodable { let unfinishedUploads: [Upload] }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        guard let body = try? decoder.decode(Body.self, from: data) else { return nil }
        let others = body.unfinishedUploads.filter { $0.uploadId != current }
        return others.isEmpty ? nil : StudioFull(uploads: others)
    }
}
