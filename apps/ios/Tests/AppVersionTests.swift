import XCTest
@testable import Recce

final class AppVersionTests: XCTestCase {
    func testABuildThatNamesNoSourceShowsNone() {
        XCTAssertEqual(AppVersion.line(version: "0.2", build: "2", source: ""), "Recce 0.2 (2)")
    }

    func testTheSourceFollowsTheVersion() {
        XCTAssertEqual(AppVersion.line(version: "0.2", build: "2", source: "v0.2.0"), "Recce 0.2 (2) · v0.2.0")
        XCTAssertEqual(AppVersion.line(version: "0.2", build: "2", source: "v0.2.0-3-gdf30455"),
                       "Recce 0.2 (2) · v0.2.0-3-gdf30455")
    }

    /// The hosted tests read the app's own bundle: the plist's keys reach it.
    func testTheBuiltAppNamesItsVersion() {
        XCTAssertNotNil(Bundle.main.object(forInfoDictionaryKey: "RecceSource"))
        XCTAssertTrue(AppVersion.current.range(of: #"^Recce \d+\.\d+ \(\d+\)"#, options: .regularExpression) != nil,
                      AppVersion.current)
    }
}
