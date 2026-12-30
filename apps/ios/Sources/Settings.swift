import Foundation
import os
import Security

enum ImageFormat: String, CaseIterable, Identifiable {
    case heic
    case jpeg

    var id: String { rawValue }
    var fileExtension: String { self == .heic ? "heic" : "jpg" }
    var mime: String { self == .heic ? "image/heic" : "image/jpeg" }
    var label: String { self == .heic ? "HEIC" : "JPEG" }
}

/// The capture settings, kept in UserDefaults; read at the moment of each capture.
enum Prefs {
    static let formatKey = "imageFormat"
    static let qualityKey = "imageQuality"
    static let rateKey = "autoRate"
    static let addressKey = "studioAddress"
    static let studioNameKey = "studioName"
    static let schemeKey = "studioScheme"
    static let runKey = "activeRun"
    static let projectKey = "lastProject"
    static let catalogKey = "openCatalog"
    static let uploadLaterKey = "uploadLater"
    static let pinUnconfirmedKey = "pinUnconfirmed"
    /// Off unless the person turns it on, an install from before the setting included.
    static let mobileDataKey = "sendOverMobileData"
    static let mobileDataExplainedKey = "mobileDataExplained"

    /// Upload later: Video keeps frames whatever the queue holds; the phone stores them until they are sent.
    static var uploadLater: Bool {
        get { UserDefaults.standard.bool(forKey: uploadLaterKey) }
        set { UserDefaults.standard.set(newValue, forKey: uploadLaterKey) }
    }

    /// Free space on the phone for app data, in bytes.
    static func freeBytes() -> Int64 {
        let url = URL(fileURLWithPath: NSHomeDirectory())
        return (try? url.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage) ?? .max
    }

    static var format: ImageFormat {
        ImageFormat(rawValue: UserDefaults.standard.string(forKey: formatKey) ?? "") ?? .heic
    }

    /// 0.9 by default: HEIC at that quality is about 2-3 MB at 12 MP.
    static var quality: Double {
        let q = UserDefaults.standard.double(forKey: qualityKey)
        return q > 0 ? min(q, 1.0) : 0.9
    }

    static var autoRate: Double {
        let r = UserDefaults.standard.double(forKey: rateKey)
        return r > 0 ? r : 1.0
    }
}

/// The bearer token and the Studio's pin live in the Keychain, never in UserDefaults.
enum Keychain {
    private static let service = "io.github.chipi.recce.capture"
    static let tokenAccount = "studio-token"
    static let pinAccount = "studio-pin"
    private static let log = Logger(subsystem: "io.github.chipi.recce.capture", category: "keychain")

    private static func base(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    static func save(token: String) { save(token, as: tokenAccount) }
    static func load() -> String? { load(tokenAccount) }

    static func save(_ value: String, as account: String) {
        delete(account)
        var item = base(account)
        item[kSecValueData as String] = Data(value.utf8)
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(item as CFDictionary, nil)
        if status != errSecSuccess { log.error("Keychain save \(account, privacy: .public) failed: \(status)") }
    }

    static func load(_ account: String) -> String? {
        var query = base(account)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &out)
        if status != errSecSuccess && status != errSecItemNotFound {
            log.error("Keychain load \(account, privacy: .public) failed: \(status)")
        }
        guard status == errSecSuccess,
              let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func delete(_ account: String) {
        SecItemDelete(base(account) as CFDictionary)
    }

    static func delete() {
        delete(tokenAccount)
        delete(pinAccount)
    }
}
