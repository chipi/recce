import XCTest
@testable import Recce

@MainActor
final class DemoTests: XCTestCase {
    func testTheSampleReadsAndItsModelIsWhole() throws {
        let demo = try DemoStudio()
        XCTAssertTrue(demo.model.isWhole)
        XCTAssertEqual(demo.sample.project.hasFullPass, true)
        XCTAssertNotNil(demo.sample.phone.pass)
        XCTAssertFalse(demo.sample.limits.isEmpty)
        XCTAssertNotNil(UIImage(data: try demo.model.picture()))
    }

    func testTheSamplesScreenShowsItsResults() throws {
        let sample = try DemoStudio().sample
        let blocks = ProjectBlocks(project: sample.project, detail: sample.detail, phone: sample.phone,
                                   size: sample.scale, send: nil, waiting: [], keptVideos: (0, 0), reachable: true)
        guard case .view(let line, let made, let outOfDate) = blocks.results else { return XCTFail("no results") }
        XCTAssertEqual(line, "46 of 48 photographs placed · size from the phone's positions")
        XCTAssertNotNil(made)
        XCTAssertNil(outOfDate)
    }

    func testTheDemoHasNoClientAndOneProjectAndLeavingItForgetsIt() throws {
        let app = AppState()
        try XCTSkipIf(app.isPaired, "a paired phone has no demo")
        let before = (app.project, OpenProject.restored())
        app.enterDemo()
        XCTAssertTrue(app.isDemo)
        XCTAssertNil(app.client)
        XCTAssertNil(app.resultsSite)
        XCTAssertNotNil(app.studio)
        XCTAssertTrue(app.queue is DemoQueue)
        XCTAssertEqual(app.projects.map(\.id), ["demo-sample"])
        app.enter(app.projects[0])
        XCTAssertEqual(OpenProject.restored(), before.1)
        app.leaveDemo()
        XCTAssertFalse(app.isDemo)
        XCTAssertEqual(app.stage, .pair)
        XCTAssertTrue(app.queue === Sends.queue)
        XCTAssertEqual(app.project, before.0)
        XCTAssertTrue(app.projects.isEmpty)
        XCTAssertTrue(app.path.isEmpty)
    }

    func testADemoCaptureKeepsAndSendsNothing() async throws {
        let app = AppState()
        try XCTSkipIf(app.isPaired, "a paired phone has no demo")
        app.enterDemo()
        defer { app.leaveDemo() }
        app.enter(app.projects[0])
        await app.startCapture()
        XCTAssertEqual(app.stage, .capture)
        let runID = try await app.openRun()
        XCTAssertTrue(runID.hasPrefix("demo-"))
        XCTAssertNil(RunRecord.load(runID: runID))

        let index = try XCTUnwrap(app.takeIndex())
        let dir = QueuedPhoto.dir(runID: runID, index: index)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let photo = QueuedPhoto(dir: dir, index: index, format: .jpeg)
        try Data([0xff, 0xd8]).write(to: photo.imageURL)
        app.queue.enqueue(photo)
        XCTAssertFalse(FileManager.default.fileExists(atPath: QueuedPhoto.root(runID: runID).path))
        XCTAssertEqual(app.queue.waiting, 0)

        await app.endRun(dropUnsent: false)
        XCTAssertEqual(app.stage, .end)
        XCTAssertEqual(app.summary?.taken, 1)
        XCTAssertEqual(app.summary?.sending, 0)
        XCTAssertNil(UserDefaults.standard.data(forKey: Prefs.runKey))
    }
}
