import SwiftUI
import WebKit

/// Whether a project has results to show.
enum ResultsEntry: Equatable {
    case open, noFullPass

    init(_ project: ProjectSummary) { self = project.hasFullPass == true ? .open : .noFullPass }
}

/// The paired Studio as the web view sees it: its results pages, and nothing else of it or of anywhere.
struct ResultsSite: Equatable {
    let host: String
    let port: Int?
    let token: String
    let pin: String?

    init?(apiBase: URL, token: String, pin: String?) {
        guard apiBase.scheme?.lowercased() == "https",
              let host = apiBase.host?.lowercased(), !host.isEmpty else { return nil }
        self.host = host
        self.port = apiBase.port == 443 ? nil : apiBase.port
        self.token = token
        self.pin = pin
    }

    /// As the page's `location.origin` says it.
    var origin: String {
        let name = host.contains(":") ? "[\(host)]" : host
        return "https://\(name)" + (port.map { ":\($0)" } ?? "")
    }

    /// The results page of a project, or the plan's before its next pass.
    func page(projectID: String, plan: Bool = false) -> URL? {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-_")
        guard let id = projectID.addingPercentEncoding(withAllowedCharacters: allowed), !id.isEmpty else { return nil }
        return URL(string: "\(origin)/phone/projects/\(id)" + (plan ? "/plan" : ""))
    }

    /// The phone's pages and the API, on the paired Studio; a link to anywhere else goes nowhere.
    func allows(_ url: URL) -> Bool {
        guard url.scheme?.lowercased() == "https", url.host?.lowercased() == host, url.user == nil,
              (url.port == 443 ? nil : url.port) == port else { return false }
        let path = url.standardized.path
        return path.hasPrefix("/phone/") || path.hasPrefix("/api/v1/")
    }

    /// Whether the page shown is no longer one of the phone's. The navigation delegate is not asked
    /// when a page's script changes the address, so the view's address is watched.
    func leftPhonePages(_ url: URL) -> Bool {
        !(allows(url) && url.standardized.path.hasPrefix("/phone/"))
    }

    /// Calls `left` when the view's address is no longer a phone page's, however it was changed.
    func watch(_ web: WKWebView, left: @escaping () -> Void) -> NSKeyValueObservation {
        web.observe(\.url, options: [.new]) { _, change in
            guard let url = change.newValue ?? nil, leftPhonePages(url) else { return }
            DispatchQueue.main.async(execute: left)
        }
    }

    /// Puts the phone's token where the Studio's pages look for it, before any of their scripts run.
    var tokenScript: String {
        func quoted(_ s: String) -> String {
            String(data: (try? JSONEncoder().encode(s)) ?? Data("\"\"".utf8), encoding: .utf8) ?? "\"\""
        }
        // JSON escapes a slash, which a JavaScript string reads as a slash.
        return "if (location.origin === \(quoted(origin))) localStorage.setItem('recce.studio.token', \(quoted(token)));"
    }
}

/// A project's results, or its plan before the next pass, full screen: the Studio's page for a phone.
struct ResultsView: View {
    let project: ProjectSummary
    var plan = false
    @EnvironmentObject var app: AppState
    @Environment(\.dismiss) private var dismiss
    @State private var load = 0
    @State private var problem: String?
    @State private var unloaded = false

    var body: some View {
        if let demo = app.demo { SampleResultsView(demo: demo) } else { studioPage }
    }

    private var studioPage: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Button { dismiss() } label: { Label("Close", systemImage: "xmark") }
                Text(project.name).font(.headline).frame(maxWidth: .infinity).multilineTextAlignment(.center)
                Button {
                    problem = nil
                    unloaded = false
                    load += 1
                } label: { Label("Reload", systemImage: "arrow.clockwise") }
            }
            .font(.subheadline)
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            if unloaded {
                say("The phone ran low on memory, so the results were unloaded. Reload shows them again.")
            } else if let problem {
                say(problem)
            } else if let site = app.resultsSite, let url = site.page(projectID: project.id, plan: plan) {
                ResultsWeb(site: site, url: url, failed: { problem = $0 }, gone: { unloaded = true })
                    .id(load)
                    .ignoresSafeArea(.container, edges: .bottom)
            } else {
                say("This phone is not paired with a Studio.")
            }
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
        .onAppear {
            Awake.shared.set("results", true)
        }
        .onDisappear { Awake.shared.set("results", false) }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didReceiveMemoryWarningNotification)) { _ in
            unloaded = true
        }
    }

    private func say(_ text: String) -> some View {
        Text(text).font(.callout).foregroundStyle(Ink.dim).multilineTextAlignment(.center)
            .padding(32).frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct ResultsWeb: UIViewRepresentable {
    let site: ResultsSite
    let url: URL
    let failed: (String) -> Void
    let gone: () -> Void

    func makeCoordinator() -> Coordinator { Coordinator(site: site, failed: failed, gone: gone) }

    func makeUIView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        // Nothing is kept on the phone between openings: not the token, not the models.
        configuration.websiteDataStore = .nonPersistent()
        configuration.userContentController.addUserScript(
            WKUserScript(source: site.tokenScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = context.coordinator
        web.allowsLinkPreview = false
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.bounces = false
        web.scrollView.contentInsetAdjustmentBehavior = .never
        #if DEBUG
        web.isInspectable = true
        #endif
        var request = URLRequest(url: url)
        StudioClient.identify(&request, token: nil)
        context.coordinator.addressWatch = site.watch(web) { [weak web, request] in web?.load(request) }
        web.load(request)
        return web
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}

    static func dismantleUIView(_ uiView: WKWebView, coordinator: Coordinator) {
        coordinator.addressWatch = nil
        uiView.stopLoading()
        uiView.navigationDelegate = nil
    }

    final class Coordinator: NSObject, WKNavigationDelegate {
        private let site: ResultsSite
        private let failed: (String) -> Void
        private let gone: () -> Void
        private var told = false
        var addressWatch: NSKeyValueObservation?

        init(site: ResultsSite, failed: @escaping (String) -> Void, gone: @escaping () -> Void) {
            self.site = site
            self.failed = failed
            self.gone = gone
        }

        private func tell(_ text: String) {
            guard !told else { return }
            told = true
            DispatchQueue.main.async { self.failed(text) }
        }

        func webView(_ webView: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                     completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
            let answer = Pin.answer(challenge, expected: site.pin, trustFirst: false)
            if answer.disposition == .cancelAuthenticationChallenge {
                tell(StudioError.pinMismatch.localizedDescription)
            }
            completionHandler(answer.disposition, answer.credential)
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            decisionHandler(action.request.url.map(site.allows) == true ? .allow : .cancel)
        }

        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            if response.isForMainFrame, let http = response.response as? HTTPURLResponse, http.statusCode >= 400 {
                tell("The Studio did not give the results page (HTTP \(http.statusCode)). Update the Studio.")
                decisionHandler(.cancel)
            } else {
                decisionHandler(.allow)
            }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            report(error)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            report(error)
        }

        private func report(_ error: Error) {
            let e = error as NSError
            // What this delegate cancelled itself: it has said why, or there is nothing to say.
            if e.code == NSURLErrorCancelled || (e.domain == "WebKitErrorDomain" && e.code == 102) { return }
            tell("The results did not load: \(error.localizedDescription)")
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            DispatchQueue.main.async { self.gone() }
        }
    }
}
