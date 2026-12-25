import XCTest
@testable import Recce

private func gap(_ kind: String, _ title: String, id: String = "g", centre: Bool = false) -> GapItem {
    var json: [String: Any] = ["id": id, "kind": kind, "status": ["state": "open"], "text": ["title": title]]
    if centre { json["region"] = ["centre": [1.0, 2.0, 3.0], "radius": 0.3] }
    return GapItem(json: json)!
}

final class GapShortTests: XCTestCase {
    @MainActor
    func testTheGuideStartsAtTheGapAskedFor() {
        let gaps = [gap("far", "a", id: "a", centre: true), gap("far", "b", id: "b", centre: true)]
        let guide = GapGuide()
        guide.begin(with: gaps, first: "b")
        XCTAssertEqual(guide.target?.id, "b")
        guide.skip(gaps)
        XCTAssertEqual(guide.target?.id, "a")
        // Asked before the list arrives: it is taken when it does.
        guide.begin(with: [], first: "b")
        guide.update(gaps)
        XCTAssertEqual(guide.target?.id, "b")
    }

    func testTheLegendNamesEveryElementOnce() {
        let ids = CaptureLegend.sections.flatMap { $0.1.map(\.id) }
        XCTAssertEqual(Set(ids).count, ids.count)
        for wanted in ["Tracking", "Distance", "ISO", "Shutter", "White balance", "NEXT", "Distance bar",
                       "Triangle arrow, “not shot”", "Double chevron", "Gap tags", "Shading on surfaces", "Ring and %", "Green count", "Yellow count"] {
            XCTAssertTrue(ids.contains(wanted), wanted)
        }
    }
}

@MainActor
final class RunOpeningTests: XCTestCase {
    private struct Refused: Error {}

    func testNoRunIsMadeUntilOneIsAskedForAndThenOnlyOne() async throws {
        let opening = RunOpening()
        var made = 0
        let start: () async throws -> StartedRun = {
            made += 1
            try await Task.sleep(nanoseconds: 20_000_000)
            return StartedRun(runId: "run-\(made)")
        }
        XCTAssertEqual(made, 0)
        async let first = opening.open(start)
        async let second = opening.open(start)
        let both = try await [first.runId, second.runId]
        XCTAssertEqual(both, ["run-1", "run-1"])
        let third = try await opening.open(start)
        XCTAssertEqual(third.runId, "run-1")
        XCTAssertEqual(made, 1)
    }

    func testARefusedRunIsAskedForAgain() async throws {
        let opening = RunOpening()
        do {
            _ = try await opening.open { throw Refused() }
            XCTFail("the refusal was swallowed")
        } catch is Refused {}
        let made = try await opening.open { StartedRun(runId: "run-2") }
        XCTAssertEqual(made.runId, "run-2")
    }

    func testACaptureWithNothingTakenGoesBackWithoutAReportOfItsOwn() {
        XCTAssertEqual(AppState.stageAfterEmptyCapture(hasReport: false), .start)
        XCTAssertEqual(AppState.stageAfterEmptyCapture(hasReport: true), .end)
    }

    /// A run saved by the build before this one still decodes, and one not yet made has no id.
    func testARunStateWithAndWithoutItsRun() throws {
        let saved = #"{"projectID": "p", "projectName": "n", "runID": "run-1", "nextIndex": 3, "acknowledged": [], "withDepth": true}"#
        XCTAssertEqual(try JSONDecoder().decode(RunState.self, from: Data(saved.utf8)).runID, "run-1")
        XCTAssertNil(RunState(projectID: "p", projectName: "n", withDepth: true).runID)
    }
}
