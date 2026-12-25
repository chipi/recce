import XCTest

@testable import Recce

/// The routes a send of videos or an import's workflow touches, answered from a script.
private final class VideoStub: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var log: [String] = []
    nonisolated(unsafe) private static var sentBodies: [[String: Any]] = []
    nonisolated(unsafe) private static var respond: (String) -> (Int, String)? = { _ in nil }

    static var requests: [String] { lock.withLock { log } }
    static var bodies: [[String: Any]] { lock.withLock { sentBodies } }

    static func script(_ answers: @escaping (_ path: String) -> (Int, String)?) {
        lock.withLock { log = []; sentBodies = []; respond = answers }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    private func json() -> [String: Any]? {
        var data = request.httpBody ?? Data()
        if data.isEmpty, let stream = request.httpBodyStream {
            stream.open()
            defer { stream.close() }
            var piece = [UInt8](repeating: 0, count: 4096)
            while true {
                let read = stream.read(&piece, maxLength: piece.count)
                guard read > 0 else { break }
                data.append(contentsOf: piece[0..<read])
            }
        }
        return try? JSONSerialization.jsonObject(with: data) as? [String: Any]
    }

    override func startLoading() {
        let path = request.url!.path.replacingOccurrences(of: "/api/v1/projects/p", with: "")
        let body = json()
        let answer = Self.lock.withLock { () -> (Int, String)? in
            Self.log.append(path)
            if let body { Self.sentBodies.append(body) }
            return Self.respond(path)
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

private func stubbed() -> StudioClient {
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [VideoStub.self]
    return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                        session: URLSession(configuration: config))
}

private let offered = ["iphone", "camera", "action", "dslr"].map { WorkflowChoice(id: $0, name: $0) }

final class WorkflowFitTests: XCTestCase {
    private func files(_ names: String...) -> [PhotoSource] {
        names.map { PhotoSource.file(URL(fileURLWithPath: "/nowhere/\($0)")) }
    }

    func testAllRawIsDSLR() {
        XCTAssertEqual(WorkflowFit.id(for: files("a.DNG", "b.nef", "c.cr3"), offered: offered), "dslr")
    }

    func testMixedAndOrdinaryPicturesAreCameraPhotographs() {
        XCTAssertEqual(WorkflowFit.id(for: files("a.dng", "b.jpg"), offered: offered), "camera")
        XCTAssertEqual(WorkflowFit.id(for: files("a.jpg", "b.HEIC"), offered: offered), "camera")
    }

    func testVideosAreAnActionCamera() {
        XCTAssertEqual(WorkflowFit.id(for: files("a.MP4", "b.mov", "c.m4v"), offered: offered), "action")
    }

    func testNothingPickedChoosesNothing() {
        XCTAssertNil(WorkflowFit.id(for: [], offered: offered))
    }

    func testAStudioWithoutTheWorkflowLeavesTheProjectsOwn() {
        let older = [WorkflowChoice(id: "iphone", name: "iPhone with LiDAR")]
        XCTAssertNil(WorkflowFit.id(for: files("a.jpg"), offered: older))
        XCTAssertNil(WorkflowFit.id(for: files("a.jpg"), offered: []))
    }

    func testTheCaptureWorkflowSaysWhatItIsFor() {
        XCTAssertEqual(WorkflowFit.label(.init(id: "iphone", name: "iPhone with LiDAR")),
                       "iPhone with LiDAR (for capture in the app)")
        XCTAssertEqual(WorkflowFit.label(.init(id: "camera", name: "Camera photographs")), "Camera photographs")
    }

    func testTheUploadAndTheNewProjectCarryTheWorkflow() async throws {
        VideoStub.script { $0 == "/uploads" ? (200, #"{"run_id": "r1"}"#) : (200, #"{"id": "made"}"#) }
        _ = try await stubbed().startUpload(projectID: "p", device: "iPhone", count: 1, workflow: "camera")
        _ = try await stubbed().startUpload(projectID: "p", device: "iPhone", count: 1, workflow: nil)
        _ = try await stubbed().createProject(name: "Kitchen", workflow: "dslr")
        _ = try await stubbed().createProject(name: "Hall")
        let workflows = VideoStub.bodies.map { ($0["workflow"] as? [String: String])?["id"] }
        XCTAssertEqual(workflows, ["camera", nil, "dslr", nil])
    }
}

final class VideoWordsTests: XCTestCase {
    private func report(_ imported: UploadReport.Import, received: Int = 2, total: Int = 2) -> UploadReport {
        var report = UploadReport(total: total)
        report.video = true
        report.received = received
        report.imported = imported
        return report
    }

    func testWhileTheStudioTakesFrames() {
        XCTAssertEqual(report(.pending).headline(project: "Kitchen"), "2 videos sent · the Studio is taking frames")
        XCTAssertNil(report(.pending).detail)
    }

    func testOnceTheRunsAreDone() {
        let done = report(.frames(kept: 312, videos: 2, notes: []))
        XCTAssertEqual(done.headline(project: "Kitchen"), "2 videos · 312 frames kept")
        XCTAssertNil(done.detail)
        XCTAssertFalse(done.troubled)
    }

    func testAVideoTheStudioTookNothingFromIsNamed() {
        let note = UploadReport.VideoNote(name: "b.mov", state: "refused", reason: "not a video that can be read")
        let one = report(.frames(kept: 1, videos: 1, notes: [note]))
        XCTAssertEqual(one.headline(project: "Kitchen"), "1 video · 1 frame kept")
        XCTAssertEqual(one.detail, "No frames from b.mov: not a video that can be read.")
        XCTAssertTrue(one.troubled)
    }

    func testAVideoThatEndsEarlySaysSoOnTheEndLine() {
        let note = UploadReport.VideoNote(name: "a.mov", state: "done_short",
                                          reason: "the video ends early at 00:41 of 01:10")
        let one = report(.frames(kept: 212, videos: 1, notes: [note]), received: 1, total: 1)
        XCTAssertEqual(one.headline(project: "Kitchen"), "1 video · 212 frames kept · the video ends early at 0:41 of 1:10")
        XCTAssertNil(one.detail)
        XCTAssertFalse(one.troubled)
        let two = report(.frames(kept: 500, videos: 2, notes: [note]))
        XCTAssertEqual(two.headline(project: "Kitchen"), "2 videos · 500 frames kept")
        XCTAssertEqual(two.detail, "a.mov: the video ends early at 0:41 of 1:10.")
    }

    func testACancelledOrFailedVideoIsSaidToBeAtTheStudio() {
        let failed = UploadReport.VideoNote(name: "a.mov", state: "failed", reason: "the disk is too full")
        let one = report(.frames(kept: 0, videos: 0, notes: [failed]), received: 1, total: 1)
        XCTAssertEqual(one.detail, "The Studio has the video; its frames were not taken: the disk is too full.")
        let cancelled = UploadReport.VideoNote(name: "b.mov", state: "cancelled")
        let two = report(.frames(kept: 9, videos: 1, notes: [cancelled]))
        XCTAssertEqual(two.detail, "The Studio has b.mov; its frames were not taken: cancelled on the Studio.")
    }

    func testALength() {
        XCTAssertEqual(VideoFile.length(65.4), "1:05")
        XCTAssertEqual(VideoFile.length(3723), "1:02:03")
    }
}

final class VideoRoomTests: XCTestCase {
    private var dir: URL!

    override func setUp() async throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: dir) }

    func testAPickedVideoIsCopiedOnlyWhenThereIsRoom() throws {
        let original = dir.appendingPathComponent("IMG_1.MOV")
        try Data(count: 1000).write(to: original)
        let folder = dir.appendingPathComponent("copy")
        guard case .noRoom(let bytes) = try PickedVideo.take(original, into: folder, free: VideoRoom.margin + 999)
        else { return XCTFail("copied without room") }
        XCTAssertEqual(bytes, 1000)
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.path))
        guard case .copied(let copy) = try PickedVideo.take(original, into: folder, free: VideoRoom.margin + 1000)
        else { return XCTFail("not copied") }
        XCTAssertEqual(copy.lastPathComponent, "IMG_1.MOV")
        XCTAssertTrue(FileManager.default.fileExists(atPath: original.path))
        XCTAssertTrue(VideoRoom.Short(bytes: 1000).localizedDescription.hasPrefix("Not enough free space"))
    }
}

