import Foundation

enum StudioError: LocalizedError {
    case badAddress
    case plainHTTP
    case pinMismatch
    case http(Int, String)
    case transport(String)
    /// What was sent did not arrive whole (422 `hash_mismatch` or `size_mismatch`, or an answer that does not
    /// vouch for it).
    case mismatch(String)

    var errorDescription: String? {
        switch self {
        case .badAddress: return "The Studio address is not valid."
        case .plainHTTP: return Self.plainHTTPWords
        case .pinMismatch: return "The Studio's key does not match its pairing code. Pair again from the Studio's page."
        case .http(let status, let detail): return "The Studio answers \(status): \(detail)"
        case .transport(let why): return "The Studio is not reachable: \(why)"
        case .mismatch(let why): return "Damaged in transit: \(why)"
        }
    }

    static let plainHTTPWords = "Recce connects to a Studio only over HTTPS. Start the Studio without --no-tls, then pair again."
    static let noSecureConnection = "no secure connection. Recce uses HTTPS only, so a Studio started with --no-tls "
        + "cannot be paired; give its IP address, its .local name or its Tailscale name."

    /// A photograph the Studio rejects is not sent again; a lost connection or a busy Studio is.
    var isPermanent: Bool {
        guard case .http(let status, _) = self else { return false }
        return (400..<500).contains(status) && ![401, 408, 426, 429].contains(status)
    }

    var isNotFound: Bool {
        if case .http(404, _) = self { return true }
        return false
    }

    var isAuth: Bool {
        if case .http(401, _) = self { return true }
        return false
    }
}

struct PairResult: Decodable {
    let token: String
    let studioName: String?
    let fingerprint: String?
    let scheme: String?
    var api: Int? = nil
    var minAppApi: Int? = nil
}

struct StudioHealth: Decodable {
    var api: Int? = nil
    var minAppApi: Int? = nil
}

struct ProjectSummary: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    let photoCount: Int?
    /// The Studio's catalog fields (2026-12-24); absent from an older Studio.
    var updatedAt: String? = nil
    var archived: Bool? = nil
    var tags: [String]? = nil
    var hasFullPass: Bool? = nil
    /// The share of the photographs the latest full pass placed.
    var placedShare: Double? = nil
    /// The latest full pass's outcome; absent from an older Studio.
    var outcome: Outcome? = nil
    /// When the Studio took the project's picture; nil when there is none.
    var thumbnail: String? = nil
    /// The newest photograph, the picture of a project that has none of its own.
    var latestPhoto: PhotoRef? = nil

    struct PhotoRef: Codable, Hashable {
        let runId: String
        let photoId: String
    }

    /// Most recently changed first, archived ones left out.
    static func recent(_ all: [ProjectSummary], count: Int = 4) -> [ProjectSummary] {
        Array(all.filter { $0.archived != true }
            .sorted { ($0.updatedAt ?? "") > ($1.updatedAt ?? "") }
            .prefix(count))
    }
}

struct PhotoAck: Decodable {
    struct File: Decodable {
        let role: String
        let sha256: String
        let status: String
    }
    let photoId: String
    let sha256: String
    /// Each file as the Studio hashed it; absent from an older Studio.
    var files: [File]?
}

/// The run the Studio made, and the catalog it made it in; an older Studio does not say.
struct StartedRun: Decodable {
    let runId: String
    var catalog: OpenCatalog?
}

struct WorkflowChoice: Decodable, Identifiable, Equatable {
    let id: String
    let name: String
}

struct UploadAck: Decodable {
    let photoId: String
    let sha256: String
    let bytes: Int64
    /// `verified`, `unverified` or `duplicate`.
    var status: String?
}

/// The upload the Studio closed: how many it holds and the runs that import them.
struct UploadFinished: Codable, Equatable {
    struct Run: Codable, Equatable {
        let runId: String
        /// The video's name, on a run that takes its frames.
        var video: String?
    }
    let photos: Int
    var runs: [Run]?
    var missing: Int?
    var refused: [String]?
    /// What became of each file; absent from an older Studio.
    var items: [Item]?

