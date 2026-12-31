import Foundation

/// The build as a person reads it in Settings.
enum AppVersion {
    /// `source` is what the build was made from (`RECCE_SOURCE`); a build that names none shows none.
    static func line(version: String, build: String, source: String) -> String {
        let line = "Recce \(version) (\(build))"
        return source.isEmpty ? line : "\(line) · \(source)"
    }

    static var current: String {
        func value(_ key: String) -> String { Bundle.main.object(forInfoDictionaryKey: key) as? String ?? "" }
        return line(version: value("CFBundleShortVersionString"), build: value("CFBundleVersion"),
                    source: value("RecceSource"))
    }
}
