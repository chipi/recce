import XCTest
@testable import Recce

final class ReviewRedTests: XCTestCase {
    func testAnAnswerWithoutFilesIsNotArrival() {
        let sent = [LedgerItem(id: "000001.heic", role: .image, bytes: 3, sha256: "abc")]
        XCTAssertNotNil(Ledger.doubt(PhotoAck(photoId: "a", sha256: "abc", files: nil), sent: sent))
    }

    func testARunRecordOfAnEarlierBuildDecodes() throws {
        let old = #"{"projectID": "p", "projectName": "n", "runID": "run-1", "startedAt": 0}"#
        XCTAssertNoThrow(try JSONDecoder().decode(RunRecord.self, from: Data(old.utf8)))
    }

    func testTheAppDeclaresItsPrivacyAndEncryption() {
        XCTAssertNotNil(Bundle.main.url(forResource: "PrivacyInfo", withExtension: "xcprivacy"))
        XCTAssertEqual(Bundle.main.object(forInfoDictionaryKey: "ITSAppUsesNonExemptEncryption") as? Bool, false)
    }
}
