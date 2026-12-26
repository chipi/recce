import SwiftUI

/// Whether the app and the Studio understand each other, from the numbers the Studio sends. A number a Studio
/// does not send blocks nothing: one from before the numbers works as it did.
enum ApiGate: Equatable {
    case fine, updateApp, updateStudio

    static func of(api: Int?, minAppApi: Int?) -> ApiGate {
        if let minAppApi, minAppApi > StudioClient.appApi { return .updateApp }
        if let api, api < StudioClient.minStudioApi { return .updateStudio }
        return .fine
    }

    var words: String? {
        switch self {
        case .fine: return nil
        case .updateApp: return "This Studio needs a newer Recce app: update the app."
        case .updateStudio: return "This Studio is older than the app: update the Studio."
        }
    }
}

/// What the paired Studio last said. While it is not `fine` nothing is sent, and nothing is deleted.
@MainActor
final class StudioStanding: ObservableObject {
    static let shared = StudioStanding()
    @Published private(set) var gate = ApiGate.fine

    var blocks: Bool { gate != .fine }

    func heard(api: Int?, minAppApi: Int?) { gate = ApiGate.of(api: api, minAppApi: minAppApi) }

    /// A 426 from any route.
    func refused() { gate = .updateApp }

    /// Another pairing starts clean.
    func reset() { gate = .fine }
}

struct ApiNotice: View {
    @ObservedObject private var standing = StudioStanding.shared

    var body: some View {
        if let words = standing.gate.words {
            Label(words, systemImage: "arrow.up.circle.fill")
                .font(.footnote.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 16).padding(.vertical, 10)
                .foregroundStyle(.black)
                .background(Ink.warn)
        }
    }
}
