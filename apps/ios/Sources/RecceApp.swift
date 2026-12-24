import SwiftUI

@main
struct RecceApp: App {
    @StateObject private var app = AppState()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(app)
                .onOpenURL { app.open($0) }
                .onChange(of: scenePhase) { _, phase in if phase == .active { app.cameToForeground() } }
                .task {
                    #if DEBUG
                    // `simctl launch <device> <bundle> -pairURL 'recce://pair?…'` pairs without the system's open prompt.
                    let args = ProcessInfo.processInfo.arguments
                    if let i = args.firstIndex(of: "-pairURL"), i + 1 < args.count, let url = URL(string: args[i + 1]) {
                        app.open(url)
                    }
                    // `-addPhotographs` opens that sheet, for simulator checks.
                    if args.contains("-addPhotographs") { app.splashDone() }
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
        NavigationStack {
            switch app.stage {
            case .splash: SplashView()
            case .pair: PairView()
            case .start: StartView()
            case .capture: CaptureView(live: app.live, capture: app.capture, queue: app.queue)
            case .end: EndRunView()
            }
        }
        .preferredColorScheme(.dark)
    }
}
