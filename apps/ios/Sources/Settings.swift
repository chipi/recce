import Foundation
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
    static let runKey = "activeRun"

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

/// The bearer token lives in the Keychain, never in UserDefaults.
enum Keychain {
    private static let service = "io.github.chipi.recce.capture"
    private static let account = "studio-token"

    private static var base: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    static func save(token: String) {
        delete()
        var item = base
        item[kSecValueData as String] = Data(token.utf8)
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(item as CFDictionary, nil)
    }

    static func load() -> String? {
        var query = base
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &out) == errSecSuccess,
              let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func delete() {
        SecItemDelete(base as CFDictionary)
    }
}
