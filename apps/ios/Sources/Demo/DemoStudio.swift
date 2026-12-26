import Foundation

/// What the projects and results screens, and a capture, ask of a Studio: the paired one (`StudioClient`),
/// or the demo's, which answers from files in the app.
protocol StudioBrowsing: Sendable {
    func picture(of project: ProjectSummary) async throws -> Data
    func detail(projectID: String) async throws -> ProjectDetail
    func phoneSummary(projectID: String) async throws -> PhoneSummary
    func size(projectID: String) async throws -> SizeState
    func startRun(projectID: String, device: String, header: RunHeader) async throws -> StartedRun
}

extension StudioClient: StudioBrowsing {}

/// The one sample project of the demo, as `Tools/make_demo_sample.py` wrote it. Its model and its numbers
/// are made up.
struct SampleProject: Decodable, Sendable {
    struct Use: Decodable, Sendable {
        let use: String
        let verdict: String
        let because: String
    }

    let project: ProjectSummary
    let detail: ProjectDetail
    let phone: PhoneSummary
    let scale: SizeState
    let limits: [String]
    let uses: [Use]
}

/// The Studio of "Try without a Studio". It opens no connection: the sample is read from the app, and a
/// run it "makes" is only a name on this phone.
struct DemoStudio: StudioBrowsing {
    let sample: SampleProject
    let model: SampleModel

    init(bundle: Bundle = .main) throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        func read<T: Decodable>(_ type: T.Type, _ name: String) throws -> T {
            guard let url = bundle.url(forResource: name, withExtension: "json") else {
                throw StudioError.transport("\(name) is not in the app")
            }
            return try decoder.decode(type, from: Data(contentsOf: url))
        }
        sample = try read(SampleProject.self, "sample-results")
        model = try read(SampleModel.self, "sample-model")
    }

    func picture(of project: ProjectSummary) async throws -> Data { try model.picture() }
    func detail(projectID: String) async throws -> ProjectDetail { sample.detail }
    func phoneSummary(projectID: String) async throws -> PhoneSummary { sample.phone }
    func size(projectID: String) async throws -> SizeState { sample.scale }

    func startRun(projectID: String, device: String, header: RunHeader) async throws -> StartedRun {
        StartedRun(runId: "demo-" + UUID().uuidString.lowercased())
    }
}

/// The demo's queue: a capture writes its photographs as always, and this one removes each as soon as it is
/// written. Nothing is recorded, queued or sent, so nothing of the demo can reach a Studio paired later.
final class DemoQueue: UploadQueue {
    /// A demo photograph written just before the app was ended is removed at the next launch.
    static func sweep(base: URL = QueuedPhoto.base) {
        let fm = FileManager.default
        for name in (try? fm.contentsOfDirectory(atPath: base.path)) ?? [] where name.hasPrefix("demo-") {
            try? fm.removeItem(at: base.appendingPathComponent(name))
        }
    }

    override func begin(_ record: RunRecord) {}

    override func discardOrphan(_ record: RunRecord) {}

    override func enqueue(_ photo: QueuedPhoto, ledger: [LedgerItem] = []) {
        let fm = FileManager.default
        try? fm.removeItem(at: photo.dir)
        let run = photo.dir.deletingLastPathComponent()
        if (try? fm.contentsOfDirectory(atPath: run.path))?.isEmpty == true { try? fm.removeItem(at: run) }
    }
}

/// The capture and upload settings as they were before the demo, put back when it is left or, should the app
/// end inside it, at the next launch.
enum DemoPrefs {
    static let key = "beforeDemo"
    static let settings = [Prefs.formatKey, Prefs.qualityKey, Prefs.rateKey, Prefs.uploadLaterKey,
                           "safetyLineSeen", "floorMap", "floorMapLarge", "floorMapHeadingUp"]

    static func keep(_ defaults: UserDefaults = .standard) {
        var kept: [String: Any] = [:]
        for name in settings { kept[name] = defaults.object(forKey: name) }
        defaults.set(kept, forKey: key)
    }

    static func restore(_ defaults: UserDefaults = .standard) {
        guard let kept = defaults.dictionary(forKey: key) else { return }
        for name in settings {
            if let value = kept[name] { defaults.set(value, forKey: name) } else { defaults.removeObject(forKey: name) }
        }
        defaults.removeObject(forKey: key)
    }
}

enum DemoWords {
    static let banner = "Demo · nothing is sent"
    static let notSent = "not sent"
    static let tryIt = "Try without a Studio"
    static let tryItFooter = "A demo: capture works, nothing is sent or kept, and one made-up project shows what results look like."
    static let needsStudio = "Adding photographs and video needs a Studio."
    static let endOfRun = "Demo: nothing was sent to a Studio, and the photographs are not kept on the phone."
}
