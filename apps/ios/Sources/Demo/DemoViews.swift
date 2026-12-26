import SwiftUI

/// Says on every screen that this is the demo, with the way out.
struct DemoBanner: View {
    let pair: () -> Void

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { words; Spacer(minLength: 0); way }
            VStack(alignment: .leading, spacing: 4) { words; way }.frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(.footnote.weight(.semibold))
        .padding(.horizontal, 16)
        .foregroundStyle(Ink.onAccent)
        .background(Ink.accent)
    }

    private var words: some View {
        Text(DemoWords.banner).fixedSize(horizontal: false, vertical: true).padding(.vertical, 6)
    }

    private var way: some View {
        Button(action: pair) {
            Label("Pair a Studio", systemImage: "qrcode").underline().frame(minHeight: 44).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// What the end of a run says in the demo, where the Studio's report would be.
struct DemoEndView: View {
    @EnvironmentObject var app: AppState

    var body: some View {
        let taken = app.summary?.taken ?? 0
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("RUN ENDED").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
                Text("\(taken) photograph\(taken == 1 ? "" : "s") taken").font(.title.weight(.heavy))
                Text(DemoWords.endOfRun).font(.subheadline).foregroundStyle(Ink.dim)
                Button { app.doneWithSummary() } label: {
                    Text("Done").font(.headline).frame(maxWidth: .infinity, minHeight: 54)
                        .background(Ink.raised, in: Capsule())
                }
                .padding(.top, 8)
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
    }
}

/// The sample's results: its model, turned by hand, and what is said about it under it.
struct SampleResultsView: View {
    let demo: DemoStudio
    @EnvironmentObject var app: AppState
    @Environment(\.dismiss) private var dismiss
    @State private var fit = 0

    var body: some View {
        let sample = demo.sample
        let blocks = ProjectBlocks(project: sample.project, detail: sample.detail, phone: sample.phone,
                                   size: sample.scale, send: nil, waiting: [], keptVideos: (0, 0), reachable: true)
        VStack(spacing: 0) {
            DemoBanner { app.leaveDemo() }
            HStack(spacing: 12) {
                Button { dismiss() } label: { Label("Close", systemImage: "xmark").frame(minHeight: 44) }
                Text(sample.project.name).font(.headline).frame(maxWidth: .infinity).multilineTextAlignment(.center)
                Button { fit += 1 } label: {
                    Label("Fit", systemImage: "arrow.up.left.and.arrow.down.right").frame(minHeight: 44)
                }
            }
            .font(.subheadline)
            .padding(.horizontal, 16)
            // A row of controls: it grows a little and stays a row.
            .dynamicTypeSize(...DynamicTypeSize.xxLarge)
            SampleModelView(model: demo.model, fit: fit)
                .accessibilityLabel("The sample model. Drag to turn it, pinch to come closer.")
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    if case .view(let line, let made, _) = blocks.results {
                        if let line { Text(line).font(.subheadline.weight(.semibold)) }
                        if let made { Text("Full pass · \(made)").font(.footnote).foregroundStyle(Ink.dim) }
                    }
                    Text("A sample: the model and these numbers are made up.").font(.footnote).foregroundStyle(Ink.dim)
                    Text("What this model does not know").font(.headline).accessibilityAddTraits(.isHeader)
                    ForEach(sample.limits, id: \.self) { limit in
                        Label(limit, systemImage: "exclamationmark.triangle").font(.footnote).foregroundStyle(Ink.warn)
                    }
                    ForEach(sample.uses, id: \.use) { use in
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(use.use) · \(use.verdict)").font(.subheadline)
                            Text(use.because).font(.footnote).foregroundStyle(Ink.dim)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(16)
            }
            .frame(maxHeight: 260)
            .background(Ink.panel.ignoresSafeArea(edges: .bottom))
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
    }
}
