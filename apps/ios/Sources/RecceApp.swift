import SwiftUI

@main
struct RecceApp: App {
    @StateObject private var app = AppState()

    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(app)
                .onOpenURL { app.open($0) }
                .task {
                    #if DEBUG
                    // `simctl launch <device> <bundle> -pairURL 'recce://pair?…'` pairs without the system's open prompt.
                    let args = ProcessInfo.processInfo.arguments
                    if let i = args.firstIndex(of: "-pairURL"), i + 1 < args.count, let url = URL(string: args[i + 1]) {
                        app.open(url)
                    }
                    // `-captureIn <project id>` skips the splash and starts a run there, for simulator checks.
                    if let i = args.firstIndex(of: "-captureIn"), i + 1 < args.count {
                        app.choose(ProjectSummary(id: args[i + 1], name: args[i + 1], photoCount: nil))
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
            case .capture: CaptureView(live: app.live)
            case .end: EndRunView()
            }
        }
        .preferredColorScheme(.dark)
    }
}
