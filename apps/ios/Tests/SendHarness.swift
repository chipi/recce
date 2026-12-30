import XCTest

@testable import Recce

/// Stands in for the system's background uploader. A job is answered only when the test says so, lowest place
/// in the batch first, by posting its body through a stubbed session, so the Studio stubs see it.
@MainActor
final class FakeTransport: UploadTransport {
    var onComplete: ((TransportTask, TransportResult) -> Void)?
    var onSending: ((TransportTask, Int64) -> Void)?
    private(set) var pending: [(task: TransportTask, job: UploadJob)] = []
    private(set) var handed: [UploadJob] = []
    private(set) var cancelled: [TransportTask] = []
    /// What the system says it still has, at launch.
    var surviving: [TransportTask] = []
    private let session: URLSession
    private var next = 0

    init(session: URLSession = .shared) { self.session = session }

    func start(_ job: UploadJob) -> Int {
        next += 1
        handed.append(job)
        var task = TransportTask(id: next, sendID: job.sendID, index: job.index, serial: job.serial)
        task.network = job.network
        pending.append((task, job))
        return next
    }

    func tasks() async -> [TransportTask] { surviving }

    func cancel(_ tasks: [TransportTask]) {
        cancelled += tasks
        let labels = Set(tasks.map(\.label))
        pending.removeAll { labels.contains($0.task.label) }
    }

    func cancel(sendID: String) { pending.removeAll { $0.task.sendID == sendID } }

    /// Posts the next job and reports what came back. False when none waits.
    func answerNext() async -> Bool {
        guard let at = pending.indices.min(by: { pending[$0].job.index < pending[$1].job.index }) else { return false }
        let (task, job) = pending.remove(at: at)
        var request = URLRequest(url: job.url)
        request.httpMethod = "POST"
        request.setValue(job.contentType, forHTTPHeaderField: "Content-Type")
        do {
            let (data, response) = try await session.upload(for: request, fromFile: job.body)
            onComplete?(task, .answer((response as! HTTPURLResponse).statusCode, data))
        } catch {
            onComplete?(task, .failed(.unreachable(error.localizedDescription)))
        }
        return true
    }
}

/// One coordinator on a folder of its own; `relaunch` is the app ended and started again on that folder.
@MainActor
final class SendHarness {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent("send-\(UUID().uuidString)")
    private(set) var transport: FakeTransport
    private(set) var coordinator: SendCoordinator!
    var inFront = true
    var client: StudioClient
    private let window: PreparationWindow
    var free: Int64 = 1_000_000_000_000
    /// What the phone is on, and the setting, for this harness alone.
    let network = NetworkWatch()
    let defaults = UserDefaults(suiteName: "send-\(UUID().uuidString)")!

    var store: SendStore { SendStore(root: root) }
    var record: SendRecord? { coordinator.record }
    var report: UploadReport { record!.report }

    init(client: StudioClient, window: PreparationWindow = PreparationWindow()) {
        self.client = client
        self.window = window
        transport = FakeTransport(session: client.session)
        coordinator = make()
    }

    private func make() -> SendCoordinator {
        let host = SendHost(isInFront: { [weak self] in self?.inFront ?? true }, freeBytes: { [weak self] in self?.free ?? 0 })
        return SendCoordinator(store: store, transport: transport, client: { [weak self] in self?.client }, host: host,
                               policy: RetryPolicy(delays: [0, 0, 0]), window: window, delays: [0, 0, 0],
                               checks: [0, 0], frameChecks: [0, 0], outages: [0, 0, 0, 0, 0],
                               network: network, defaults: defaults)
    }

    /// `surviving` is what the system still has of the tasks handed over before.
    func relaunch(surviving: [TransportTask] = []) async {
        await coordinator.settle()
        transport = FakeTransport(session: client.session)
        transport.surviving = surviving
        coordinator = make()
        await coordinator.settle()
    }

    /// Picks, sends and answers until nothing waits. Returns why the send did not start.
    @discardableResult
    func send(_ sources: [PhotoSource]) async -> String? {
        let refused = await start(sources)
        await run()
        return refused
    }

    @discardableResult
    func start(_ sources: [PhotoSource]) async -> String? {
        let refused = await coordinator.send(sources, to: "p", named: "Kitchen", device: "iPhone", workflow: nil)
        await coordinator.settle()
        return refused
    }

    func answer() async {
        _ = await transport.answerNext()
        await coordinator.settle()
    }

    func run() async {
        await coordinator.settle()
        while await transport.answerNext() { await coordinator.settle() }
    }

    func remove() { try? FileManager.default.removeItem(at: root) }
}
