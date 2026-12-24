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
    var onSending: ((TransportTask) -> Void)?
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
        if let token = job.token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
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
            if let ours = TransportTask(id: id, label: label) { onSending?(ours) }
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

// MARK: The app's side

/// The app's one sender, made at launch so that the system's answers find it.
@MainActor
enum Sends {
    static let transport = BackgroundTransport()

    static let coordinator: SendCoordinator = {
        let pinning = PinningDelegate(pin: nil)
        let session = URLSession(configuration: .default, delegate: pinning, delegateQueue: nil)
        return SendCoordinator(store: .standard, transport: transport, client: {
            // Read each time: the phone may have been paired again since.
            let defaults = UserDefaults.standard
            let scheme = defaults.string(forKey: Prefs.schemeKey) ?? "http"
            let pin = Keychain.load(Keychain.pinAccount)
            guard let token = Keychain.load(), scheme != "https" || pin != nil,
                  let base = StudioClient.apiBase(from: defaults.string(forKey: Prefs.addressKey) ?? "",
                                                  scheme: scheme) else { return nil }
            pinning.pin = pin
            return StudioClient(base: base, token: token, session: session)
        }, host: .application)
    }()
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    private var eventsDone: (() -> Void)?
    /// The session had handed everything over before the system gave the handler to call.
    private var delivered = false

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        _ = Sends.coordinator
        Sends.transport.onEventsDelivered = { [weak self] in self?.wake() }
        Sends.transport.connect()
        return true
    }

    func application(_ application: UIApplication, handleEventsForBackgroundURLSession identifier: String,
                     completionHandler: @escaping () -> Void) {
        guard identifier == BackgroundTransport.identifier else { return completionHandler() }
        eventsDone = completionHandler
        Sends.transport.connect()
        if delivered { wake() }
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
            await Sends.coordinator.prepareAndClose()
            finish()
        }
    }
}
