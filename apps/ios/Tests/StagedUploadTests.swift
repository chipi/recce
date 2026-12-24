import XCTest

@testable import Recce

/// The Studio's staged-upload routes and the project the import lands in, answered from a script.
private final class UploadStub: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var log: [String] = []
    nonisolated(unsafe) private static var places: [String] = []
    nonisolated(unsafe) private static var respond: (String, Int) -> (Int, String)? = { _, _ in nil }

    static var requests: [String] { lock.withLock { log } }
    /// The `index` field of every file sent, "none" where there is none.
    static var indices: [String] { lock.withLock { places } }

    static func script(_ answers: @escaping (_ path: String, _ time: Int) -> (Int, String)?) {
        lock.withLock { log = []; places = []; respond = answers }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    private func sentBody() -> String {
        if let body = request.httpBody { return String(decoding: body, as: UTF8.self) }
        guard let stream = request.httpBodyStream else { return "" }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var piece = [UInt8](repeating: 0, count: 4096)
        while true {
            let read = stream.read(&piece, maxLength: piece.count)
            guard read > 0 else { break }
            data.append(contentsOf: piece[0..<read])
        }
        return String(decoding: data, as: UTF8.self)
    }

    override func startLoading() {
        var path = request.url!.path.replacingOccurrences(of: "/api/v1/projects/p", with: "")
        if let query = request.url!.query { path += "?" + query }
        let body = path.hasSuffix("/files") ? sentBody() : nil
        let answer = Self.lock.withLock { () -> (Int, String)? in
            Self.log.append(path)
            if let body {
                let after = body.components(separatedBy: "name=\"index\"\r\n\r\n")
                Self.places.append(after.count > 1 ? after[1].components(separatedBy: "\r\n")[0] : "none")
            }
            return Self.respond(path, Self.log.filter { $0 == path }.count)
        }
        guard let (status, text) = answer else {
            client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
            return
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(text.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

private enum Say {
    static let start = (200, #"{"run_id": "r1"}"#)
    static let file = (200, #"{"photo_id": "a.jpg", "sha256": "00", "bytes": 10}"#)

    static func finish(_ photos: Int, missing: Int = 0) -> (Int, String) {
        (200, #"{"run_id": "run-1", "photos": \#(photos), "runs": [{"run_id": "run-1", "found": \#(photos)}], "missing": \#(missing), "refused": []}"#)
    }

    static func imported(_ stored: Int, duplicates: Int = 0, unreadable: [String] = [],
                         failed: [String] = []) -> (Int, String) {
        let names = { (all: [String]) in all.map { "\"\($0)\"" }.joined(separator: ",") }
        return (200, #"{"id": "p", "runs": [{"run_id": "run-1", "ended_at": "2026-12-24T10:00:00Z", "import": {"found": 9, "stored": \#(stored), "duplicates": \#(duplicates), "unreadable": \#(unreadable.count), "failed": \#(failed.count), "unreadable_names": [\#(names(unreadable))], "failed_names": [\#(names(failed))]}}]}"#)
    }

    static func missing(_ indices: [Int], of declared: Int) -> (Int, String) {
        (409, #"{"detail": {"message": "\#(indices.count) of \#(declared) photographs have not arrived", "declared": \#(declared), "received": \#(declared - indices.count), "missing": \#(indices.count), "missing_indices": \#(indices)}}"#)
    }
}

private let upload = "/uploads"
private let files = "/uploads/r1/files"
private let finish = "/uploads/r1/finish"
private let partial = "/uploads/r1/finish?partial=true"
private let detail = ""

@MainActor
final class StagedUploadTests: XCTestCase {
    private var dir: URL!

    override func setUp() async throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: dir) }

    private var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [UploadStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    private func sources(_ count: Int) throws -> [PhotoSource] {
        try (1...count).map { i in
            let url = dir.appendingPathComponent("\(i).jpg")
            try Data([65]).write(to: url)
            return PhotoSource.file(url)
        }
    }

    private func sending() -> PhotoSending { PhotoSending(delays: [0, 0, 0], checks: [0, 0]) }

    private func send(_ sources: [PhotoSource], with sending: PhotoSending) async {
        await sending.send(sources, to: "p", client: client, device: "iPhone", workflow: nil)
    }

    func testEachFileCarriesItsPlaceInTheBatch() async throws {
        UploadStub.script { path, _ in
            path == upload ? Say.start : path == files ? Say.file : path == detail ? Say.imported(2) : Say.finish(2, missing: 1)
        }
        await send([PhotoSource.file(dir.appendingPathComponent("gone.dng"))] + (try sources(2)), with: sending())
        XCTAssertEqual(UploadStub.indices, ["2", "3"])
    }

    func testCancelFinishesPartialAndSaysSo() async throws {
        UploadStub.script { path, _ in
            path == upload ? Say.start : path == files ? Say.file : path == detail ? Say.imported(1) : Say.finish(1, missing: 2)
        }
        let sending = sending()
        var all = try sources(3)
        let first = all[0]
        all[0] = PhotoSource(label: first.label) {
            await sending.cancel()
            return try await first.open()
        }
        await send(all, with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, partial, detail])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "1 of 3 photographs sent to Kitchen")
        XCTAssertEqual(sending.detail, "Not sent: 2 cancelled.")
    }

    func testMissingFilesAreSentAgainOnceAndFinished() async throws {
        UploadStub.script { path, time in
            if path == upload { return Say.start }
            if path == files { return Say.file }
            if path == detail { return Say.imported(3) }
            return time == 1 ? Say.missing([2], of: 3) : Say.finish(3)
        }
        let sending = sending()
        await send(try sources(3), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files, files, finish, files, finish, detail])
        XCTAssertEqual(UploadStub.indices, ["1", "2", "3", "2"])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "3 photographs sent to Kitchen")
        XCTAssertNil(sending.detail)
    }

    func testStillMissingFinishesPartial() async throws {
        UploadStub.script { path, _ in
            if path == upload { return Say.start }
            if path == files { return Say.file }
            if path == detail { return Say.imported(2) }
            return path == finish ? Say.missing([2], of: 3) : Say.finish(2, missing: 1)
        }
        let sending = sending()
        await send(try sources(3), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files, files, finish, files, finish, partial, detail])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "2 of 3 photographs sent to Kitchen")
        XCTAssertEqual(sending.detail, "Not sent: 1 did not arrive (2.jpg).")
    }

    func testAResendThatFailsBlamesOnlyThatFile() async throws {
        UploadStub.script { path, time in
            if path == upload { return Say.start }
            if path == detail { return Say.imported(2) }
            if path == files { return time == 4 ? (413, #"{"detail": "2.jpg is larger than 200 MB"}"#) : Say.file }
            return path == finish ? Say.missing([2, 3], of: 3) : Say.finish(2)
        }
        let sending = sending()
        await send(try sources(3), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files, files, finish, files, files, partial, detail])
        XCTAssertEqual(sending.sent, 2)
        XCTAssertEqual(sending.detail, "Not sent: 1 over 200 MB (2.jpg).")
    }

    func testAFileTooLargeDoesNotStopTheRest() async throws {
        UploadStub.script { path, time in
            if path == upload { return Say.start }
            if path == detail { return Say.imported(2) }
            if path == files { return time == 2 ? (413, #"{"detail": "2.jpg is larger than 200 MB"}"#) : Say.file }
            return Say.finish(2)
        }
        let sending = sending()
        await send(try sources(3), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files, files, partial, detail])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "2 of 3 photographs sent to Kitchen")
        XCTAssertEqual(sending.detail, "Not sent: 1 over 200 MB (2.jpg).")
    }

    func testAFullDiskStopsAndKeepsWhatWasSent() async throws {
        UploadStub.script { path, time in
            if path == upload { return Say.start }
            if path == detail { return Say.imported(1) }
            if path == files { return time == 1 ? Say.file : (507, #"{"detail": "the Studio's disk is full"}"#) }
            return Say.finish(1, missing: 2)
        }
        let sending = sending()
        await send(try sources(3), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload] + Array(repeating: files, count: 5) + [partial, detail])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "1 of 3 photographs sent to Kitchen")
        XCTAssertEqual(sending.detail, "The Studio's disk is full. Not sent: 2.")
    }

    func testAForgottenUploadStopsAndClaimsNothing() async throws {
        UploadStub.script { path, time in
            if path == upload { return Say.start }
            if path == files { return time == 1 ? Say.file : (404, #"{"detail": "no such upload"}"#) }
            return Say.finish(1)
        }
        let sending = sending()
        await send(try sources(3), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "No photographs were sent")
        XCTAssertEqual(sending.detail, "The Studio no longer has this upload: send again.")
    }

    func testAForgottenUploadAtTheFinishClaimsNothing() async throws {
        UploadStub.script { path, _ in
            path == upload ? Say.start : path == files ? Say.file : (404, #"{"detail": "no such upload"}"#)
        }
        let sending = sending()
        await send(try sources(2), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files, finish])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "No photographs were sent")
        XCTAssertEqual(sending.detail, "The Studio no longer has this upload: send again.")
    }

    func testAProjectTheStudioDoesNotFindAtTheStart() async throws {
        UploadStub.script { _, _ in (404, #"{"detail": "no project p"}"#) }
        let sending = sending()
        await send(try sources(1), with: sending)
        XCTAssertEqual(sending.phase, .ready)
        XCTAssertEqual(sending.problems, ["The Studio no longer has this upload: send again."])
    }

    func testAFinishTheStudioRefusesClaimsNothing() async throws {
        UploadStub.script { path, _ in
            path == upload ? Say.start : path == files ? Say.file
                : (409, #"{"detail": "an import is already running for this project"}"#)
        }
        let sending = sending()
        await send(try sources(2), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files, finish])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "The Studio confirmed no photographs")
        XCTAssertEqual(sending.detail, "The Studio did not close the upload. The Studio answers 409: an import is already running for this project")
    }

    func testTheResultIsWhatTheStudioImported() async throws {
        UploadStub.script { path, _ in
            if path == upload { return Say.start }
            if path == files { return Say.file }
            if path == detail { return Say.imported(2, duplicates: 1, unreadable: ["4.jpg"], failed: ["5.jpg"]) }
            return Say.finish(5)
        }
        let sending = sending()
        await send(try sources(5), with: sending)
        XCTAssertEqual(sending.headline(project: "Kitchen"), "2 of 5 photographs sent to Kitchen")
        XCTAssertEqual(sending.detail, "1 already in the project; 1 the Studio could not read (4.jpg); 1 the Studio could not store (5.jpg).")
    }

    func testNothingNewIsSaidSo() async throws {
        UploadStub.script { path, _ in
            path == upload ? Say.start : path == files ? Say.file : path == detail ? Say.imported(0, duplicates: 2) : Say.finish(2)
        }
        let sending = sending()
        await send(try sources(2), with: sending)
        XCTAssertEqual(sending.headline(project: "Kitchen"), "No new photographs for Kitchen")
        XCTAssertEqual(sending.detail, "2 already in the project.")
    }

    func testAnImportNotYetConfirmedIsSaidSo() async throws {
        UploadStub.script { path, _ in
            if path == upload { return Say.start }
            if path == files { return Say.file }
            if path == detail { return (200, #"{"id": "p", "runs": [{"run_id": "run-1", "ended_at": null}]}"#) }
            return Say.finish(2)
        }
        let sending = sending()
        await send(try sources(2), with: sending)
        XCTAssertEqual(UploadStub.requests, [upload, files, files, finish, detail, detail])
        XCTAssertEqual(sending.headline(project: "Kitchen"), "2 photographs sent to Kitchen")
        XCTAssertEqual(sending.detail, "The Studio has not confirmed the import yet.")
    }
}
