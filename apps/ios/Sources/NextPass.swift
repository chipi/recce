import SwiftUI

/// "Before the next pass" (GET /projects/{id}/next-pass). The Studio chooses, ranks and words it; the app
/// draws it.
struct NextPass: Decodable, Equatable {
    struct Picture: Decodable, Equatable {
        struct Mark: Decodable, Equatable {
            let x: Double
            let y: Double
        }
        let runId: String
        let photoId: String
        /// Degrees clockwise that stand the picture upright; the mark is on the upright picture.
        var turn: Int? = nil
        var mark: Mark? = nil
    }

    struct Thing: Decodable, Equatable, Identifiable {
        let id: String
        let number: Int
        var state: String? = nil
        let `do`: String
        let why: String
        var `where`: String? = nil
        var picture: Picture? = nil
        /// A gap of the live preview, which the capture screen can guide to.
        var gapId: String? = nil
    }

    /// "none" without a finished pass, "computing" while the Studio reads it, else "ready".
    let state: String
    var retryAfterS: Double? = nil
    var title: String? = nil
    var change: String? = nil
    var added: String? = nil
    var headline: String? = nil
    var things: [Thing]? = nil
    var fixed: [Thing.Fixed]? = nil
    var top: Int? = nil
    var note: String? = nil
    var cannotTell: [String]? = nil

    var all: [Thing] { things ?? [] }

    func shown(all showAll: Bool) -> [Thing] { showAll ? all : Array(all.prefix(top ?? 3)) }

    var cut: Bool { all.count > (top ?? 3) }
}

extension NextPass.Thing {
    struct Fixed: Decodable, Equatable, Identifiable {
        let id: String
        let number: Int
        let `do`: String
    }
}

/// What stands at the foot of a project's screen.
enum NextBlock: Equatable {
    /// Today's "Next capture": no pass, or a Studio that does not say what to do before the next one.
    case capture
    case reading
    case beforeNextPass(NextPass)

    init(_ answer: NextPass?, hasPass: Bool) {
        switch answer?.state {
        case "ready" where hasPass: self = .beforeNextPass(answer!)
        case "computing" where hasPass: self = .reading
        default: self = .capture
        }
    }

    /// The full pass the block ends with, where the Studio offers one: there is something new to run it on.
    static func fullPass(_ starts: [PhoneOffers.Offer]) -> PhoneOffers.Offer? {
        starts.first { $0.id == "full-pass" }
    }
}

/// One thing to do: its number, what to do, why, and the photograph that shows where.
struct NextThingCard<Picture: View, Action: View>: View {
    let thing: NextPass.Thing
    @ViewBuilder let picture: () -> Picture
    @ViewBuilder let action: () -> Action

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text("\(thing.number)").font(.headline.monospacedDigit()).foregroundStyle(Ink.onAccent)
                    .padding(.horizontal, 10).padding(.vertical, 3).background(Ink.warn, in: Capsule())
                Text(thing.do).font(.headline).fixedSize(horizontal: false, vertical: true)
            }
            picture()
            Text(thing.why).font(.subheadline).fixedSize(horizontal: false, vertical: true)
            let note = [thing.where, thing.state == "open" ? "Still to do since the pass before." : nil]
                .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " ")
            if !note.isEmpty { Text(note).font(.footnote).foregroundStyle(Ink.dim) }
            action()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(Ink.panel, in: RoundedRectangle(cornerRadius: 18))
    }
}

/// A photograph stood upright, with a circle where the place is.
struct MarkedPhotograph: View {
    let image: UIImage
    let mark: NextPass.Picture.Mark?

