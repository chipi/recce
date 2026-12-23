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
            case .pair: PairView()
            case .projects: ProjectsView()
            case .capture: CaptureView()
            }
        }
    }
}
