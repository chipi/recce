import Foundation
import UIKit

/// The system's background uploader: tasks go on while the app is suspended or after the system ended it, and
/// the system starts the app again to hand over their answers. Swiping the app away cancels them.
///
/// Every callback arrives on the main queue, in order.
@MainActor
final class BackgroundTransport: NSObject, UploadTransport {
    nonisolated static let identifier = "io.github.chipi.recce.capture.send"

    var onComplete: ((TransportTask, TransportResult) -> Void)?
    var onSending: ((TransportTask, Int64) -> Void)?
    /// The system has handed over everything it held for this app.
    var onEventsDelivered: (() -> Void)?

    private var answers: [Int: Data] = [:]
    private var refusedKey: Set<Int> = []

    private lazy var session: URLSession = {
        let config = URLSessionConfiguration.background(withIdentifier: Self.identifier)
        config.isDiscretionary = false
        config.sessionSendsLaunchEvents = true
        config.timeoutIntervalForRequest = 600
        config.timeoutIntervalForResource = 7 * 24 * 3600
        config.httpMaximumConnectionsPerHost = 1
        return URLSession(configuration: config, delegate: self, delegateQueue: .main)
    }()

    /// Reattaches to the session, so that answers waiting for this app are delivered.
    func connect() { _ = session }

    func start(_ job: UploadJob) -> Int {
        var request = URLRequest(url: job.url)
        request.httpMethod = "POST"
        StudioClient.identify(&request, token: job.token)
        request.setValue(job.contentType, forHTTPHeaderField: "Content-Type")
        let task = session.uploadTask(with: request, fromFile: job.body)
        task.taskDescription = TransportTask(id: 0, sendID: job.sendID, index: job.index, serial: job.serial).label
        task.earliestBeginDate = job.earliest
        task.resume()
        return task.taskIdentifier
    }

    func tasks() async -> [TransportTask] {
        await session.allTasks
            .filter { $0.state == .running || $0.state == .suspended }
            .compactMap { TransportTask(id: $0.taskIdentifier, label: $0.taskDescription) }
    }

    func cancel(_ tasks: [TransportTask]) {
        let labels = Set(tasks.map(\.label))
        guard !labels.isEmpty else { return }
        cancel { labels.contains($0.taskDescription ?? "") }
    }

    func cancel(sendID: String) {
        cancel { $0.taskDescription?.hasPrefix(sendID + "|") == true }
    }

    private func cancel(where matches: @escaping @Sendable (URLSessionTask) -> Bool) {
        session.getAllTasks { all in all.filter(matches).forEach { $0.cancel() } }
    }
}

extension BackgroundTransport: URLSessionDataDelegate {
    /// The same pin check as every other request. Without a stored pin nothing is trusted: a paired Studio
    /// that speaks HTTPS always has one.
    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask,
                                didReceive challenge: URLAuthenticationChallenge,
                                completionHandler: @escaping (URLSession.AuthChallengeDisposition,
                                                              URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        let id = task.taskIdentifier
        let pin = Keychain.load(Keychain.pinAccount)
        let refuse = { @Sendable in MainActor.assumeIsolated { _ = self.refusedKey.insert(id) } }
        guard let pin else {
            refuse()
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        PinningDelegate(pin: pin).urlSession(session, didReceive: challenge) { disposition, credential in
            if disposition == .cancelAuthenticationChallenge { refuse() }
            completionHandler(disposition, credential)
        }
    }

    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64,
                                totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
        let id = task.taskIdentifier
        let label = task.taskDescription
        MainActor.assumeIsolated {
            if let ours = TransportTask(id: id, label: label) { onSending?(ours, totalBytesSent) }
        }
    }

    nonisolated func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        let id = dataTask.taskIdentifier
        MainActor.assumeIsolated { answers[id, default: Data()].append(data) }
    }

    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        let id = task.taskIdentifier
        let label = task.taskDescription
        let status = (task.response as? HTTPURLResponse)?.statusCode
        let failure = error.map { $0 as NSError }
        let droppedBySystem = failure?.userInfo[NSURLErrorBackgroundTaskCancelledReasonKey] != nil
        let why = error?.localizedDescription
        MainActor.assumeIsolated {
            let data = answers.removeValue(forKey: id) ?? Data()
            let wrongKey = refusedKey.remove(id) != nil
            guard let ours = TransportTask(id: id, label: label) else { return }
            let result: TransportResult
            if wrongKey {
                result = .failed(.pinMismatch)
            } else if droppedBySystem {
                result = .interrupted
            } else if let why {
                result = .failed(.unreachable(why))
            } else if let status {
                result = .answer(status, data)
            } else {
                result = .failed(.unreachable("no HTTP answer"))
            }
            onComplete?(ours, result)
        }
    }

    nonisolated func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        MainActor.assumeIsolated { onEventsDelivered?() }
    }
}

/// The system allows one background session under one name, so its two users share it: a task belongs to
/// the capture queue when its send's name says so, and otherwise to "Add photographs".
@MainActor
final class TransportSplit {
    static let livePrefix = "live:"
    let staged: TransportLane
    let live: TransportLane