    var body: some View {
        Image(uiImage: image).resizable().scaledToFit()
            .overlay {
                if let mark {
                    GeometryReader { geo in
                        let side = min(geo.size.width, geo.size.height) * 0.3
                        ZStack {
                            Circle().stroke(.black.opacity(0.6), lineWidth: 8)
                            Circle().stroke(Ink.warn, lineWidth: 4)
                        }
                        .frame(width: side, height: side)
                        .position(x: geo.size.width * mark.x, y: geo.size.height * mark.y)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .accessibilityLabel(mark == nil ? "A photograph near the place" : "A photograph with the place circled")
    }

    static func stood(_ image: UIImage, turn: Int) -> UIImage {
        let turns: [Int: UIImage.Orientation] = [90: .right, 180: .down, 270: .left]
        guard let held = turns[turn], let cg = image.cgImage else { return image }
        return UIImage(cgImage: cg, scale: 1, orientation: held)
    }
}

struct NextPicture: View {
    let projectID: String
    let picture: NextPass.Picture
    @EnvironmentObject var app: AppState
    @State private var image: UIImage?

    var body: some View {
        Group {
            if let image {
                MarkedPhotograph(image: image, mark: picture.mark)
            } else {
                RoundedRectangle(cornerRadius: 14).fill(Ink.faint).aspectRatio(4 / 3, contentMode: .fit)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: 240)
        .task(id: "\(picture.runId)/\(picture.photoId)") {
            guard let client = app.client,
                  let data = try? await client.thumb(projectID: projectID,
                                                     photo: .init(runId: picture.runId, photoId: picture.photoId),
                                                     size: 512),
                  let plain = UIImage(data: data) else { return }
            image = MarkedPhotograph.stood(plain, turn: picture.turn ?? 0)
        }
    }
}

/// The block on a project's screen, and its "Show all".
struct BeforeNextPass<Picture: View>: View {
    let block: NextPass
    /// The gaps "Show me" can guide to now.
    var guided: Set<String> = []
    let canStart: Bool
    let fullPass: PhoneOffers.Offer?
    let capture: () -> Void
    let photographs: () -> Void
    let start: () -> Void
    let show: (String) -> Void
    @ViewBuilder let picture: (NextPass.Picture) -> Picture
    @State private var showAll = false
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(block.title ?? "Before the next pass").font(.title3.weight(.bold)).accessibilityAddTraits(.isHeader)
            if let change = block.change { Text(change).font(.headline).foregroundStyle(Ink.truth) }
            if let added = block.added {
                Label(added, systemImage: "exclamationmark.circle").font(.subheadline).foregroundStyle(Ink.warn)
            }
            if let headline = block.headline { Text(headline).font(.headline) }
            ForEach(block.shown(all: false)) { card($0) }
            if block.cut {
                Button { showAll = true } label: {
                    Text("Show all (\(block.all.count))").font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 56)
                        .background(Ink.raised, in: Capsule())
                }
                .buttonStyle(.plain)
            }
            if let note = block.note { Text(note).font(.subheadline) }
            if let cannot = block.cannotTell, !cannot.isEmpty {
                Text(cannot.joined(separator: " ")).font(.footnote).foregroundStyle(Ink.dim)
            }
            actions
        }
        .sheet(isPresented: $showAll) {
            NavigationStack {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) { ForEach(block.all) { card($0) } }.padding(16)
                }
                .background(Ink.bg.ignoresSafeArea())
                .foregroundStyle(.white)
                .navigationTitle(block.title ?? "Before the next pass")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { Button("Done") { showAll = false } }
            }
        }
    }

    private func card(_ thing: NextPass.Thing) -> some View {
        NextThingCard(thing: thing) {
            if let shown = thing.picture { picture(shown) }
        } action: {
            if let gap = thing.gapId, guided.contains(gap) {
                Button { showAll = false; show(gap) } label: {
                    Label("Show me", systemImage: "scope").font(.headline).frame(minHeight: 44)
                }
                .disabled(!canStart)
            }
        }
    }

    @ViewBuilder private var actions: some View {
        let layout = type.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 10))
            : AnyLayout(HStackLayout(spacing: 10))
        layout {
            big("Capture", "camera.viewfinder", primary: true, action: capture)
            big("Photographs", "photo.on.rectangle", action: photographs)
        }
        if let fullPass {
            big(fullPass.label, "play.fill", action: start).disabled(fullPass.reason != nil)
                .opacity(fullPass.reason == nil ? 1 : 0.5)
            if let reason = fullPass.reason { Text(reason).font(.footnote).foregroundStyle(Ink.dim) }
        }
    }

    private func big(_ title: String, _ icon: String, primary: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: icon).font(.headline)
                .frame(maxWidth: .infinity, minHeight: 56)
                .background(primary ? Ink.accent : Ink.raised, in: Capsule())
                .foregroundStyle(primary ? Ink.onAccent : .white)
        }
        .buttonStyle(.plain)
        .disabled(!canStart)
        .opacity(canStart ? 1 : 0.5)
    }
}