@MainActor
final class VideoSendTests: XCTestCase {
    private var dir: URL!
    private var harnesses: [SendHarness] = []
    private let content = Data((0..<(3 << 20) + 5).map { UInt8(truncatingIfNeeded: $0) })

    override func setUp() async throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: dir)
        harnesses.forEach { $0.remove() }
        harnesses = []
    }

    private func sending() -> SendHarness {
        let made = SendHarness(client: stubbed())
        harnesses.append(made)
        return made
    }

    private func video(_ name: String = "a.mov") throws -> PhotoSource {
        let url = dir.appendingPathComponent(name)
        try content.write(to: url)
        return PhotoSource.file(url)
    }

    /// The Studio as it takes `a.mov`, its run in `state`.
    private func studio(_ state: String, hash: String? = nil) {
        let sha = hash ?? FrameEncoder.sha256(content)
        let size = content.count
        VideoStub.script { path in
            switch path {
            case "/uploads": return (200, #"{"run_id": "r1"}"#)
            case "/uploads/r1/videos":
                return (200, #"{"photo_id": "a.mov", "sha256": "\#(sha)", "bytes": \#(size), "status": "verified"}"#)
            case "/uploads/r1/finish":
                return (200, #"{"run_id": "run-1", "photos": 0, "runs": [{"run_id": "run-1", "found": 0, "video": "a.mov"}], "missing": 0, "refused": []}"#)
            case "":
                return (200, #"{"id": "p", "runs": [{"run_id": "run-1", "import": {"video": {"name": "a.mov", "state": "\#(state)", "kept": 312}}}]}"#)
            default: return (500, "")
            }
        }
    }

    private func answers(finish: String, detail: @escaping () -> (Int, String)? = { (500, "") }) {
        let sha = FrameEncoder.sha256(content)
        VideoStub.script { path in
            switch path {
            case "/uploads": return (200, #"{"run_id": "r1"}"#)
            case "/uploads/r1/videos":
                return (200, #"{"photo_id": "a.mov", "sha256": "\#(sha)", "bytes": 1, "status": "verified"}"#)
            case "/uploads/r1/finish": return (200, finish)
            default: return detail()
            }
        }
    }

    private let oneRun = #"{"photos": 0, "runs": [{"run_id": "run-1", "video": "a.mov"}], "items": [{"index": 1, "name": "a.mov", "status": "verified"}]}"#

    private func run(_ state: String, reason: String = "") -> (Int, String) {
        (200, #"{"runs": [{"run_id": "run-1", "import": {"video": {"name": "a.mov", "state": "\#(state)", "kept": 212, "reason": "\#(reason)"}}}]}"#)
    }

    func testADoneShortRunRemovesTheCopyAndSaysWhereItEnds() async throws {
        let short = run("done_short", reason: "the video ends early at 00:41 of 01:10")
        answers(finish: oneRun) { short }
        let sending = sending()
        await sending.send([try video()])
        XCTAssertFalse(copyExists(sending))
        XCTAssertEqual(sending.report.headline(project: "Kitchen"),
                       "1 video · 212 frames kept · the video ends early at 0:41 of 1:10")
    }

    func testACancelledRunKeepsTheCopyAndNothingIsSentAgain() async throws {
        let cancelled = run("cancelled", reason: "stopped by the owner")
        answers(finish: oneRun) { cancelled }
        let sending = sending()
        await sending.send([try video()])
        XCTAssertTrue(copyExists(sending))
        XCTAssertEqual(sending.report.detail, "The Studio has the video; its frames were not taken: stopped by the owner.")
        sending.coordinator.resume()
        await sending.run()
        XCTAssertEqual(sending.transport.handed.count, 1)
    }

    func testAVideoTheStudioCannotReadKeepsItsCopyAndTheOriginal() async throws {
        answers(finish: #"{"photos": 0, "runs": [], "items": [{"index": 1, "name": "a.mov", "status": "rejected", "reason": "not a video that can be read"}]}"#)
        let sending = sending()
        let source = try video()
        await sending.send([source])
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "No videos were taken")
        XCTAssertEqual(sending.report.detail,
                       "The Studio could not read 1 and keeps it: 1 (not a video that can be read) (a.mov).")
        XCTAssertTrue(copyExists(sending))
        XCTAssertFalse(sending.record?.awaitingFrames ?? true)
        XCTAssertEqual(try Data(contentsOf: dir.appendingPathComponent("a.mov")), content)
    }

    func testARejectedVideoDoesNotBorrowTheRunOfAnotherOfItsName() async throws {
        let done = run("done")
        let items = #"[{"index": 1, "name": "a.mov", "status": "rejected", "reason": "x"}, {"index": 2, "name": "a.mov", "status": "verified"}]"#
        answers(finish: #"{"photos": 0, "runs": [{"run_id": "run-1", "video": "a.mov"}], "items": \#(items)}"#) { done }
        let sending = sending()
        let source = try video()
        await sending.send([source, source])
        XCTAssertEqual(sending.store.copies().map(\.index), [1])
    }

    func testTheWaitOutlastsAStudioRestart() async throws {
        var asked = 0
        let reading = run("reading"), done = run("done")
        answers(finish: oneRun) {
            asked += 1
            // Still reading, then away for longer than there are looks, then back.
            return asked == 1 ? reading : asked < 6 ? nil : done
        }
        let sending = sending()
        await sending.send([try video()])
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "1 video · 212 frames kept")
        XCTAssertFalse(copyExists(sending))
    }

    func testAStudioAwayForLongLeavesTheVideoWaitingAndItIsAskedAgain() async throws {
        answers(finish: oneRun) { nil }
        let sending = sending()
        await sending.send([try video()])
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "1 video sent · the Studio is taking frames")
        XCTAssertTrue(copyExists(sending))
        let done = run("done")
        answers(finish: oneRun) { done }
        sending.coordinator.resume()
        await sending.coordinator.settle()
        XCTAssertFalse(copyExists(sending))
    }

    func testPairedAgainMidSendEndsItWithALine() async throws {
        studio("reading")
        let sending = sending()
        await sending.start([try video()])
        sending.client.token = "another"
        sending.coordinator.resume()
        await sending.coordinator.settle()
        XCTAssertEqual(sending.record?.isDone, true)
        XCTAssertEqual(sending.report.detail?.hasPrefix("This phone was paired again during this send"), true)
        XCTAssertTrue(sending.transport.pending.isEmpty)
        XCTAssertEqual(VideoStub.requests, ["/uploads"])
        XCTAssertTrue(copyExists(sending))
    }

    func testAFileArrivingWhileTheFinishRunsIsNotARejection() async throws {
        VideoStub.script { path in
            switch path {
            case "/uploads": return (200, #"{"run_id": "r1"}"#)
            case "/uploads/r1/videos": return (409, #"{"detail": "the upload is being finished: send this in a new one"}"#)
            case "/uploads/r1/finish?": return (500, "")
            default: return (200, #"{"photos": 0, "runs": [], "items": [{"index": 1, "name": "a.mov", "status": "missing"}]}"#)
            }
        }
        let sending = sending()
        await sending.send([try video()])
        XCTAssertEqual(sending.record?.items.first?.state, .failed(.missing))
        XCTAssertNil(sending.record?.problem)
        XCTAssertEqual(sending.report.detail, "Not sent: 1 did not arrive (a.mov).")
        XCTAssertTrue(copyExists(sending))
    }

    private func copyExists(_ sending: SendHarness) -> Bool {
        sending.store.copies().contains {
            FileManager.default.fileExists(atPath: sending.store.body(sendID: $0.sendID, index: $0.index, video: true).path)
        }
    }

    func testAVideoGoesToTheVideosRouteFromAFileWithItsHash() async throws {
        studio("reading")
        let sending = sending()
        await sending.start([try video()])
        let job = try XCTUnwrap(sending.transport.handed.first)
        XCTAssertEqual(job.url.path, "/api/v1/projects/p/uploads/r1/videos")
        XCTAssertEqual(job.body.deletingLastPathComponent().lastPathComponent, "videos")
        let body = try Data(contentsOf: job.body)
        XCTAssertNotNil(body.range(of: content))
        XCTAssertNotNil(body.range(of: Data("name=\"sha256\"\r\n\r\n\(FrameEncoder.sha256(content))".utf8)))
        XCTAssertEqual(sending.record?.isVideo, true)
    }

    func testTheCopyStaysUntilTheRunIsDone() async throws {
        studio("reading")
        let sending = sending()
        await sending.send([try video()])
        XCTAssertTrue(copyExists(sending))
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "1 video sent · the Studio is taking frames")
        sending.coordinator.acknowledge()
        XCTAssertNotNil(sending.record)

        studio("done")
        sending.coordinator.resume()
        await sending.coordinator.settle()
        XCTAssertFalse(copyExists(sending))
        XCTAssertEqual(sending.store.copies(), [])
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "1 video · 312 frames kept")
    }

    func testARunThatFailedKeepsTheCopy() async throws {
        studio("failed")
        let sending = sending()
        await sending.send([try video()])
        XCTAssertTrue(copyExists(sending))
        XCTAssertTrue(sending.report.troubled)
    }

    func testAnAnswerWithAnotherHashKeepsTheCopy() async throws {
        studio("done", hash: "00")
        let sending = sending()
        await sending.send([try video()])
        XCTAssertTrue(copyExists(sending))
    }

    func testAForgottenUploadKeepsTheCopy() async throws {
        VideoStub.script { $0 == "/uploads" ? (200, #"{"run_id": "r1"}"#) : (404, #"{"detail": "no such upload"}"#) }
        let sending = sending()
        await sending.send([try video()])
        XCTAssertEqual(sending.record?.outcome, .gone)
        XCTAssertTrue(copyExists(sending))
        sending.coordinator.acknowledge()
        XCTAssertNil(sending.record)
        XCTAssertTrue(copyExists(sending))
        XCTAssertEqual(sending.coordinator.keptVideos.count, 1)
        sending.coordinator.deleteKeptVideos()
        XCTAssertFalse(copyExists(sending))
    }

    func testAStudioWithoutTheRouteSaysSoAndKeepsTheCopy() async throws {
        VideoStub.script { path in
            if path == "/uploads" { return (200, #"{"run_id": "r1"}"#) }
            return path == "/uploads/r1/videos" ? (404, #"{"detail": "Not Found"}"#) : (422, #"{"detail": "empty"}"#)
        }
        let sending = sending()
        await sending.send([try video()])
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "No videos were sent")
        XCTAssertEqual(sending.report.detail, "This Studio does not take videos. Update it. Not sent: 1.")
        XCTAssertTrue(copyExists(sending))
    }

    func testTheSendSurvivesARelaunchMidVideo() async throws {
        studio("done")
        let sending = sending()
        await sending.start([try video()])
        let task = try XCTUnwrap(sending.transport.pending.first).task
        let pending = sending.transport.pending
        await sending.relaunch(surviving: [task])
        XCTAssertEqual(sending.record?.items.first?.state, .uploading(task.id))
        XCTAssertTrue(copyExists(sending))
        sending.transport.onComplete?(pending[0].task, .answer(200, Data(
            #"{"photo_id": "a.mov", "sha256": "\#(FrameEncoder.sha256(content))", "bytes": 1, "status": "verified"}"#.utf8)))
        await sending.coordinator.settle()
        XCTAssertEqual(sending.report.headline(project: "Kitchen"), "1 video · 312 frames kept")
        XCTAssertFalse(copyExists(sending))
    }

    func testACopyOfAnEarlierSendIsRemovedOnceItsRunIsDone() async throws {
        studio("reading")
        let sending = sending()
        await sending.send([try video()])
        sending.coordinator.discard()
        XCTAssertTrue(copyExists(sending))
        studio("done")
        await sending.relaunch()
        XCTAssertFalse(copyExists(sending))
    }

    func testCancelRemovesTheCopyOfAVideoNotSent() async throws {
        studio("reading")
        let sending = sending()
        await sending.start([try video()])
        sending.coordinator.cancel()
        await sending.run()
        XCTAssertFalse(copyExists(sending))
    }

    func testNoRoomIsSaidAndNothingIsWritten() async throws {
        studio("reading")
        let sending = sending()
        sending.free = VideoRoom.margin + 10
        await sending.send([try video()])
        XCTAssertTrue(sending.transport.handed.isEmpty)
        XCTAssertFalse(copyExists(sending))
        XCTAssertEqual(sending.report.detail, "Not enough free space on this phone to prepare a video. Not sent: 1.")
    }

    func testAVideoWhoseSizeIsKnownOnlyOnceOpenedIsCheckedThen() async throws {
        studio("reading")
        let sending = sending()
        sending.free = VideoRoom.margin + 80_000_000
        let url = dir.appendingPathComponent("big.mov")
        FileManager.default.createFile(atPath: url.path, contents: nil)
        try FileHandle(forWritingTo: url).truncate(atOffset: 500_000_000)
        var source = PhotoSource(label: "Video 1") { OutgoingFile(url: url, filename: "big.mov") }
        source.video = true
        await sending.send([source])
        XCTAssertTrue(sending.transport.handed.isEmpty)
        XCTAssertFalse(copyExists(sending))
        XCTAssertTrue(sending.record?.problem?.hasPrefix("Not enough free space on this phone for this video") == true)
    }
}
