import simd
import XCTest
@testable import Recce

/// The path on the floor is walked looking at the phone: it is drawn only over floor seen all the way.
final class FloorPathTests: XCTestCase {
    private let ring = SIMD3<Float>(2, -1.4, 0)

    private func clear(_ floors: @escaping (SIMD2<Float>) -> [Float]) -> Bool {
        FloorPath.clear(from: .zero, to: ring, phoneY: 0, floors: floors)
    }

    func testContinuousFloorGivesAPath() {
        XCTAssertTrue(clear { _ in [-1.4] })
        XCTAssertTrue(clear { [-1.4 + $0.x * 0.1] }, "a gentle slope")
    }

    func testAGapAStepOrAnUnknownStretchGivesNone() {
        XCTAssertFalse(clear { $0.x > 0.9 && $0.x < 1.2 ? [] : [-1.4] }, "a hole in the floor")
        XCTAssertFalse(clear { $0.x > 1 ? [-1.9] : [-1.4] }, "a step down")
        XCTAssertFalse(clear { $0.x > 1 ? [-4.4] : [-1.4] }, "the floor below an edge")
        XCTAssertFalse(clear { $0.x < 0.3 ? [] : [-1.4] }, "nothing known underfoot")
        XCTAssertFalse(clear { _ in [-4.4] }, "not the floor the person stands on")
        XCTAssertFalse(FloorPath.clear(from: .zero, to: SIMD3(2, -2.4, 0), phoneY: 0) { _ in [-1.4] },
                       "the ring is not on that floor")
    }

    func testOnlyAPlaneClassifiedFloorCounts() {
        let square: [SIMD3<Float>] = [SIMD3(-1, 0, -1), SIMD3(1, 0, -1), SIMD3(1, 0, 1), SIMD3(-1, 0, 1)]
        let floor = FloorPlane(transform: matrix_identity_float4x4, boundary: square, isFloor: true, isUnclassified: false)
        let other = FloorPlane(transform: matrix_identity_float4x4, boundary: square, isFloor: false, isUnclassified: true)
        XCTAssertEqual(FloorPath.heights(at: SIMD2(0, 0), planes: [floor, other]), [0])
        XCTAssertEqual(FloorPath.heights(at: SIMD2(3, 0), planes: [floor]), [])
    }

    @MainActor
    func testTheMarkersDrawNoPathUnlessItIsClear() throws {
        let json = #"{"id": "g", "status": {"state": "open"}, "region": {"centre": [0.0, 2.0, 0.0]}, "text": {"title": "t"}}"#
        let gap = try XCTUnwrap(GapItem(json: XCTUnwrap(JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any])))
        let markers = GapMarkers()
        var camera = matrix_identity_float4x4
        camera.columns.3 = SIMD4(1.5, 0, 1, 1)
        markers.update(gap: gap, closed: false, place: SIMD3(0, -1.2, -0.6), camera: camera, reduceMotion: true)
        XCTAssertEqual(markers.root.childNode(withName: "trail", recursively: true)?.childNodes.count, 0)
        XCTAssertGreaterThan(markers.root.childNode(withName: "stand", recursively: true)?.childNodes.count ?? 0, 0)
    }
}

private final class VersionStub: URLProtocol {
    static var status = 200
    static var headers: [String?] = []
    static var body = "{}"

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        Self.headers.append(request.value(forHTTPHeaderField: "X-Recce-App-Api"))
        let response = HTTPURLResponse(url: request.url!, statusCode: Self.status, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(Self.body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

@MainActor
final class ApiVersionTests: XCTestCase {
    private var client: StudioClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [VersionStub.self]
        return StudioClient(base: URL(string: "https://studio.test/api/v1")!, token: "t",
                            session: URLSession(configuration: config))
    }

    override func setUp() async throws {
        VersionStub.status = 200
        VersionStub.headers = []
        VersionStub.body = "{}"
        StudioStanding.shared.reset()
    }

    override func tearDown() async throws { StudioStanding.shared.reset() }

    func testWhatEachShapeMeans() {
        XCTAssertEqual(ApiGate.of(api: nil, minAppApi: nil), .fine, "an older Studio blocks nothing")
        XCTAssertEqual(ApiGate.of(api: 1, minAppApi: 1), .fine)
        XCTAssertEqual(ApiGate.of(api: 3, minAppApi: 1), .fine, "a newer Studio that still takes this app")
        XCTAssertEqual(ApiGate.of(api: 2, minAppApi: 2), .updateApp)
        XCTAssertEqual(ApiGate.of(api: 0, minAppApi: nil), .updateStudio)
        XCTAssertEqual(ApiGate.of(api: nil, minAppApi: 2), .updateApp)
    }

    func testEveryRequestNamesTheAppsVersion() async throws {
        VersionStub.body = "[]"
        _ = try await client.projects()
        XCTAssertEqual(VersionStub.headers, ["1"])
    }

    func testTheHealthAndPairingNumbersAreRead() async throws {
        VersionStub.body = #"{"ok": true, "api": 2, "min_app_api": 2}"#
        let health = try await client.health()
        XCTAssertEqual(health.api, 2)
        XCTAssertEqual(health.minAppApi, 2)
        VersionStub.body = #"{"token": "x", "api": 1, "min_app_api": 1}"#
        let paired = try await client.pair(code: "123456", clientName: "c")
        XCTAssertEqual(paired.api, 1)
        XCTAssertEqual(paired.minAppApi, 1)
    }

    func testA426IsNeverARejectionAndShowsTheNotice() async {
        XCTAssertFalse(StudioError.http(426, "old").isPermanent)
        VersionStub.status = 426
        VersionStub.body = #"{"detail": "this app is too old for this Studio: update the app"}"#
        _ = try? await client.projects()
        XCTAssertEqual(StudioStanding.shared.gate, .updateApp)
    }

    func testABackgroundSendWaitsOnA426() {
        let outcome = ItemOutcome.of(.answer(426, Data()), name: "a.jpg", attempts: 99, policy: RetryPolicy())
        guard case .retry = outcome else { return XCTFail("\(outcome)") }
    }

    func testNothingIsSentToAStudioTheAppDoesNotUnderstandAndNothingIsDeleted() async throws {
        let queue = UploadQueue()
        let id = "run-api-\(UUID().uuidString.prefix(8))"
        defer { queue.stop(); try? FileManager.default.removeItem(at: QueuedPhoto.root(runID: id)) }
        StudioStanding.shared.heard(api: 2, minAppApi: 2)
        queue.begin(RunRecord(projectID: "p", projectName: "p", runID: id, startedAt: Date()))
        let photo = try photoOnDisk(id, 1)
        queue.enqueue(photo)
        queue.updateClient(client)
        try await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertEqual(VersionStub.headers.count, 0)
        XCTAssertTrue(FileManager.default.fileExists(atPath: photo.imageURL.path))
    }
}