    struct Item: Codable, Equatable {
        /// Nil for a file that was sent without its place in the batch.
        var index: Int?
        var name: String?
        let status: String
        var reason: String?
    }
}

enum EndReply {
    /// Ended; the inventory is nil from an older Studio.
    case ended(RunInventory?)
    /// The run stays open: the Studio lacks these.
    case incomplete(missing: [ItemRef], mismatch: [ItemRef], message: String)
}

/// One file of a staged upload, declared at its start.
struct DeclaredFile: Equatable {
    let index: Int
    let name: String
    let bytes: Int
}

enum FinishReply {
    case finished(UploadFinished)
    /// The Studio still waits for files; their places in the batch, where it knows them.
    case missing([Int])
}

/// A run of a project and, when an import made it, what the import found.
struct ImportRun: Decodable {
    struct Counts: Decodable {
        var stored: Int?
        var duplicates: Int?
        var unreadable: Int?
        var failed: Int?
        var unreadableNames: [String]?
        var failedNames: [String]?
        var video: Video?
    }
    struct Video: Decodable {
        var name: String?
        let state: String
        var kept: Int?
        var reason: String?
    }
    let runId: String
    var endedAt: String?
    var `import`: Counts?
}

/// The Studio's HTTP API (`/api/v1`): the same request shapes scripts/simulate_phone.py sends.
struct StudioClient: Sendable {
    typealias Session = URLSession

    /// What this app speaks, and the oldest Studio it can work with.
    nonisolated static let appApi = 1
    nonisolated static let minStudioApi = 1
    nonisolated static let apiHeader = "X-Recce-App-Api"

    static func identify(_ request: inout URLRequest, token: String?) {
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        request.setValue(String(appApi), forHTTPHeaderField: apiHeader)
    }

    let base: URL
    var token: String?
    var session: URLSession = .shared

    /// "192.168.1.20:8710" and "https://studio.local:8710/" both give the API root. HTTPS only: an address
    /// with another scheme gives nothing.
    static func apiBase(from address: String) -> URL? {
        var text = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        if !text.contains("://") { text = "https://" + text }
        guard var comps = URLComponents(string: text), comps.scheme?.lowercased() == "https",
              comps.host?.isEmpty == false else { return nil }
        comps.path = "/api/v1"
        comps.query = nil
        return comps.url
    }

    private static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    private func send(_ path: String, query: [URLQueryItem] = [], method: String = "POST", body: Data? = nil, file: URL? = nil,
                      contentType: String? = nil, timeout: TimeInterval = 30,
                      damaged: Set<String> = [], network: NetworkRule? = nil) async throws -> Data {
        let (status, data) = try await exchange(path, query: query, method: method, body: body, file: file,
                                                contentType: contentType, timeout: timeout, network: network)
        guard (200..<300).contains(status) else {
            throw Self.failure(status: status, data: data, damaged: damaged)
        }
        return data
    }

    /// The error a refusal stands for; a 422 whose code is in `damaged` means the file did not arrive whole.
    static func failure(status: Int, data: Data, damaged: Set<String> = []) -> StudioError {
        if status == 422, let code = structured(data)?["code"] as? String, damaged.contains(code) {
            return .mismatch(detail(of: data))
        }
        return .http(status, detail(of: data))
    }

    /// What a request that got no answer stands for. The pin check ends a request as "cancelled", which is
    /// told apart from the app's own cancelling by the key the delegate saw.
    static func unreachable(_ error: Error, session: URLSession, abandoned: Bool) -> StudioError {
        switch (error as? URLError)?.code {
        case .cancelled? where !abandoned && (session.delegate as? PinningDelegate)?.refusedKey == true:
            return .pinMismatch
        case .secureConnectionFailed?: return .transport(StudioError.noSecureConnection)
        default: return .transport(error.localizedDescription)
        }
    }

