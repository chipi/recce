import Foundation
import Network
import SwiftUI

/// What a photograph or a video may travel over. The system holds every upload to it: a request made for
/// Wi-Fi alone never leaves over mobile data, whatever the app has noticed of the network.
struct NetworkRule: Equatable {
    var cellular = false
    /// Mobile data, and a Wi-Fi that is one: another phone's hotspot.
    var expensive = false
    /// Low Data Mode.
    var constrained = false

    static let wifiOnly = NetworkRule()
    /// The person allows mobile data: Low Data Mode, which asks the same of every app, still holds.
    static let mobile = NetworkRule(cellular: true, expensive: true)
    /// The person said "now" for this batch.
    static let any = NetworkRule(cellular: true, expensive: true, constrained: true)

    static func of(batchAllowed: Bool, defaults: UserDefaults = .standard) -> NetworkRule {
        if batchAllowed { return .any }
        return defaults.bool(forKey: Prefs.mobileDataKey) ? .mobile : .wifiOnly
    }

    func apply(to request: inout URLRequest) {
        request.allowsCellularAccess = cellular
        request.allowsExpensiveNetworkAccess = expensive
        request.allowsConstrainedNetworkAccess = constrained
    }

    init(cellular: Bool = false, expensive: Bool = false, constrained: Bool = false) {
        self.cellular = cellular
        self.expensive = expensive
        self.constrained = constrained
    }

    /// What a request was made with, as the system kept it with its task.
    init(of request: URLRequest) {
        self.init(cellular: request.allowsCellularAccess, expensive: request.allowsExpensiveNetworkAccess,
                  constrained: request.allowsConstrainedNetworkAccess)
    }

    /// Why nothing under this rule leaves over `path`; nil when it may, or when there is no network at all,
    /// which is another matter.
    func waits(on path: NetworkPath) -> NetworkWait? {
        guard path.connected else { return nil }
        if path.expensive && !expensive { return .wifi }
        if path.constrained && !constrained { return .lowData }
        return nil
    }
}

struct NetworkPath: Equatable {
    var connected = true
    var expensive = false
    var constrained = false
}

enum NetworkWait: Equatable {
    case wifi, lowData

    var title: String { self == .wifi ? "Waiting for Wi-Fi" : "Waiting: Low Data Mode is on" }
    /// Where it ends a line about something else.
    var inLine: String { self == .wifi ? "waiting for Wi-Fi" : "waiting: Low Data Mode is on" }

    func button(_ size: String?) -> String {
        let what = self == .wifi ? "Send now over mobile data" : "Send now despite Low Data Mode"
        return size.map { "\(what) (\($0))" } ?? what
    }
}

/// What waits for another network: how many files and how much.
struct MobileWait: Equatable {
    let why: NetworkWait
    let count: Int
    let bytes: Int64
    /// Some of the files are not read yet, so their size is taken from the others'.
    var approximate = false
    var noun = "photograph"
    /// Whose they are, where all are one project's: two cards are told apart by it.
    var project: String?

    var size: String? {
        guard bytes > 0 else { return nil }
        let said = ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
        return approximate ? "about \(said)" : said
    }

    var line: String {
        let counted = "\(count) \(noun)\(count == 1 ? "" : "s")"
        return [project, counted, size].compactMap { $0 }.joined(separator: " · ")
    }

    /// Asked once when a capture starts and only mobile data is there.
    static let question = "Photographs sent as you capture build the preview, a few MB of your data plan each. "
        + "Kept for Wi-Fi they stay on the phone, and there is no preview until they are sent."

    static let why = "Photographs and videos go over Wi-Fi only, so that they do not use your data plan. "
        + "Settings can change that."
}

/// What the phone is connected to.
@MainActor
final class NetworkWatch {
    private(set) var path: NetworkPath
    private var listeners: [() -> Void] = []
    private var monitor: NWPathMonitor?

    init(path: NetworkPath = NetworkPath()) { self.path = path }

    static let shared: NetworkWatch = {
        let watch = NetworkWatch()
        watch.start()
        return watch
    }()

    private func start() {
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { [weak self] found in
            let path = NetworkPath(connected: found.status == .satisfied, expensive: found.isExpensive,
                                   constrained: found.isConstrained)
            Task { @MainActor in self?.set(path) }
        }
        monitor.start(queue: DispatchQueue(label: "io.github.chipi.recce.capture.network"))
        self.monitor = monitor
    }

    func set(_ path: NetworkPath) {
        guard path != self.path else { return }
        self.path = path
        listeners.forEach { $0() }
    }

    func onChange(_ listener: @escaping () -> Void) { listeners.append(listener) }
}

/// Everything on the phone that waits for another network: the send's files and the captured photographs.
struct WaitingCards: View {
    @ObservedObject var queue: UploadQueue
    @ObservedObject var sends: SendCoordinator

    var body: some View {
        if let wait = sends.mobileWait {
            MobileWaitCard(wait: wait) { sends.sendNowOverMobile() }
        }
        QueueWaitCard(queue: queue)
    }
}

/// Photographs that wait for Wi-Fi: how many, how much, and the one button that sends this batch now.
struct MobileWaitCard: View {
    let wait: MobileWait
    let send: () -> Void
    /// Said until a first wait is over.
    @State private var explain = !UserDefaults.standard.bool(forKey: Prefs.mobileDataExplainedKey)

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(wait.why.title, systemImage: wait.why == .wifi ? "wifi.slash" : "leaf")
                .font(.headline).foregroundStyle(Ink.warn)
            Text(wait.line).font(.subheadline.monospacedDigit())
            if explain && wait.why == .wifi {
                Text(MobileWait.why).font(.footnote).foregroundStyle(Ink.dim)
            }
            Button(action: send) {
                Text(wait.why.button(wait.size))
                    .font(.subheadline.weight(.semibold))
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .padding(.horizontal, 10)
                    .background(Ink.faint, in: Capsule())
            }
            .buttonStyle(.plain)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Ink.panel, in: RoundedRectangle(cornerRadius: 18))
        .onDisappear { UserDefaults.standard.set(true, forKey: Prefs.mobileDataExplainedKey) }
    }
}

/// The captured photographs that wait, wherever the queue is spoken of.
struct QueueWaitCard: View {
    @ObservedObject var queue: UploadQueue

    var body: some View {
        if let wait = queue.mobileWait {
            MobileWaitCard(wait: wait) { queue.sendNowOverMobile() }
        }
    }
}
