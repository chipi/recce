import SwiftUI

@main
struct RecceApp: App {
    @StateObject private var app = AppState()

    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(app)
                .onOpenURL { app.open($0) }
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
