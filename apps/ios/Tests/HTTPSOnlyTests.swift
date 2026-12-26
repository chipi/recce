import XCTest
@testable import Recce

/// A Studio is spoken to over HTTPS only. App Transport Security still lets plain HTTP through to local
/// and tailnet addresses (see Config/Info.plist), so these refusals are the app's own.
final class HTTPSOnlyTests: XCTestCase {
    func testABuiltAddressIsAlwaysHTTPS() {
        for typed in ["192.168.1.20:8710", "studio.local:8710", "studio.tail1234.ts.net:8710", "100.64.0.7:8710",
                      "[fd00::1]:8710", "HTTPS://studio.local:8710/"] {
            XCTAssertEqual(StudioClient.apiBase(from: typed)?.scheme?.lowercased(), "https", typed)
        }
    }

    func testAPlainAddressGivesNoURL() {
        for typed in ["http://192.168.1.20:8710", " HTTP://studio.local:8710/ ", "ftp://studio.local", "https://"] {
            XCTAssertNil(StudioClient.apiBase(from: typed), typed)
        }
    }

    func testAPairCodeWithoutAPinIsRefusedInPlainWords() {
        let url = URL(string: "recce://pair?v=1&code=123456&addr=studio.local%3A8710")!
        XCTAssertThrowsError(try PairLink(url: url)) { error in
            XCTAssertEqual(error as? PairLink.Problem, .unencrypted)
            XCTAssertEqual(error.localizedDescription, StudioError.plainHTTPWords)
        }
    }

    @MainActor
    func testATypedPlainAddressIsRefusedBeforeAnythingIsSent() async {
        let app = AppState()
        await app.pair(code: "123456", address: " http://192.168.1.20:8710")
        XCTAssertEqual(app.message, StudioError.plainHTTPWords)
        XCTAssertFalse(app.busy)
        XCTAssertNil(app.pairQuestion)
    }

    /// The configuration the app ships with: no blanket allowance, and only the two tailnet exceptions.
    func testTheAppHasNoBlanketAllowance() throws {
        let ats = try XCTUnwrap(Bundle.main.object(forInfoDictionaryKey: "NSAppTransportSecurity") as? [String: Any])
        XCTAssertNil(ats["NSAllowsArbitraryLoads"])
        XCTAssertEqual(ats["NSAllowsLocalNetworking"] as? Bool, true)
        let domains = try XCTUnwrap(ats["NSExceptionDomains"] as? [String: Any])
        XCTAssertEqual(Set(domains.keys), ["ts.net", "100.64.0.0/10", "fd7a:115c:a1e0::/48"])
    }
}
