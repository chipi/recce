import Security
import XCTest
@testable import Recce

final class PinningTests: XCTestCase {
    // A throwaway P-256 key made with openssl for this test; its pin is what
    // `openssl pkey -pubout -outform der | openssl dgst -sha256 -binary | base64` gives.
    private let point = Data(hex: "043c578b5a9078cf0b28a321644b483be75ccd88a771be59ee9a5c9fc8d103a45c"
        + "40a066f33825dcda68f391c3310435c75c19126cfe2059898878ca7eae40b3b6")
    private let pin = "sha256/D7IGSVKRn4W2Eisy2pZCzTwuuoyQMHUNlE7wPGeBPjI="

    func testPinOfAP256PointMatchesOpenSSL() {
        XCTAssertEqual(Pin.of(p256Point: point), pin)
    }

    func testPinOfASecKeyMatchesOpenSSL() throws {
        let attrs: [CFString: Any] = [kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom,
                                      kSecAttrKeyClass: kSecAttrKeyClassPublic, kSecAttrKeySizeInBits: 256]
        let key = try XCTUnwrap(SecKeyCreateWithData(point as CFData, attrs as CFDictionary, nil))
        XCTAssertEqual(Pin.of(key: key), pin)
    }

    func testPinRefusesWhatIsNotAP256Point() {
        XCTAssertNil(Pin.of(p256Point: point.dropLast()))
        XCTAssertNil(Pin.of(p256Point: Data([0x02]) + point.dropFirst()))
    }

    func testPinShape() {
        XCTAssertTrue(Pin.isWellFormed(pin))
        XCTAssertFalse(Pin.isWellFormed("sha1/D7IGSVKRn4W2Eisy2pZCzTwuuoyQMHUNlE7wPGeBPjI="))
        XCTAssertFalse(Pin.isWellFormed("sha256/AAAA"))
    }

    func testPairLinkReadsTheStudiosURL() throws {
        let url = try XCTUnwrap(URL(string: "recce://pair?v=1&code=035944&name=e2e-studio"
            + "&fp=sha256%2FD7IGSVKRn4W2Eisy2pZCzTwuuoyQMHUNlE7wPGeBPjI%3D"
            + "&addr=studio.example-tailnet.ts.net%3A8710&addr=192.168.1.20%3A8710&addr=100.64.0.7%3A8710"))
        let link = try PairLink(url: url)
        XCTAssertEqual(link.code, "035944")
        XCTAssertEqual(link.name, "e2e-studio")
        XCTAssertEqual(link.pin, pin)
        XCTAssertEqual(link.scheme, "https")
        XCTAssertEqual(link.addresses, ["studio.example-tailnet.ts.net:8710", "192.168.1.20:8710", "100.64.0.7:8710"])
    }

    func testPairLinkWithoutAPinIsPlainHTTP() throws {
        let link = try PairLink(url: XCTUnwrap(URL(string: "recce://pair?v=1&code=123456&addr=studio.local%3A8710")))
        XCTAssertNil(link.pin)
        XCTAssertEqual(link.scheme, "http")
    }

    func testPairLinkRefusals() {
        func problem(_ s: String) -> PairLink.Problem? {
            do { _ = try PairLink(url: URL(string: s)!); return nil } catch { return error as? PairLink.Problem }
        }
        XCTAssertEqual(problem("https://pair?v=1&code=1&addr=a"), .notAPairLink)
        XCTAssertEqual(problem("recce://pair?v=2&code=1&addr=a"), .unknownVersion("2"))
        XCTAssertEqual(problem("recce://pair?v=1&addr=a"), .noCode)
        XCTAssertEqual(problem("recce://pair?v=1&code=1"), .noAddress)
        XCTAssertEqual(problem("recce://pair?v=1&code=1&addr=a&fp=sha256%2FAAAA"), .badPin)
    }

    func testAddressTakesTheScheme() {
        XCTAssertEqual(StudioClient.apiBase(from: "studio.local:8710", scheme: "https")?.absoluteString,
                       "https://studio.local:8710/api/v1")
        XCTAssertEqual(StudioClient.apiBase(from: "http://studio.local:8710/", scheme: "https")?.absoluteString,
                       "http://studio.local:8710/api/v1")
    }
}

private extension Data {
    init(hex: String) {
        var bytes = [UInt8]()
        var i = hex.startIndex
        while i < hex.endIndex {
            let j = hex.index(i, offsetBy: 2)
            bytes.append(UInt8(hex[i..<j], radix: 16)!)
            i = j
        }
        self.init(bytes)
    }
}
