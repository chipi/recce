import CryptoKit
import Foundation
import Security

/// The Studio's pair URL, as its QR code and `pair_url` give it:
/// `recce://pair?v=1&code=…&name=…&fp=sha256/…&addr=host:port&addr=…`.
struct PairLink: Equatable {
    let code: String
    let name: String?
    let pin: String
    let addresses: [String]

    enum Problem: LocalizedError, Equatable {
        case notAPairLink, unknownVersion(String), noCode, noAddress, badPin, unencrypted

        var errorDescription: String? {
            switch self {
            case .notAPairLink: return "This is not a Recce pairing code."
            case .unknownVersion(let v): return "This pairing code is version \(v); update the app to read it."
            case .noCode: return "The pairing code has no one-time code."
            case .noAddress: return "The pairing code has no Studio address."
            case .badPin: return "The pairing code's certificate pin is not valid."
            // A Studio started with --no-tls leaves the pin out of its code.
            case .unencrypted: return StudioError.plainHTTPWords
            }
        }
    }

    init(code: String, name: String?, pin: String, addresses: [String]) {
        self.code = code
        self.name = name
        self.pin = pin
        self.addresses = addresses
    }

    init(url: URL) throws {
        guard url.scheme == "recce", url.host == "pair",
              let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems else {
            throw Problem.notAPairLink
        }
        let one = { (key: String) in items.first { $0.name == key }?.value }
        guard let v = one("v") else { throw Problem.notAPairLink }
        guard v == "1" else { throw Problem.unknownVersion(v) }
        guard let code = one("code"), !code.isEmpty else { throw Problem.noCode }
        let addresses = items.filter { $0.name == "addr" }.compactMap(\.value).filter { !$0.isEmpty }
        guard !addresses.isEmpty else { throw Problem.noAddress }
        guard let pin = one("fp") else { throw Problem.unencrypted }
        guard Pin.isWellFormed(pin) else { throw Problem.badPin }
        self.init(code: code, name: one("name"), pin: pin, addresses: addresses)
    }
}

/// `sha256/<base64>` of the DER SubjectPublicKeyInfo: the Studio's key, which outlives its certificate.
enum Pin {
    /// The DER prefix of a P-256 SubjectPublicKeyInfo; the 65-byte X9.63 point follows it.
    private static let p256Header = Data([
        0x30, 0x59, 0x30, 0x13, 0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02, 0x01,
        0x06, 0x08, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x03, 0x01, 0x07, 0x03, 0x42, 0x00,
    ])

    static func isWellFormed(_ pin: String) -> Bool {
        guard pin.hasPrefix("sha256/"), let raw = Data(base64Encoded: String(pin.dropFirst(7))) else { return false }
        return raw.count == 32
    }

    /// The pin of a P-256 public key given as Security's external representation (the X9.63 point).
    static func of(p256Point point: Data) -> String? {
        guard point.count == 65, point.first == 0x04 else { return nil }
        return "sha256/" + Data(SHA256.hash(data: p256Header + point)).base64EncodedString()
    }

    static func of(key: SecKey) -> String? {
        guard let attrs = SecKeyCopyAttributes(key) as? [CFString: Any],
              attrs[kSecAttrKeyType] as? String == (kSecAttrKeyTypeECSECPrimeRandom as String),
              attrs[kSecAttrKeySizeInBits] as? Int == 256,
              let point = SecKeyCopyExternalRepresentation(key, nil) as Data? else { return nil }
        return of(p256Point: point)
    }

    static func ofLeaf(_ trust: SecTrust) -> String? {
        guard let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
              let leaf = chain.first, let key = SecCertificateCopyKey(leaf) else { return nil }
        return of(key: key)
    }
}

/// Accepts the Studio's self-signed certificate only when its key matches the pin. Pinning replaces the
/// chain and host-name checks, which a self-signed certificate cannot pass.
///
/// With no pin yet (a typed code, no QR), it accepts the first key it sees and records it; the caller
/// then compares that with the `fingerprint` the pairing answers, and the person with the Studio's page.
final class PinningDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    private let lock = NSLock()
    private var expected: String?
    private var seen: String?

    init(pin: String?) { expected = pin }

    var pin: String? {
        get { lock.withLock { expected } }
        set { lock.withLock { expected = newValue } }
    }

    /// The key the server last presented; set even when it did not match.
    var lastSeen: String? { lock.withLock { seen } }

    func forget() { lock.withLock { seen = nil } }

    /// Whether the key last presented is not the pinned one, which cancels the request.
    var refusedKey: Bool { lock.withLock { seen != nil && expected != nil && seen != expected } }

    func saw(_ presented: String) { lock.withLock { seen = presented } }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(Redirect.follows(from: task.originalRequest?.url, to: request.url) ? request : nil)
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let answer = Pin.answer(challenge, expected: pin, trustFirst: true)
        if let presented = answer.presented { lock.withLock { seen = presented } }
        completionHandler(answer.disposition, answer.credential)
    }
}

/// A redirect is followed only within the Studio's own origin: elsewhere, and over plain HTTP above all, it
/// would repeat the body and the token where the pin does not protect them.
enum Redirect {
    static func follows(from: URL?, to: URL?) -> Bool {
        func origin(_ url: URL?) -> String? {
            guard let url, let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased() else { return nil }
            return "\(scheme) \(host) \(url.port ?? (scheme == "https" ? 443 : 80))"
        }
        guard let was = origin(from) else { return false }
        return origin(to) == was
    }
}

/// The one check of a Studio's certificate, for the app's requests and for its web view.
extension Pin {
    /// `trustFirst` takes the key seen when none is pinned yet: only for pairing by a typed code, where the
    /// person then compares it.
    static func accepts(presented: String?, expected: String?, trustFirst: Bool) -> Bool {
        guard let presented else { return false }
        if let expected { return expected == presented }
        return trustFirst
    }

    static func answer(_ challenge: URLAuthenticationChallenge, expected: String?, trustFirst: Bool)
        -> (disposition: URLSession.AuthChallengeDisposition, credential: URLCredential?, presented: String?) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust else {
            return (.performDefaultHandling, nil, nil)
        }
        let presented = ofLeaf(trust)
        guard accepts(presented: presented, expected: expected, trustFirst: trustFirst) else {
            return (.cancelAuthenticationChallenge, nil, presented)
        }
        return (.useCredential, URLCredential(trust: trust), presented)
    }
}
