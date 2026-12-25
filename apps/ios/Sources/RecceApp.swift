import SwiftUI

@main
struct RecceApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var app = AppState()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(app).environmentObject(Sends.coordinator)
                .onOpenURL { app.open($0) }
                .onChange(of: scenePhase) { _, phase in
                    guard phase == .active else { return }
                    app.cameToForeground()
                    Sends.coordinator.resume()
                }
                .task {
                    #if DEBUG
                    // `simctl launch <device> <bundle> -pairURL 'recce://pair?…'` pairs without the system's open prompt.
                    let args = ProcessInfo.processInfo.arguments
                    if let i = args.firstIndex(of: "-pairURL"), i + 1 < args.count, let url = URL(string: args[i + 1]) {
                        app.open(url)
                    }
                    // `-addPhotographs` opens that sheet, for simulator checks.
                    if args.contains("-addPhotographs") { app.splashDone() }
                    // `-sendFolder <path>` sends that folder's files to the chosen project, for simulator checks.
                    if let i = args.firstIndex(of: "-sendFolder"), i + 1 < args.count {
                        let project = app.project ?? ProjectSummary(id: "p", name: "Kitchen2", photoCount: nil)
                        app.splashDone()
                        let folder = URL(fileURLWithPath: args[i + 1])
                        let found = (try? FileManager.default.contentsOfDirectory(
                            at: folder, includingPropertiesForKeys: nil)) ?? []
                        _ = await Sends.coordinator.send(
                            found.sorted { $0.path < $1.path }.map(PhotoSource.file), to: project.id,
                            named: project.name, device: "Simulator", workflow: nil)
                    }
                    // `-endRun` ends the restored run once its queue is empty, for simulator checks.
                    if args.contains("-endRun"), app.run != nil {
                        app.splashDone()
                        while app.queue.waiting > 0 { try? await Task.sleep(nanoseconds: 500_000_000) }
                        await app.endRun(dropUnsent: false)
                    }
                    // `-captureIn <project id>` (or `new`) skips the splash and starts a run, for simulator checks.
                    if let i = args.firstIndex(of: "-captureIn"), i + 1 < args.count {
                        if args[i + 1] == "new" { app.project = nil }
                        else { app.choose(ProjectSummary(id: args[i + 1], name: args[i + 1], photoCount: nil)) }
                        app.splashDone()
                        await app.startCapture(guided: args.contains("-guided"))
                    }
                    #endif
                }
        }
    }
}

struct RootView: View {
    @EnvironmentObject var app: AppState

    var body: some View {
        Group {
            // The home has its own stack: a pushed project would otherwise cover the capture screen.
            if app.stage == .start {
                HomeView()
            } else {
                NavigationStack {
                    switch app.stage {
                    case .splash: SplashView()
                    case .pair: PairView()
                    case .start: EmptyView()
                    case .capture: CaptureView(live: app.live, capture: app.capture, queue: app.queue)
                    case .end: EndRunView()
                    }
                }
            }
        }
        .preferredColorScheme(.dark)
    }
}
