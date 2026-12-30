import WebKit
import XCTest
@testable import Recce

final class ResultsTests: XCTestCase {
    private let pin = "sha256/D7IGSVKRn4W2Eisy2pZCzTwuuoyQMHUNlE7wPGeBPjI="
    private let other = "sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="

    private func site(_ base: String = "https://Studio.local:8710/api/v1", token: String = "t0k",
                      pin: String? = nil) throws -> ResultsSite {
        try XCTUnwrap(ResultsSite(apiBase: XCTUnwrap(URL(string: base)), token: token, pin: pin))
    }

    private func url(_ s: String) -> URL { URL(string: s)! }

    func testTheSharedPinCheckTakesThePinnedKeyOnly() {
        for trustFirst in [true, false] {
            XCTAssertTrue(Pin.accepts(presented: pin, expected: pin, trustFirst: trustFirst))
            XCTAssertFalse(Pin.accepts(presented: other, expected: pin, trustFirst: trustFirst))
            XCTAssertFalse(Pin.accepts(presented: nil, expected: pin, trustFirst: trustFirst))
            XCTAssertFalse(Pin.accepts(presented: nil, expected: nil, trustFirst: trustFirst))
        }
    }

    func testWithoutAPinOnlyPairingTakesTheFirstKey() {
        XCTAssertTrue(Pin.accepts(presented: pin, expected: nil, trustFirst: true))
        XCTAssertFalse(Pin.accepts(presented: pin, expected: nil, trustFirst: false))
    }

    func testThePageOfAProject() throws {
        XCTAssertEqual(try site().page(projectID: "prj-abc")?.absoluteString,
                       "https://studio.local:8710/phone/projects/prj-abc")
        XCTAssertEqual(try site().page(projectID: "../x")?.absoluteString,
                       "https://studio.local:8710/phone/projects/%2E%2E%2Fx")
        XCTAssertNil(try site().page(projectID: ""))
        let plan = try XCTUnwrap(try site().page(projectID: "prj-abc", plan: true))
        XCTAssertTrue(plan.path.hasSuffix("/phone/projects/prj-abc/plan"))
        XCTAssertFalse(try site().leftPhonePages(plan))
    }

    func testNavigationStaysOnThePhonesPagesAndTheAPI() throws {
        let site = try site()
        XCTAssertTrue(site.allows(url("https://studio.local:8710/phone/projects/prj-abc")))
        XCTAssertTrue(site.allows(url("https://STUDIO.local:8710/api/v1/projects")))
        for refused in [
            "https://elsewhere.example/phone/projects/prj-abc",
            "https://studio.local:9999/phone/projects/prj-abc",
            "http://studio.local:8710/phone/projects/prj-abc",
            "https://someone@studio.local:8710/phone/projects/prj-abc",
            "https://studio.local:8710/",
            "https://studio.local:8710/projects/prj-abc",
            "https://studio.local:8710/settings",
            "https://studio.local:8710/phone/../settings",
            "mailto:someone@example.com",
            "recce://pair?v=1",
            "about:blank",
        ] {
            XCTAssertFalse(site.allows(url(refused)), refused)
        }
    }

    func testAScriptsChangeOfAddressAwayFromThePhonesPagesIsSeen() throws {
        let site = try site()
        XCTAssertFalse(site.leftPhonePages(url("https://studio.local:8710/phone/projects/prj-abc")))
        XCTAssertTrue(site.leftPhonePages(url("https://studio.local:8710/projects")))
        XCTAssertTrue(site.leftPhonePages(url("https://studio.local:8710/")))
        // The API is read by the page, never shown in its place.
        XCTAssertTrue(site.leftPhonePages(url("https://studio.local:8710/api/v1/projects")))
        XCTAssertTrue(site.leftPhonePages(url("https://elsewhere.example/phone/x")))
    }

    @MainActor
    func testAPushStateAwayFromThePhonesPagesIsCaughtInAWebView() async throws {
        let site = try site()
        let web = WKWebView()
        let loaded = Loaded()
        web.navigationDelegate = loaded
        web.loadHTMLString("<p>page</p>", baseURL: site.page(projectID: "prj-abc"))
        await fulfillment(of: [loaded.done], timeout: 30)
        let left = expectation(description: "left the phone's pages")
        left.assertForOverFulfill = false
        var told = false
        let watch = site.watch(web) {
            told = true
            left.fulfill()
        }
        _ = try await web.evaluateJavaScript("history.pushState(null, '', '/phone/projects/prj-other'); 1")
        XCTAssertFalse(told)
        _ = try await web.evaluateJavaScript("history.pushState(null, '', '/projects'); 1")
        await fulfillment(of: [left], timeout: 10)
        watch.invalidate()
    }

    func testTheOriginDropsADefaultPortAndBracketsAnAddress() throws {
        XCTAssertEqual(try site("https://studio.local:443/api/v1").origin, "https://studio.local")
        XCTAssertEqual(try site("https://[fd00::1]:8710/api/v1").origin, "https://[fd00::1]:8710")
        XCTAssertNil(ResultsSite(apiBase: URL(string: "http://studio.local:8710/api/v1")!, token: "t", pin: nil))
    }

    func testTheTokenScriptNamesTheOriginAndCannotBeBrokenOutOf() throws {
        let script = try site(token: "a\"b'c").tokenScript
        XCTAssertTrue(script.hasPrefix("if (location.origin === \"https:\\/\\/studio.local:8710\")"), script)
        XCTAssertTrue(script.contains("localStorage.setItem('recce.studio.token', \"a\\\"b'c\");"), script)
    }

    func testTheResultsEntryFollowsTheProjectsSummary() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        func entry(_ extra: String) throws -> ResultsEntry {
            let json = #"{"id": "p", "name": "Boat", "photo_count": 3\#(extra)}"#
            return ResultsEntry(try decoder.decode(ProjectSummary.self, from: Data(json.utf8)))
        }
        XCTAssertEqual(try entry(#", "has_full_pass": true"#), .open)
        XCTAssertEqual(try entry(#", "has_full_pass": false"#), .noFullPass)
        XCTAssertEqual(try entry(""), .noFullPass)
    }
}

private final class Loaded: NSObject, WKNavigationDelegate {
    let done = XCTestExpectation(description: "loaded")

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { done.fulfill() }
}