    init(_ base: UploadTransport) {
        let staged = TransportLane(base) { !$0.hasPrefix(TransportSplit.livePrefix) }
        let live = TransportLane(base) { $0.hasPrefix(TransportSplit.livePrefix) }
        base.onComplete = { task, result in
            (live.owns(task.sendID) ? live : staged).onComplete?(task, result)
        }
        base.onSending = { task, sent in (live.owns(task.sendID) ? live : staged).onSending?(task, sent) }
        self.staged = staged
        self.live = live
    }
}

/// One user's view of the shared uploader: it sees, and can cancel, only its own tasks.
@MainActor
final class TransportLane: UploadTransport {
    var onComplete: ((TransportTask, TransportResult) -> Void)?
    var onSending: ((TransportTask, Int64) -> Void)?
    let owns: (String) -> Bool
    private let base: UploadTransport

    init(_ base: UploadTransport, owns: @escaping (String) -> Bool) {
        self.base = base
        self.owns = owns
    }

    func start(_ job: UploadJob) -> Int { base.start(job) }
    func tasks() async -> [TransportTask] { await base.tasks().filter { owns($0.sendID) } }
    func cancel(_ tasks: [TransportTask]) { base.cancel(tasks.filter { owns($0.sendID) }) }
    func cancel(sendID: String) { if owns(sendID) { base.cancel(sendID: sendID) } }
}

// MARK: The app's side

/// The app's one sender, made at launch so that the system's answers find it.
@MainActor
enum Sends {
    static let transport = BackgroundTransport()
    private static let split = TransportSplit(transport)
    private static let pinning = PinningDelegate(pin: nil)
    private static let session = URLSession(configuration: .default, delegate: pinning, delegateQueue: nil)

    static let coordinator = SendCoordinator(store: .standard, transport: split.staged, client: { client() },
                                             host: .application)

    static let queue = UploadQueue(transport: split.live, host: .application)

    /// Read each time: the phone may have been paired again since.
    static func client() -> StudioClient? {
        let defaults = UserDefaults.standard
        let scheme = defaults.string(forKey: Prefs.schemeKey) ?? "http"
        let pin = Keychain.load(Keychain.pinAccount)
        // Nothing is sent to a Studio whose pin the person has not yet compared.
        guard !defaults.bool(forKey: Prefs.pinUnconfirmedKey),
              let token = Keychain.load(), scheme != "https" || pin != nil,
              let base = StudioClient.apiBase(from: defaults.string(forKey: Prefs.addressKey) ?? "",
                                              scheme: scheme) else { return nil }
        pinning.pin = pin
        return StudioClient(base: base, token: token, session: session)
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    /// The capture screen is held upright: its guides are drawn for one way round.
    private static var portraitOnly = false

    static func lockPortrait(_ on: Bool) {
        portraitOnly = on
        for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
            scene.windows.first?.rootViewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
            if on { scene.requestGeometryUpdate(.iOS(interfaceOrientations: .portrait)) }
        }
    }

    func application(_ application: UIApplication, supportedInterfaceOrientationsFor window: UIWindow?)
        -> UIInterfaceOrientationMask { Self.portraitOnly ? .portrait : .allButUpsideDown }

    private var eventsDone: (() -> Void)?
    /// The session had handed everything over before the system gave the handler to call.
    private var delivered = false

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        _ = Sends.coordinator
        _ = Sends.queue
        Self.watchTheFront(Sends.queue, on: .default)
        Sends.transport.onEventsDelivered = { [weak self] in self?.wake() }
        Self.open(Sends.queue, client: Sends.client(), then: Sends.transport.connect)
        return true
    }

    func application(_ application: UIApplication, handleEventsForBackgroundURLSession identifier: String,
                     completionHandler: @escaping () -> Void) {
        guard identifier == BackgroundTransport.identifier else { return completionHandler() }
        eventsDone = completionHandler
        Sends.transport.connect()
        if delivered { wake() }
    }

    /// The queue is loaded before the session is connected, so no answer finds it empty: the system may have
    /// started the app for its answers, or the person may open it while they wait.
    static func open(_ queue: UploadQueue, client: StudioClient?, then connect: () -> Void) {
        queue.load(client: client)
        connect()
    }

    /// Entering the background, not resigning active: Control Center or a banner leaves the upload going.
    static func watchTheFront(_ queue: UploadQueue, on center: NotificationCenter) {
        center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { queue.leave() }
        }
        center.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { queue.comeBack() }
        }
    }

    /// Uses the time the system gives to prepare and hand over more, then tells it the app is done.
    private func wake() {
        let done = eventsDone
        eventsDone = nil
        delivered = done == nil && UIApplication.shared.applicationState == .background
        var borrowed = UIBackgroundTaskIdentifier.invalid
        var told = false
        let finish = {
            guard !told else { return }
            told = true
            done?()
            if borrowed != .invalid { UIApplication.shared.endBackgroundTask(borrowed) }
        }
        borrowed = UIApplication.shared.beginBackgroundTask(withName: "Sending photographs") { finish() }
        Task {
            async let live: Void = Sends.queue.delivered()
            await Sends.coordinator.prepareAndClose()
            await live
            finish()
        }
    }
}
