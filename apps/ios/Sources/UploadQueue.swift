import Foundation

/// One photograph waiting to be sent: a folder of files on disk, so a lost connection or a
/// relaunch loses nothing and the queue holds no image in memory.
struct QueuedPhoto: Equatable {
    let dir: URL
    let index: Int
    let format: ImageFormat

    var imageURL: URL { dir.appendingPathComponent("image.\(format.fileExtension)") }
    var metaURL: URL { dir.appendingPathComponent("meta.json") }

    var depthURL: URL? { existing("depth.png") }
    var confidenceURL: URL? { existing("confidence.png") }

    private func existing(_ name: String) -> URL? {
        let url = dir.appendingPathComponent(name)
        return FileManager.default.fileExists(atPath: url.path) ? url : nil
    }

    static func root(runID: String) -> URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return base.appendingPathComponent("Recce/queue/\(runID)", isDirectory: true)
    }

    static func dir(runID: String, index: Int) -> URL {
        root(runID: runID).appendingPathComponent(String(format: "%06d", index), isDirectory: true)
    }

    /// Photographs a previous launch left in the run's folder; rejected ones are not retried.
    static func pending(runID: String) -> [QueuedPhoto] {
        let fm = FileManager.default
        let names = (try? fm.contentsOfDirectory(atPath: root(runID: runID).path)) ?? []
        return names.sorted().compactMap { name in
            guard let index = Int(name) else { return nil }
            let dir = root(runID: runID).appendingPathComponent(name, isDirectory: true)
            for format in ImageFormat.allCases {
                let photo = QueuedPhoto(dir: dir, index: index, format: format)
                if fm.fileExists(atPath: photo.imageURL.path) { return photo }
            }
            return nil
        }
    }
}

/// Sends queued photographs one at a time, in order, retrying with a growing delay while the
/// Studio is unreachable. A photograph the Studio rejects is parked (`.rejected`), not retried.
@MainActor
final class UploadQueue: ObservableObject {
    @Published private(set) var waiting = 0
    @Published private(set) var sent = 0
    @Published private(set) var rejected = 0
    @Published private(set) var lastError: String?
    @Published private(set) var pairingLost = false

    /// Called on the main actor with the photograph and the Studio's acknowledgement.
    var onAck: ((QueuedPhoto, PhotoAck) -> Void)?

    private var client: StudioClient?
    private var projectID = ""
    private var runID = ""
    private var items: [QueuedPhoto] = []
    private var task: Task<Void, Never>?
    private var generation = 0

    func attach(client: StudioClient, projectID: String, runID: String, sent: Int = 0) {
        stop()
        self.client = client
        self.projectID = projectID
        self.runID = runID
        self.sent = sent
        rejected = 0
        lastError = nil
        pairingLost = false
        items = QueuedPhoto.pending(runID: runID)
        waiting = items.count
        pump()
    }

    func updateClient(_ client: StudioClient) {
        self.client = client
        pairingLost = false
        pump()
    }

    func enqueue(_ photo: QueuedPhoto) {
        items.append(photo)
        waiting = items.count
        pump()
    }

    /// Drops what is unsent (the person ends the run without it).
    func discardWaiting() {
        stop()
        for photo in items { try? FileManager.default.removeItem(at: photo.dir) }
        items = []
        waiting = 0
    }

    func stop() {
        task?.cancel()
        task = nil
        generation += 1
    }

    private func pump() {
        guard task == nil, client != nil, !pairingLost else { return }
        generation += 1
        let mine = generation
        task = Task { await self.run(generation: mine) }
    }

    private func run(generation mine: Int) async {
        var delay = 1.0
        while let photo = items.first, let client, !Task.isCancelled {
            do {
                let ack = try await client.uploadPhoto(projectID: projectID, runID: runID, photo: photo)
                if Task.isCancelled { break }
                items.removeFirst()
                try? FileManager.default.removeItem(at: photo.dir)
                sent += 1
                waiting = items.count
                lastError = nil
                delay = 1.0
                onAck?(photo, ack)
            } catch let err as StudioError where err.isPermanent {
                items.removeFirst()
                rejected += 1
                waiting = items.count
                lastError = "Photograph \(photo.index) rejected. \(err.localizedDescription)"
                let parked = photo.dir.deletingLastPathComponent()
                    .appendingPathComponent(photo.dir.lastPathComponent + ".rejected")
                try? FileManager.default.moveItem(at: photo.dir, to: parked)
            } catch let err as StudioError where err.isAuth {
                pairingLost = true
                lastError = "The Studio no longer accepts this phone. Pair again."
                break
            } catch {
                if Task.isCancelled { break }
                lastError = "\(error.localizedDescription) Retrying in \(Int(delay)) s."
                try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
                delay = min(delay * 2, 30)
            }
        }
        if generation == mine { task = nil }
    }
}
