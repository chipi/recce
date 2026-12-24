import UniformTypeIdentifiers
import XCTest
import simd

@testable import Recce

final class UploadBodyTests: XCTestCase {
    func testTheBodyIsOneFilePartAndTheFilesHash() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: dir) }
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        // Larger than one piece, so the copy loop runs more than once.
        let content = Data((0..<(3 << 20) + 7).map { UInt8(truncatingIfNeeded: $0) })
        let source = dir.appendingPathComponent("IMG_0001.DNG")
        try content.write(to: source)
        let body = dir.appendingPathComponent("out/body")
        try UploadBody.write(source: source, filename: "IMG_0001.DNG", index: 4, boundary: "b1", to: body)
        let head = "--b1\r\nContent-Disposition: form-data; name=\"index\"\r\n\r\n4\r\n"
            + "--b1\r\nContent-Disposition: form-data; name=\"file\"; filename=\"IMG_0001.DNG\"\r\n"
            + "Content-Type: image/x-adobe-dng\r\n\r\n"
        let tail = "\r\n--b1\r\nContent-Disposition: form-data; name=\"sha256\"\r\n\r\n\(FrameEncoder.sha256(content))\r\n--b1--\r\n"
        XCTAssertEqual(try Data(contentsOf: body), Data(head.utf8) + content + Data(tail.utf8))
        XCTAssertEqual(UploadBody.contentType(boundary: "b1"), "multipart/form-data; boundary=b1")
    }

    func testAQuoteInAFilenameDoesNotEndIt() {
        let head = String(decoding: UploadBody.header(filename: "a\"b\r\n.jpg", boundary: "b"), as: UTF8.self)
        XCTAssertTrue(head.contains("filename=\"a%22b%0D%0A.jpg\""))
    }
}

final class PickedNameTests: XCTestCase {
    /// The picker gives a file only for the type asked by its own name: a ProRAW original was "not read"
    /// on a phone when asked for as a RAW image in general.
    func testAProRAWOriginalIsAskedForByItsOwnTypeFirstAndItsBytesLast() {
        let ways = PickedName.ways(for: PickedName.dng)
        XCTAssertEqual(ways.first, .dng)
        XCTAssertEqual(ways, [.dng, .raw, .anyImage, .data])
        XCTAssertEqual(PickedName.ways(for: .heic), [.heic, .anyImage, .data])
        XCTAssertEqual(PickedName.ways(for: .jpeg), [.jpeg, .anyImage, .data])
        XCTAssertEqual(PickedName.ways(for: nil), [.anyImage, .data])
    }

    func testWhatCouldNotBeReadSaysItsTypeAndWhy() {
        let failed = PickedName.Unreadable(type: "DNG", reason: "the picker gave no file")
        XCTAssertEqual(failed.localizedDescription, "DNG: the picker gave no file")
    }

    private let dng = UTType("com.adobe.raw-image")!

    func testRawWinsOverTheRenderedPicture() {
        XCTAssertEqual(PickedName.type(from: [.jpeg, dng]), dng)
        XCTAssertEqual(PickedName.type(from: [.heic, .jpeg]), .heic)
        XCTAssertNil(PickedName.type(from: [.movie]))
    }

    func testTheOriginalNameIsKeptAndOtherwiseMadeWithTheTypesExtension() {
        XCTAssertEqual(PickedName.filename(original: "IMG_0042.DNG", type: dng, number: 1), "IMG_0042.DNG")
        XCTAssertEqual(PickedName.filename(original: nil, type: dng, number: 3), "photo-003.dng")
        XCTAssertEqual(PickedName.filename(original: "", type: .heic, number: 12), "photo-012.heic")
        XCTAssertEqual(PickedName.filename(original: "4F2A", type: .jpeg, number: 1), "4F2A.jpeg")
        XCTAssertEqual(PickedName.filename(original: "asset.tmp", type: dng, number: 1), "asset.dng")
        XCTAssertEqual(PickedName.filename(original: nil, type: nil, number: 1), "photo-001.jpg")
    }

    func testFilesOffersRawAndOrdinaryImages() {
        for ext in ["dng", "nef", "arw", "cr3", "jpg", "heic"] {
            let type = UTType(filenameExtension: ext)!
            XCTAssertTrue(AddPhotosView.fileTypes.contains { type.conforms(to: $0) }, ext)
        }
    }
}

