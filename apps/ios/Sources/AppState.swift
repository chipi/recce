import Foundation
import UIKit

/// The run in progress, persisted so a relaunch resumes it with its queue.
struct RunState: Codable, Equatable {
    var projectID: String
    var projectName: String
    var runID: String
    var nextIndex = 1
    var acknowledged: [String] = []  // sha256 of each photograph the Studio confirmed, in order
    var firstIntrinsics: IntrinsicsRecord?
    var withDepth: Bool
}

@MainActor
final class AppState: ObservableObject {
    enum Stage { case pair, projects, capture }

    @Published var stage: Stage = .pair
    @Published var address: String
    @Published var studioName: String?
    @Published var projects: [ProjectSummary] = []
    @Published private(set) var run: RunState?
    @Published var message: String?
    @Published var busy = false

    let queue = UploadQueue()
    private(set) var token: String?

    init() {
        address = UserDefaults.standard.string(forKey: Prefs.addressKey) ?? ""
        studioName = UserDefaults.standard.string(forKey: Prefs.studioNameKey)
        token = Keychain.load()
        queue.onAck = { [weak self] photo, ack in self?.acknowledged(photo, ack) }
        guard token != nil else { return }
        stage = .projects
        if let data = UserDefaults.standard.data(forKey: Prefs.runKey),
           let saved = try? JSONDecoder().decode(RunState.self, from: data),
           let client = client {
            run = saved
            stage = .capture
            queue.attach(client: client, projectID: saved.projectID, runID: saved.runID, sent: saved.acknowledged.count)
        }
    }

    var client: StudioClient? {
        guard let base = StudioClient.apiBase(from: address) else { return nil }
        return StudioClient(base: base, token: token)
    }

    private func persist() {
        if let run, let data = try? JSONEncoder().encode(run) {
            UserDefaults.standard.set(data, forKey: Prefs.runKey)
        } else {
            UserDefaults.standard.removeObject(forKey: Prefs.runKey)
        }
    }

    /// Runs a network step with the busy flag and a message on failure.
    private func attempt(_ work: () async throws -> Void) async {
        busy = true
        message = nil
        defer { busy = false }
        do { try await work() } catch { message = error.localizedDescription }
    }

    func pair(code: String) async {
        await attempt {
            guard let base = StudioClient.apiBase(from: address) else { throw StudioError.badAddress }
            let result = try await StudioClient(base: base).pair(code: code, clientName: UIDevice.current.name)
            Keychain.save(token: result.token)
            token = result.token
            studioName = result.studioName
            UserDefaults.standard.set(address, forKey: Prefs.addressKey)
            UserDefaults.standard.set(result.studioName, forKey: Prefs.studioNameKey)
            if let client { queue.updateClient(client) }
            stage = run == nil ? .projects : .capture
        }
    }

    func unpair() {
        Keychain.delete()
        token = nil
        stage = .pair
    }

    func loadProjects() async {
        guard let client else { return }
        await attempt { projects = try await client.projects() }
    }

    func createProject(named name: String) async {
        guard let client else { return }
        await attempt {
            _ = try await client.createProject(name: name)
            projects = try await client.projects()
        }
    }

    func startRun(in project: ProjectSummary, withDepth: Bool) async {
        guard let client else { return }
        await attempt {
            let id = try await client.startRun(
                projectID: project.id, device: UIDevice.current.name, header: RunHeader(withDepth: withDepth))
            run = RunState(projectID: project.id, projectName: project.name, runID: id, withDepth: withDepth)
            persist()
            queue.attach(client: client, projectID: project.id, runID: id)
            stage = .capture
        }
    }

    /// Reserves the index of the next photograph.
    func takeIndex() -> Int? {
        guard var current = run else { return nil }
        let index = current.nextIndex
        current.nextIndex += 1
        run = current
        persist()
        return index
    }

    func noteIntrinsics(_ k: IntrinsicsRecord) {
        guard var current = run, current.firstIntrinsics == nil else { return }
        current.firstIntrinsics = k
        run = current
        persist()
    }

    private func acknowledged(_ photo: QueuedPhoto, _ ack: PhotoAck) {
        guard var current = run else { return }
        if !current.acknowledged.contains(ack.sha256) { current.acknowledged.append(ack.sha256) }
        run = current
        persist()
    }

    /// Ends the run with the sha256 list of what the Studio confirmed. Unsent photographs are
    /// dropped only when `dropUnsent` is true.
    func endRun(dropUnsent: Bool) async {
        guard let client, let current = run else { return }
        if dropUnsent { queue.discardWaiting() }
        guard queue.waiting == 0 else {
            message = "Photographs are still waiting to be sent."
            return
        }
        await attempt {
            var cameras: [String: Any] = [:]
            if let k = current.firstIntrinsics {
                cameras["cam0"] = ["model": "pinhole", "width": k.width, "height": k.height,
                                   "fx": k.fx, "fy": k.fy, "cx": k.cx, "cy": k.cy] as [String: Any]
            }
            try await client.endRun(projectID: current.projectID, runID: current.runID,
                                    sha256: current.acknowledged, cameras: cameras)
            queue.stop()
            run = nil
            persist()
            stage = .projects
        }
    }
}
