import Foundation

/// The catalog the Studio has open (ADR-0004). The phone shows it and never switches it.
struct OpenCatalog: Codable, Equatable {
    let id: String
    let name: String

    /// The catalog a Studio event announces; nil for any other event.
    static func opened(event: String, data: String) -> OpenCatalog? {
        guard event == "catalog_opened" else { return nil }
        return try? JSONDecoder().decode(OpenCatalog.self, from: Data(data.utf8))
    }

    /// The chosen project belongs to the catalog it was chosen in: once another one is open, it is kept only if
    /// that one lists it.
    static func dropsProject(_ chosen: String?, was: String?, now: String?, listed: [String]) -> Bool {
        guard let chosen, let now, now != was else { return false }
        return !listed.contains(chosen)
    }
}

/// A reload of the Studio's catalog waits while photographs are being taken or sent, and is owed until applied.
struct CatalogHold {
    private var holds = 0
    private(set) var owed = false

    mutating func begin() { holds += 1 }
    mutating func end() { holds -= 1 }

    /// False while a capture runs or something holds; the reload is then remembered.
    mutating func mayApply(capturing: Bool) -> Bool {
        owed = capturing || holds > 0
        return !owed
    }
}