/// Answers the upload routes from a script and keeps what was asked.
private final class StudioStub: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var log: [String] = []
    nonisolated(unsafe) private static var respond: (String, Int) -> (Int, String)? = { _, _ in nil }

    static var requests: [String] { lock.withLock { log } }

    static func script(_ answers: @escaping (_ path: String, _ time: Int) -> (Int, String)?) {
        lock.withLock { log = []; respond = answers }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let path = request.url!.path.replacingOccurrences(of: "/api/v1/projects/p/uploads", with: "")
        let answer = Self.lock.withLock { () -> (Int, String)? in
            Self.log.append(path)
            return Self.respond(path, Self.log.filter { $0 == path }.count)
        }
        guard let (status, body) = answer else {
            client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
            return
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

@MainActor
final class PhotoSendingTests: XCTestCase {
    private var dir: URL!
    private let start = (200, #"{"run_id": "r1"}"#)
    private let file = (200, #"{"photo_id": "a.jpg", "sha256": "00", "bytes": 1000000}"#)
    private let finish = (200, #"{"run_id": "r1", "photos": 2}"#)

    override func setUp() async throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: dir) }

    private var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [StudioStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    private func sources(_ count: Int) throws -> [PhotoSource] {
        try (1...count).map { i in
            let url = dir.appendingPathComponent("\(i).jpg")
            try Data([UInt8(i)]).write(to: url)
            return PhotoSource.file(url)
        }
    }

    private func send(_ sources: [PhotoSource], with sending: PhotoSending) async {
        await sending.send(sources, to: "p", client: client, device: "iPhone", workflow: nil)
    }

    func testStartThenEachFileThenFinish() async throws {
        StudioStub.script { [start, file, finish] path, _ in
            path == "" ? start : path == "/r1/files" ? file : finish
        }
        let sending = PhotoSending(delays: [0, 0, 0])
        await send(try sources(3), with: sending)
        XCTAssertEqual(StudioStub.requests, ["", "/r1/files", "/r1/files", "/r1/files", "/r1/finish"])
        XCTAssertEqual(sending.phase, .done)
        XCTAssertEqual(sending.sent, 3)
        XCTAssertEqual(sending.bytes, 3_000_000)
        XCTAssertEqual(sending.problems, [])
    }

    func testAFailingFileIsTriedAgain() async throws {
        StudioStub.script { [start, file, finish] path, time in
            if path == "" { return start }
            if path == "/r1/finish" { return finish }
            return time == 1 ? nil : time == 2 ? (503, "busy") : file
        }
        let sending = PhotoSending(delays: [0, 0, 0])
        await send(try sources(1), with: sending)
        XCTAssertEqual(StudioStub.requests, ["", "/r1/files", "/r1/files", "/r1/files", "/r1/finish"])
        XCTAssertEqual(sending.sent, 1)
        XCTAssertEqual(sending.problems, [])
    }

    func testALostStudioStopsAfterThreeMoreTries() async throws {
        StudioStub.script { [start, finish] path, _ in path == "" ? start : path == "/r1/finish" ? finish : nil }
        let sending = PhotoSending(delays: [0, 0, 0])
        await send(try sources(3), with: sending)
        XCTAssertEqual(StudioStub.requests, [""] + Array(repeating: "/r1/files", count: 4) + ["/r1/finish"])
        XCTAssertEqual(sending.sent, 0)
        XCTAssertTrue(sending.problems.first?.hasPrefix("The Studio is not reachable") == true)
    }

    func testARefusedFileIsNamedAndTheRestGo() async throws {
        StudioStub.script { [start, file, finish] path, time in
            if path == "" { return start }
            if path == "/r1/finish" { return finish }
            return time == 1 ? (422, #"{"detail": "not a photograph"}"#) : file
        }
        let sending = PhotoSending(delays: [0, 0, 0])
        await send(try sources(2), with: sending)
        XCTAssertEqual(StudioStub.requests, ["", "/r1/files", "/r1/files", "/r1/finish"])
        XCTAssertEqual(sending.sent, 1)
        XCTAssertEqual(sending.problems, ["The Studio refused 1.jpg: not a photograph"])
    }

    func testAFileThatCannotBeReadIsSkipped() async throws {
        StudioStub.script { [start, file, finish] path, _ in
            path == "" ? start : path == "/r1/files" ? file : finish
        }
        let sending = PhotoSending(delays: [])
        await send([PhotoSource.file(dir.appendingPathComponent("gone.dng"))] + (try sources(1)), with: sending)
        XCTAssertEqual(StudioStub.requests, ["", "/r1/files", "/r1/finish"])
        XCTAssertEqual(sending.problems, ["gone.dng could not be read."])
    }

    func testCancelCompletesTheFileInFlightThenFinishes() async throws {
        StudioStub.script { [start, file, finish] path, _ in
            path == "" ? start : path == "/r1/files" ? file : finish
        }
        let sending = PhotoSending(delays: [])
        var all = try sources(3)
        let first = all[0]
        all[0] = PhotoSource(label: first.label) {
            await sending.cancel()
            return try await first.open()
        }
        await send(all, with: sending)
        XCTAssertEqual(StudioStub.requests, ["", "/r1/files", "/r1/finish"])
        XCTAssertEqual(sending.sent, 1)
        XCTAssertEqual(sending.phase, .done)
    }

    func testAStudioThatDoesNotStartLeavesTheSheetReady() async throws {
        StudioStub.script { _, _ in (401, #"{"detail": "no"}"#) }
        let sending = PhotoSending(delays: [0])
        await send(try sources(1), with: sending)
        XCTAssertEqual(StudioStub.requests, [""])
        XCTAssertEqual(sending.phase, .ready)
        XCTAssertEqual(sending.problems, ["This phone is no longer paired with the Studio. Pair it again."])
    }

    func testTheProgressAndOutcomeLines() {
        XCTAssertEqual(PhotoSending.progress(sent: 12, total: 40, bytes: 310_000_000), "12 of 40 · 310 MB")
        let said = { (received: Int, total: Int) in
            UploadReport(total: total, received: received).headline(project: "Kitchen")
        }
        XCTAssertEqual(said(40, 40), "40 photographs sent to Kitchen")
        XCTAssertEqual(said(1, 1), "1 photograph sent to Kitchen")
        XCTAssertEqual(said(12, 40), "12 of 40 photographs sent to Kitchen")
        XCTAssertEqual(said(0, 40), "No photographs were sent")
    }

    func testOnlyTheFirstNamesAreSaid() {
        let report = UploadReport(total: 5, notSent: (1...5).map { .init(why: .unreadable, name: "\($0).dng") })
        XCTAssertEqual(report.detail, "Not sent: 5 could not be read (1.dng, 2.dng, 3.dng and 2 more).")
    }
}

final class CaptureHintsTests: XCTestCase {
    private func pose(x: Float = 0, yaw: Float = 0) -> simd_float4x4 {
        var m = simd_float4x4(simd_quatf(angle: yaw * .pi / 180, axis: SIMD3(0, 1, 0)))
        m.columns.3 = SIMD4(x, 0, 0, 1)
        return m
    }

    private func after(_ second: simd_float4x4?) -> CaptureHints.Hint? {
        var h = CaptureHints()
        h.motion(pose: pose(), at: 10)
        h.motion(pose: second, at: 10.1)
        return h.hint(at: 10.1)
    }

    func testTurningOrMovingFastSaysSlower() {
        XCTAssertNil(after(pose(x: 0.05, yaw: 4)))
        XCTAssertEqual(after(pose(yaw: 6)), .slower)
        XCTAssertEqual(after(pose(x: 0.07)), .slower)
        XCTAssertNil(after(nil))
    }

    func testSlowerLastsASecondAndAHalf() {
        var h = CaptureHints()
        h.motion(pose: pose(), at: 10)
        h.motion(pose: pose(yaw: 20), at: 10.1)
        XCTAssertEqual(h.hint(at: 11.5), .slower)
        XCTAssertNil(h.hint(at: 11.7))
    }

    func testAJumpAcrossAPauseOrLostTrackingIsNotSpeed() {
        var h = CaptureHints()
        h.motion(pose: pose(), at: 10)
        h.motion(pose: pose(x: 3), at: 20)
        h.motion(pose: nil, at: 20.1)
        h.motion(pose: pose(x: 6), at: 20.2)
        XCTAssertNil(h.hint(at: 20.2))
    }

    func testOneHeightForThirtyPhotographsIsSaidOnce() {
        var h = CaptureHints()
        for _ in 0..<29 { h.photograph(height: 1.4) }
        XCTAssertNil(h.hint(at: 1))
        h.photograph(height: 1.6)
        XCTAssertEqual(h.hint(at: 2), .height)
        XCTAssertEqual(h.hint(at: 6.9), .height)
        XCTAssertNil(h.hint(at: 7.1))
        h.photograph(height: 1.4)
        XCTAssertNil(h.hint(at: 8))
    }

    func testTwoHeightsSayNothing() {
        var h = CaptureHints()
        for i in 0..<40 { h.photograph(height: i < 15 ? 1.0 : 1.4) }
        XCTAssertNil(h.hint(at: 1))
    }

    func testSlowerComesBeforeHeight() {
        var h = CaptureHints()
        for _ in 0..<30 { h.photograph(height: 1.4) }
        h.motion(pose: pose(), at: 10)
        h.motion(pose: pose(yaw: 20), at: 10.1)
        XCTAssertEqual(h.hint(at: 10.2), .slower)
        XCTAssertEqual(h.hint(at: 12), .height)
    }
}
