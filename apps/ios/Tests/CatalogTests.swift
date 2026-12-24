import XCTest

@testable import Recce

/// Answers GET /catalogs with what the test sets.
private final class CatalogStub: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var answer: (Int, String) = (200, "{}")

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let found = request.url!.path == "/api/v1/catalogs"
        let (status, body) = found ? Self.answer : (500, "")
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

final class CatalogRouteTests: XCTestCase {
    private var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [CatalogStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    func testTheOpenCatalogIsReadFromTheFullAnswer() async throws {
        CatalogStub.answer = (200, """
        {"open": "cat-b", "catalogs": [
         {"id": "cat-a", "name": "Default", "path": "/p", "exists": true, "open": false, "projects": 3, "bytes": 10,
          "disk": {"free_bytes": 1, "total_bytes": 2}},
         {"id": "cat-b", "name": "Weddings", "path": "/w", "exists": false, "open": true, "projects": null,
          "bytes": null, "disk": null}]}
        """)
        let open = try await client.catalogs()
        XCTAssertEqual(open, OpenCatalog(id: "cat-b", name: "Weddings"))
    }

    func testOnlyTheIdAndNameAreNeeded() async throws {
        CatalogStub.answer = (200, #"{"open": "cat-a", "catalogs": [{"id": "cat-a", "name": "Default"}]}"#)
        let open = try await client.catalogs()
        XCTAssertEqual(open?.name, "Default")
    }

    func testAStudioWithoutCatalogsAnswersNone() async throws {
        CatalogStub.answer = (404, #"{"detail": "Not Found"}"#)
        let open = try await client.catalogs()
        XCTAssertNil(open)
    }

    func testAnyOtherRefusalIsAnError() async {
        CatalogStub.answer = (401, #"{"detail": "no"}"#)
        do {
            _ = try await client.catalogs()
            XCTFail("expected an error")
        } catch {
            XCTAssertEqual((error as? StudioError)?.isAuth, true)
        }
    }
}

final class CatalogEventTests: XCTestCase {
    func testCatalogOpenedIsReadFromTheStudiosStream() {
        var parser = EventParser()
        XCTAssertNil(parser.feed("id: 3"))
        XCTAssertNil(parser.feed("event: catalog_opened"))
        let message = parser.feed(#"data: {"id": "cat-b", "name": "Weddings"}"#)
        XCTAssertEqual(message.flatMap { OpenCatalog.opened(event: $0.0, data: $0.1) },
                       OpenCatalog(id: "cat-b", name: "Weddings"))
        XCTAssertNil(OpenCatalog.opened(event: "gaps_updated", data: #"{"id": "a", "name": "b"}"#))
        XCTAssertNil(OpenCatalog.opened(event: "catalog_opened", data: "{}"))
    }
}

final class CatalogReloadTests: XCTestCase {
    func testTheChosenProjectIsDroppedWhenTheNewCatalogDoesNotListIt() {
        XCTAssertTrue(OpenCatalog.dropsProject("p1", was: "cat-a", now: "cat-b", listed: ["p2"]))
        XCTAssertTrue(OpenCatalog.dropsProject("p1", was: nil, now: "cat-b", listed: []))
        XCTAssertFalse(OpenCatalog.dropsProject("p1", was: "cat-a", now: "cat-b", listed: ["p1"]))
        XCTAssertFalse(OpenCatalog.dropsProject("p1", was: "cat-a", now: "cat-a", listed: []))
        XCTAssertFalse(OpenCatalog.dropsProject("p1", was: "cat-a", now: nil, listed: []))
        XCTAssertFalse(OpenCatalog.dropsProject(nil, was: "cat-a", now: "cat-b", listed: []))
    }

    func testARunningUploadOrCaptureIsNotInterrupted() {
        var hold = CatalogHold()
        XCTAssertTrue(hold.mayApply(capturing: false))
        XCTAssertFalse(hold.mayApply(capturing: true))
        XCTAssertTrue(hold.owed)

        hold.begin()
        XCTAssertFalse(hold.mayApply(capturing: false))
        hold.end()
        XCTAssertTrue(hold.owed, "the reload is still owed when the upload ends")
        XCTAssertTrue(hold.mayApply(capturing: false))
        XCTAssertFalse(hold.owed)
    }
}