    /// A route the Studio does not have, as against a thing it does not know.
    static func isMissingRoute(_ data: Data) -> Bool { detail(of: data) == "Not Found" }

    /// The Studio's answer to one file of a staged upload.
    static func ack(_ data: Data) -> UploadAck? { try? decoder.decode(UploadAck.self, from: data) }

    /// The answer whatever its status, for a route whose refusal carries more than a message.
    private func exchange(_ path: String, query: [URLQueryItem] = [], method: String = "POST", body: Data? = nil,
                          file: URL? = nil, contentType: String? = nil,
                          timeout: TimeInterval = 30,
                          network: NetworkRule? = nil) async throws -> (Int, Data) {
        var url = base.appendingPathComponent(path)
        if !query.isEmpty { url.append(queryItems: query) }
        var req = URLRequest(url: url, timeoutInterval: timeout)
        req.httpMethod = method
        // Only uploads of photographs name one: everything else is small and goes over any network.
        network?.apply(to: &req)
        Self.identify(&req, token: token)
        if let contentType { req.setValue(contentType, forHTTPHeaderField: "Content-Type") }
        let data: Data
        let resp: URLResponse
        do {
            if let file {
                (data, resp) = try await session.upload(for: req, fromFile: file)
            } else if let body {
                (data, resp) = try await session.upload(for: req, from: body)
            } else {
                (data, resp) = try await session.data(for: req)
            }
        } catch {
            throw Self.unreachable(error, session: session, abandoned: Task.isCancelled)
        }
        guard let http = resp as? HTTPURLResponse else { throw StudioError.transport("no HTTP answer") }
        if http.statusCode == 426 { await StudioStanding.shared.refused() }
        return (http.statusCode, data)
    }

