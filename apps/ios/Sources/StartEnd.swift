import SwiftUI

/// What reached the Studio, how it placed the photographs and why it held the rest, then the open gaps.
struct EndRunView: View {
    @EnvironmentObject var app: AppState

    private static let why = ["pose_not_solved": "the pose did not solve", "no_pairs_matched": "no photograph matched it",
                              "too_few_matches": "too few matches", "not_checked": "not checked yet"]

    var body: some View {
        let s = app.summary
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("RUN ENDED").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
                if let s { EndTitle(queue: app.queue, summary: s) }
                SendingLine(queue: app.queue)
                section("This run")
                HStack(spacing: 10) {
                    stat("\(s?.taken ?? 0)", "taken")
                    stat("\(s?.reached ?? 0)", "at the Studio")
                }
                if let s, s.taken > 0 {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("How the Studio placed them").font(.subheadline.weight(.semibold))
                        GeometryReader { g in
                            let held = s.held.values.reduce(0, +), total = CGFloat(max(1, s.taken, s.confirmed + s.placed + held))
                            HStack(spacing: 0) {
                                Ink.truth.frame(width: g.size.width * CGFloat(s.confirmed) / total)
                                Ink.accent.frame(width: g.size.width * CGFloat(s.placed) / total)
                                Ink.warn.frame(width: g.size.width * CGFloat(held) / total)
                                Spacer(minLength: 0)
                            }
                            .background(Ink.faint)
                            .clipShape(Capsule())
                        }
                        .frame(height: 8)
                        Text("Confirmed \(s.confirmed) · placed from the phone's pose \(s.placed) · held \(s.held.values.reduce(0, +))")
                            .font(.footnote.monospacedDigit()).foregroundStyle(Ink.dim)
                        if !s.held.isEmpty {
                            Text("Held because " + s.held.sorted { $0.value > $1.value }
                                .map { "\(Self.why[$0.key] ?? $0.key) (\($0.value))" }.joined(separator: ", ") + ".")
                                .font(.footnote).foregroundStyle(Ink.dim)
                        }
                    }
                    .padding(16)
                    .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 22))
                }
                section("The project so far")
                if let total = app.projects.first(where: { $0.id == s?.projectID })?.photoCount {
                    Text("\(s?.projectName ?? "") · \(total) photograph\(total == 1 ? "" : "s"), from all its runs")
                        .font(.footnote).foregroundStyle(Ink.dim)
                }
                if let advice = app.advice, !advice.items.isEmpty {
                    HStack {
                        Text("NEXT TIME").font(.caption2.monospaced()).tracking(2).foregroundStyle(Ink.dim)
                        Spacer()
                        Button { Task { await app.loadAdvice() } } label: {
                            Image(systemName: "arrow.clockwise").font(.caption).frame(width: 44, height: 44)
                        }
                        .accessibilityLabel("Ask the Studio again")
                    }
                    ForEach(advice.items) { item in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(item.title).font(.headline)
                            Text(item.do).font(.subheadline)
                            Text(item.why).font(.caption).foregroundStyle(Ink.dim)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(14)
                        .overlay(alignment: .leading) {
                            (item.priority == 1 ? Ink.accent : Ink.faint).frame(width: 3)
                        }
                        .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 18))
                    }
                }
                if let s { GapSection(projectID: s.projectID, atEndOfRun: s.gaps, you: s.you) }
                // Not once the Studio has opened a catalog without this project.
                if let s, !s.gaps.isEmpty, s.projectID == app.project?.id {
                    Button {
                        Task { await app.startCapture(guided: true) }
                    } label: {
                        Text("Capture the gaps").font(.headline).frame(maxWidth: .infinity).frame(height: 54)
                            .background(Ink.accent, in: Capsule()).foregroundStyle(Color(red: 0.02, green: 0.07, blue: 0.12))
                    }
                    .padding(.top, 8)
                }
                Button { app.doneWithSummary() } label: {
                    Text("Done").font(.headline).frame(maxWidth: .infinity).frame(height: 54)
                        .background(Color(red: 0.106, green: 0.125, blue: 0.161), in: Capsule())
                }
                MessageLine(text: app.message)
            }
            .padding(20)
        }
        #if DEBUG
        // `-endBottom` opens the report at its end, for simulator checks.
        .defaultScrollAnchor(ProcessInfo.processInfo.arguments.contains("-endBottom") ? .bottom : .top)
        #endif
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
        .task { await app.loadAdvice() }
    }

    private func section(_ title: String) -> some View {
        Text(title).font(.title3.weight(.bold)).padding(.top, 8).accessibilityAddTraits(.isHeader)
    }

    private func stat(_ v: String, _ l: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(v).font(.system(size: 28, weight: .bold).monospacedDigit())
            Text(l).font(.footnote).foregroundStyle(Ink.dim)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(Color(red: 0.086, green: 0.102, blue: 0.129), in: RoundedRectangle(cornerRadius: 22))
    }
}

private struct EndTitle: View {
    @ObservedObject var queue: UploadQueue
    let summary: AppState.RunSummary

    var body: some View {
        let tally = queue.tallies[summary.runID]
        Text(RunTally.title(taken: summary.taken, reached: summary.reached, sending: summary.sending,
                            held: queue.heldNote(runID: summary.runID) != nil, tally: tally))
            // The inventory is longer than a title.
            .font(tally?.line == nil ? .title.weight(.heavy) : .title3.weight(.bold))
    }
}

/// While the queue still holds photographs of ended runs: how many, and what happens next.
struct SendingLine: View {
    @ObservedObject var queue: UploadQueue

    var body: some View {
        if queue.waitingElsewhere > 0 {
            HStack(spacing: 8) {
                if queue.heldElsewhere == nil { ProgressView().tint(.white) }
                Text("\(queue.waitingElsewhere) still on the phone · "
                     + (queue.heldElsewhere ?? "the run ends at the Studio when they arrive"))
                    .font(.footnote).foregroundStyle(Ink.dim)
            }
        }
    }
}
