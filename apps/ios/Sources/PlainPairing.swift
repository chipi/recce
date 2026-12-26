import Foundation

/// A pairing an earlier build made without encryption is let go at the first launch that finds it: what the
/// system still sends for it is called off, and what the phone holds for it is kept and marked as that
/// Studio's, so that no Studio paired later takes it without the person saying so.
@MainActor
enum PlainPairing {
    /// Set while the drop is still to be told: the photographs of a send that was stopped, else 0.
    static let droppedKey = "plainPairingDropped"

    static func dropStored() {
        drop(token: Keychain.load(), send: Sends.coordinator, cancelTransport: Sends.transport.cancelAll,
             forgetToken: { Keychain.delete() })
    }

    static func drop(token: String?, defaults: UserDefaults = .standard, send: SendCoordinator,
                     cancelTransport: () -> Void, forgetToken: () -> Void) {
        let address = defaults.string(forKey: Prefs.addressKey) ?? ""
        // Builds that kept no scheme spoke plain HTTP.
        guard PairQuestion.paired(token: token, address: address),
              defaults.string(forKey: Prefs.schemeKey) != "https" else { return }
        cancelTransport()
        let unsent = send.record.map { $0.isDone ? 0 : $0.total - $0.sent } ?? 0
        send.discard()
        hold(identity: StudioIdentity.of(pin: nil, address: address),
             name: defaults.string(forKey: Prefs.studioNameKey), defaults: defaults)
        for key in [Prefs.runKey, Prefs.projectKey, Prefs.catalogKey, Prefs.pinUnconfirmedKey] {
            defaults.removeObject(forKey: key)
        }
        OpenProject.save([], defaults)
        if address.lowercased().hasPrefix("http://") {
            defaults.set(String(address.dropFirst(7)), forKey: Prefs.addressKey)
        }
        defaults.set(unsent, forKey: droppedKey)
        forgetToken()
    }

    /// Marks every run without a Studio as this one's, and ends the run that was being captured.
    private static func hold(identity: String, name: String?, defaults: UserDefaults) {
        let saved = defaults.data(forKey: Prefs.runKey).flatMap { try? JSONDecoder().decode(RunState.self, from: $0) }
        if let saved, let runID = saved.runID, RunRecord.load(runID: runID) == nil,
           !SetAside.photographs(in: QueuedPhoto.root(runID: runID)).isEmpty {
            RunRecord(projectID: saved.projectID, projectName: saved.projectName, runID: runID, startedAt: Date(),
                      acknowledged: saved.acknowledged, firstIntrinsics: saved.firstIntrinsics).save()
        }
        for runID in (try? FileManager.default.contentsOfDirectory(atPath: QueuedPhoto.base.path)) ?? [] {
            guard var record = RunRecord.load(runID: runID) else { continue }
            if record.studio == nil {
                record.studio = identity
                record.studioName = name
            }
            if runID == saved?.runID { record.ended = true }
            record.save()
        }
    }

    /// What the pairing screen says after the drop; nil when there was none.
    static func words(held: Int, defaults: UserDefaults = .standard) -> String? {
        guard let unsent = defaults.object(forKey: droppedKey) as? Int else { return nil }
        var words = StudioError.plainHTTPWords
        if held > 0 {
            words += " \(held) photograph\(held == 1 ? " is" : "s are") waiting on this phone and "
                + "\(held == 1 ? "is" : "are") kept."
        }
        if unsent > 0 { words += " A send that was going has stopped: pick its photographs again." }
        return words
    }
}