    /// `detail` when it is an object.
    private static func structured(_ data: Data) -> [String: Any]? {
        (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? [String: Any]
    }

    private static func detail(of data: Data) -> String {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let detail = obj["detail"] else {
            return String(data: data.prefix(200), encoding: .utf8) ?? ""
        }
        if let s = detail as? String { return s }
        if let d = detail as? [String: Any], let m = d["message"] as? String { return m }
        return "\(detail)"
    }

    private func json<T: Decodable>(_ type: T.Type, _ data: Data) throws -> T {
        do { return try Self.decoder.decode(type, from: data) } catch {
            throw StudioError.transport("unexpected answer: \(error.localizedDescription)")
        }
    }

    private func jsonBody(_ object: [String: Any]) throws -> Data {
        try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    /// The catalog the Studio has open; nil from a Studio without catalogs.
    func catalogs() async throws -> OpenCatalog? {
        struct List: Decodable {
            let open: String?
            let catalogs: [OpenCatalog]
        }
        do {
            let list = try json(List.self, try await send("catalogs", method: "GET"))
            return list.catalogs.first { $0.id == list.open }
        } catch StudioError.http(404, _) {
            return nil
        }
    }

    /// An event stream (`text/event-stream`), line by line, on this client's pinned session: a project's, or
    /// without one the Studio's own.
    func eventLines(projectID: String? = nil) async throws -> URLSession.AsyncBytes {
        let path = projectID.map { "projects/\($0)/events" } ?? "events"
        var req = URLRequest(url: base.appendingPathComponent(path), timeoutInterval: 60)
        Self.identify(&req, token: token)
        req.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        let (bytes, resp): (URLSession.AsyncBytes, URLResponse)
        do { (bytes, resp) = try await session.bytes(for: req) } catch {
            throw Self.unreachable(error, session: session, abandoned: Task.isCancelled)
        }
        if (resp as? HTTPURLResponse)?.statusCode == 426 { await StudioStanding.shared.refused() }
        guard let http = resp as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            throw StudioError.http((resp as? HTTPURLResponse)?.statusCode ?? 0, "events")
        }
        return bytes
    }

    /// The project's preview now (cameras and points), as JSON; its cameras are the placed photographs.
    func preview(projectID: String) async throws -> Data {
        try await send("projects/\(projectID)/preview", method: "GET")
    }

    /// What to change in the next capture, for the whole run (recon.advice).
    func advice(projectID: String) async throws -> Advice {
        // No kind: the Studio words it for a phone when the photographs carry depth, as these do.
        try json(Advice.self, try await send("projects/\(projectID)/advice", method: "GET"))
    }

    func nextPass(projectID: String) async throws -> NextPass {
        // With the view from above; an older Studio leaves it out.
        try json(NextPass.self, try await send("projects/\(projectID)/next-pass",
                                               query: [URLQueryItem(name: "map", value: "true")], method: "GET"))
    }

    /// The project's gap list now, as JSON; the same records `gaps_updated` carries.
    func gaps(projectID: String) async throws -> Data {
        try await send("projects/\(projectID)/gaps", method: "GET")
    }

    func pair(code: String, clientName: String) async throws -> PairResult {
        let body = try jsonBody(["code": code, "client_name": clientName])
        return try json(PairResult.self, try await send("pair", body: body, contentType: "application/json"))
    }

    func health() async throws -> StudioHealth {
        try json(StudioHealth.self, try await send("health", method: "GET"))
    }

    func projects() async throws -> [ProjectSummary] {
        try json([ProjectSummary].self, try await send("projects", method: "GET"))
    }

    func thumbnail(projectID: String) async throws -> Data {
        try await send("projects/\(projectID)/thumbnail", method: "GET")
    }

    /// The Studio's small JPEG of one photograph.
    func thumb(projectID: String, photo: ProjectSummary.PhotoRef, size: Int? = nil) async throws -> Data {
        let query = size.map { [URLQueryItem(name: "size", value: String($0))] } ?? []
        return try await send("projects/\(projectID)/thumbs/\(photo.runId)/\(photo.photoId)", query: query,
                              method: "GET")
    }

    func previewData(projectID: String) async throws -> PreviewData {
        try json(PreviewData.self, try await preview(projectID: projectID))
    }

    /// The open gaps, the worst first, as the capture screen orders them.
    func gapList(projectID: String) async throws -> [GapItem] {
        let list = try JSONSerialization.jsonObject(with: try await gaps(projectID: projectID)) as? [String: Any]
        return ((list?["gaps"] as? [[String: Any]]) ?? []).compactMap(GapItem.init(json:)).sorted { $0.score > $1.score }
    }

    /// The project's picture as the Studio's card shows it: its own, else its newest photograph.
    func picture(of project: ProjectSummary) async throws -> Data {
        if project.thumbnail == nil, let photo = project.latestPhoto {
            return try await thumb(projectID: project.id, photo: photo)
        }
        return try await thumbnail(projectID: project.id)
    }

    func detail(projectID: String) async throws -> ProjectDetail {
        try json(ProjectDetail.self, try await send("projects/\(projectID)", method: "GET"))
    }

    func phoneSummary(projectID: String) async throws -> PhoneSummary {
        try json(PhoneSummary.self, try await send("projects/\(projectID)/phone", method: "GET"))
    }

    /// Asks for one of the offers of `phoneSummary`, or stops the running pass (ADR-0036). The
    /// body names the reading it was chosen from and nothing else.
    func askPass(projectID: String, _ ask: PassAsk) async throws {
        var body: Data?
        if case .stop = ask.what {} else { body = try jsonBody(["seen": ask.seen.map { $0 as Any } ?? NSNull()]) }
        _ = try await send("projects/\(projectID)/phone/\(ask.what.path)", body: body,
                           contentType: body == nil ? nil : "application/json")
    }

    func size(projectID: String) async throws -> SizeState {
        try json(SizeState.self, try await send("projects/\(projectID)/scale", method: "GET"))
    }

    /// Removes an unfinished upload of this phone's from the Studio.
    func deleteUpload(projectID: String, uploadID: String) async throws {
        _ = try await send("projects/\(projectID)/uploads/\(uploadID)", method: "DELETE")
    }

    /// Removes a run that holds no photograph; only the pairing that made it may.
    func deleteRun(projectID: String, runID: String) async throws {
        _ = try await send("projects/\(projectID)/runs/\(runID)", method: "DELETE")
    }

    func createProject(name: String, workflow: String? = nil) async throws -> String {
        var object: [String: Any] = ["name": name]
        if let workflow { object["workflow"] = ["id": workflow] }
        let body = try jsonBody(object)
        struct Made: Decodable { let id: String }
        return try json(Made.self, try await send("projects", body: body, contentType: "application/json")).id
    }

    func startRun(projectID: String, device: String, header: RunHeader) async throws -> StartedRun {
        let manifest = try JSONSerialization.jsonObject(with: CaptureConvert.encodeJSON(header))
        let body = try jsonBody(["kind": "capture_set", "device": device, "manifest": manifest])
        let data = try await send("projects/\(projectID)/runs", body: body, contentType: "application/json",
                                  timeout: 8)
        let made = try json(StartedRun.self, data)
        // The id becomes a folder on the phone, which is later removed.
        guard SafeID.valid(made.runId) else { throw StudioError.transport("unexpected answer: the run's id") }
        return made
    }

    static func photosPath(projectID: String, runID: String) -> String {
        "projects/\(projectID)/runs/\(runID)/photos"
    }

    /// One photograph's request body, the same whichever uploader sends it. `sent` is the ledger's entries
    /// for its files.
    static func photoForm(_ photo: QueuedPhoto, sent: [LedgerItem]) throws -> MultipartForm {
        var form = MultipartForm()
        let name = String(format: "%06d", photo.index)
        form.addFile("image", filename: "\(name).\(photo.format.fileExtension)",
                     mime: photo.format.mime, data: try Data(contentsOf: photo.imageURL))
        if let depth = photo.depthURL {
            form.addFile("depth", filename: "\(name).png", mime: "image/png", data: try Data(contentsOf: depth))
        }
        if let conf = photo.confidenceURL {
            form.addFile("confidence", filename: "\(name).png", mime: "image/png", data: try Data(contentsOf: conf))
        }
        let meta = Ledger.meta(try Data(contentsOf: photo.metaURL), declaring: sent)
        form.addField("meta", value: String(decoding: meta, as: UTF8.self))
        form.finish()
        return form
    }

    func uploadPhoto(projectID: String, runID: String, photo: QueuedPhoto, sent: [LedgerItem],
                     network: NetworkRule = .wifiOnly) async throws -> PhotoAck {
        let form = try Self.photoForm(photo, sent: sent)
        let data = try await send(Self.photosPath(projectID: projectID, runID: runID), body: form.body,
                                  contentType: form.contentType, timeout: 120, damaged: Self.damagedCodes,
                                  network: network)
        return try json(PhotoAck.self, data)
    }

    static let damagedCodes: Set<String> = ["hash_mismatch", "size_mismatch"]

    /// The Studio's answer to one captured photograph.
    static func photoAck(_ data: Data) -> PhotoAck? { try? decoder.decode(PhotoAck.self, from: data) }

    func workflows() async throws -> [WorkflowChoice] {
        struct List: Decodable { let workflows: [WorkflowChoice] }
        return try json(List.self, try await send("workflows", method: "GET")).workflows
    }

    /// A run for photographs taken elsewhere; without a workflow it follows the project's.
    func startUpload(projectID: String, device: String, count: Int, items: [DeclaredFile] = [],
                     workflow: String?) async throws -> String {
        var object: [String: Any] = ["device": device, "count": count]
        if !items.isEmpty {
            object["items"] = items.map { ["index": $0.index, "name": $0.name, "bytes": $0.bytes] as [String: Any] }
        }
        if let workflow { object["workflow"] = ["id": workflow] }
        struct Made: Decodable { let runId: String }
        let data = try await send("projects/\(projectID)/uploads", body: try jsonBody(object),
                                  contentType: "application/json")
        return try json(Made.self, data).runId
    }

    /// `partial` imports what arrived; without it the Studio refuses while files are missing.
    func finishUpload(projectID: String, runID: String, partial: Bool) async throws -> FinishReply {
        let (status, data) = try await exchange(
            "projects/\(projectID)/uploads/\(runID)/finish",
            query: partial ? [URLQueryItem(name: "partial", value: "true")] : [], timeout: 120)
        if (200..<300).contains(status) { return .finished(try json(UploadFinished.self, data)) }
        if status == 409, !partial,
           let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"]
               as? [String: Any], detail["missing"] != nil {
            return .missing(detail["missing_indices"] as? [Int] ?? [])
        }
        throw StudioError.http(status, Self.detail(of: data))
    }

    /// The project's runs, for the counts of an import that is running.
    func importRuns(projectID: String) async throws -> [ImportRun] {
        struct Detail: Decodable { let runs: [ImportRun] }
        return try json(Detail.self, try await send("projects/\(projectID)", method: "GET")).runs
    }

    /// Ends the run with the Studio's acknowledgements (what an older Studio compares) and the phone's
    /// ledger. A 409 `incomplete` leaves the run open and names what the Studio lacks.
    func endRun(projectID: String, runID: String, sha256: [String], items: [LedgerItem]?,
                cameras: [String: Any]) async throws -> EndReply {
        var manifest: [String: Any] = ["manifest": 1, "sha256": sha256]
        if let items { manifest["items"] = items.map(\.wire) }
        let body = try jsonBody(["manifest": manifest, "cameras": cameras])
        let (status, data) = try await exchange("projects/\(projectID)/runs/\(runID)/end", body: body,
                                                contentType: "application/json")
        if (200..<300).contains(status) {
            struct Ended: Decodable { var inventory: RunInventory? }
            return .ended((try? Self.decoder.decode(Ended.self, from: data))?.inventory)
        }
        if status == 409, let detail = Self.structured(data), detail["code"] as? String == "incomplete" {
            struct Lacking: Decodable {
                struct Detail: Decodable { var missing: [ItemRef]?; var mismatch: [ItemRef]? }
                let detail: Detail
            }
            let lacking = try json(Lacking.self, data).detail
            return .incomplete(missing: lacking.missing ?? [], mismatch: lacking.mismatch ?? [],
                               message: Self.detail(of: data))
        }
        throw StudioError.http(status, Self.detail(of: data))
    }
}

/// multipart/form-data, built in memory (a photograph and its depth are a few MB).
struct MultipartForm {
    let boundary = "recce-" + UUID().uuidString
    private(set) var body = Data()

    var contentType: String { "multipart/form-data; boundary=\(boundary)" }

    private mutating func append(_ text: String) { body.append(Data(text.utf8)) }

    mutating func addField(_ name: String, value: String) {
        append("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n")
    }

    mutating func addFile(_ name: String, filename: String, mime: String, data: Data) {
        append("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"; filename=\"\(filename)\"\r\n")
        append("Content-Type: \(mime)\r\n\r\n")
        body.append(data)
        append("\r\n")
    }

    /// The closing boundary; `body` is complete only after this.
    mutating func finish() { append("--\(boundary)--\r\n") }
}

/// What to change in the next capture (GET /projects/{id}/advice).
struct Advice: Decodable, Equatable {
    struct Item: Decodable, Equatable, Identifiable {
        let id: String
        let priority: Int
        /// The line for a narrow strip; a newer Studio's.
        let short: String?
        let title: String
        let `do`: String
        let why: String
    }
    let kind: String
    let summary: String
    let items: [Item]
    /// How many photographs of the preview it was worked out from.
    var photos: Int? = nil
}
