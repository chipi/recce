import ImageIO
import SwiftUI
import UniformTypeIdentifiers

// MARK: The decisions

/// What one tile of the mosaic shows.
enum TileState: Equatable {
    /// Not prepared, or not sent because the send was called off.
    case dim
    /// Its body is ready.
    case ready
    /// The one going now.
    case sending
    case lit
    /// Refused, damaged, unreadable or lost.
    case red

    static func of(_ state: SendItem.State, sending: Bool) -> TileState {
        switch state {
        case .waiting: return .dim
        case .prepared: return .ready
        case .uploading: return sending ? .sending : .ready
        case .sent: return .lit
        case .refused, .damaged: return .red
        case .failed(let why):
            switch why {
            case .cancelled, .stopped, .chooseAgain: return .dim
            default: return .red
            }
        }
    }
}

/// The grid's size, from the number of photographs and the width alone, so that it never moves as they arrive.
struct MosaicLayout: Equatable {
    static let most = 300
    static let spacing: CGFloat = 2

    let columns: Int
    let rows: Int
    let side: CGFloat

    var height: CGFloat { CGFloat(rows) * side + CGFloat(max(0, rows - 1)) * Self.spacing }

    init(count: Int, width: CGFloat, height: CGFloat = 300, largest: CGFloat = 56) {
        let shown = max(1, min(count, Self.most))
        let gap = Self.spacing
        var columns = max(1, Int((width + gap) / (largest + gap)))
        var side = largest
        var rows = 1
        while true {
            side = min(largest, ((width - gap * CGFloat(columns - 1)) / CGFloat(columns)).rounded(.down))
            rows = (shown + columns - 1) / columns
            if CGFloat(rows) * side + CGFloat(rows - 1) * gap <= height || side <= 4 { break }
            columns += 1
        }
        self.columns = columns
        self.rows = rows
        self.side = max(1, side)
    }

    /// The places (from 0) shown of `total`: up to 300, following what the Studio has answered, moving a whole
    /// row at a time and keeping a few rows of what comes next in sight.
    static func window(total: Int, answeredThrough: Int, columns: Int) -> Range<Int> {
        guard total > most else { return 0..<max(0, total) }
        let ahead = answeredThrough + most / 5
        let rows = (ahead + columns - 1) / columns
        let end = min(total, max(most, rows * columns))
        return (end - most)..<end
    }

    static func more(total: Int, locale: Locale = .current) -> String? {
        guard total > most else { return nil }
        return "and \((total - most).formatted(.number.locale(locale))) more"
    }
}

/// The rate and the time left, from the latest completions.
enum SendPace {
    static let sample = 20

    /// Nil until five have completed, and while they are too close together to say anything (answers the
    /// system held back arrive all at once).
    static func perSecond(_ times: [Date]) -> Double? {
        let last = times.suffix(sample)
        guard last.count >= 5, let first = last.first, let end = last.last else { return nil }
        let span = end.timeIntervalSince(first)
        guard span >= 2 else { return nil }
        return Double(last.count - 1) / span
    }

    static func words(rate: Double, left: Int) -> String {
        let number = rate >= 10 ? String(Int(rate.rounded())) : String(format: "%g", (rate * 10).rounded() / 10)
        let speed = max(rate, 0.1) == 1 || number == "1" ? "1 photograph a second"
            : "\(rate < 0.1 ? "under 0.1" : number) photographs a second"
        guard left > 0 else { return speed }
        return speed + " · " + remaining(Double(left) / rate)
    }

    static func remaining(_ seconds: TimeInterval) -> String {
        if seconds < 60 { return "under a minute left" }
        let minutes = Int((seconds / 60).rounded())
        if minutes < 60 { return "about \(minutes) minute\(minutes == 1 ? "" : "s") left" }
        let hours = Int((seconds / 3600).rounded())
        return "about \(hours) hour\(hours == 1 ? "" : "s") left"
    }
}

extension SendRecord {
    var bytesSent: Int64 {
        items.reduce(0) { total, item in
            if case .sent = item.state { return total + Int64(item.bytes ?? 0) }
            return total
        }
    }

    /// The last place (from 1) the Studio has given an answer for.
    var answeredThrough: Int {
        items.last { [.lit, .red].contains(TileState.of($0.state, sending: false)) }?.index ?? 0
    }

    /// The one quiet line under the count.
    var paceLine: String? {
        guard !isDone else { return nil }
        if closing != .wait { return "closing the upload" }
        if held == 0 { return toPrepare > 0 ? "preparing…" : nil }
        // Videos are too few and too large for a rate by the piece; their bytes are shown instead.
        if isVideo { return nil }
        return SendPace.perSecond(recent).map { SendPace.words(rate: $0, left: held + toPrepare) }
    }

    /// The mosaic in words.
    var spoken: String {
        var parts = ["\(sent) of \(total) sent"]
        let count = { (matches: (SendItem.State) -> Bool) in items.count { matches($0.state) } }
        let refused = count { if case .refused = $0 { return true }; return false }
        let damaged = count { $0 == .damaged }
        let failed = count { if case .failed = $0 { return TileState.of($0, sending: false) == .red }; return false }
        if refused > 0 { parts.append("\(refused) refused") }
        if damaged > 0 { parts.append("\(damaged) damaged") }
        if failed > 0 { parts.append("\(failed) failed") }
        return parts.joined(separator: ", ")
    }
}

/// A small picture of a file, made without decoding it whole: the embedded one where there is one.
enum Thumbnail {
    static func write(of source: URL, to destination: URL, pixels: Int = 96) {
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageIfAbsent: true,
                                        kCGImageSourceCreateThumbnailWithTransform: true,
                                        kCGImageSourceThumbnailMaxPixelSize: pixels]
        guard let input = CGImageSourceCreateWithURL(source as CFURL, nil),
              let image = CGImageSourceCreateThumbnailAtIndex(input, 0, options as CFDictionary),
              let output = CGImageDestinationCreateWithURL(destination as CFURL,
                                                           UTType.jpeg.identifier as CFString, 1, nil) else { return }
        CGImageDestinationAddImage(output, image, [kCGImageDestinationLossyCompressionQuality: 0.7] as CFDictionary)
        CGImageDestinationFinalize(output)
    }
}

// MARK: The views

/// One tile for each photograph, in order.
struct MosaicView: View {
    let record: SendRecord
    let sending: Int?
    let thumbnail: (Int) -> URL
    @State private var width: CGFloat = 0

    var body: some View {
        let layout = MosaicLayout(count: record.total, width: width)
        let window = MosaicLayout.window(total: record.total, answeredThrough: record.answeredThrough,
                                         columns: layout.columns)
        VStack(alignment: .leading, spacing: 8) {
            Group {
                if width > 0 {
                    LazyVGrid(columns: Array(repeating: GridItem(.fixed(layout.side), spacing: MosaicLayout.spacing),
                                             count: layout.columns), alignment: .leading,
                              spacing: MosaicLayout.spacing) {
                        ForEach(record.items[window], id: \.index) { item in
                            MosaicTile(state: .of(item.state, sending: item.index == sending), side: layout.side,
                                       // Only what has been prepared has a picture.
                                       picture: item.sha256 == nil ? nil : thumbnail(item.index))
                        }
                    }
                } else {
                    Color.clear
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .frame(height: width > 0 ? layout.height : 1, alignment: .top)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(record.spoken)
            if let more = MosaicLayout.more(total: record.total) {
                Text(more).font(.footnote).foregroundStyle(Ink.dim)
            }
        }
    }
}

private struct MosaicTile: View {
    let state: TileState
    let side: CGFloat
    let picture: URL?
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var image: UIImage?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: max(1, side / 8))
        ZStack {
            shape.fill(state == .red ? Ink.error : state == .lit ? Ink.truth : Color.white.opacity(0.08))
            if let image, state != .red {
                Image(uiImage: image).resizable().scaledToFill()
                    .frame(width: side, height: side)
                    .opacity(state == .lit ? 1 : state == .dim ? 0.15 : 0.35)
            }
            if state == .sending {
                if still {
                    shape.stroke(Ink.accent, lineWidth: max(1, side / 12))
                } else {
                    shape.fill(Ink.accent)
                        .phaseAnimator([0.1, 0.6]) { view, opacity in view.opacity(opacity) }
                        animation: { _ in .easeInOut(duration: 0.8) }
                }
            }
            if state == .red && side >= 12 {
                Image(systemName: "exclamationmark").font(.system(size: side * 0.6, weight: .heavy))
                    .foregroundStyle(.white)
            }
        }
        .frame(width: side, height: side)
        .clipShape(shape)
        .keyframeAnimator(initialValue: 1.0, trigger: still ? false : state == .lit) { view, scale in
            view.scaleEffect(scale)
        } keyframes: { _ in
            SpringKeyframe(state == .lit && !still ? 1.3 : 1.0, duration: 0.15)
            SpringKeyframe(1.0, duration: 0.3)
        }
        .animation(.easeOut(duration: 0.35), value: state)
        .task(id: picture) {
            image = picture.flatMap { UIImage(contentsOfFile: $0.path) }
        }
    }
}

/// One tile for each video, large enough to say how long it is and how much of it has gone.
struct VideoTiles: View {
    let record: SendRecord
    let sending: Int?
    let flowing: Int64
    let thumbnail: (Int) -> URL
    private static let side: CGFloat = 104

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: Self.side), spacing: 8)], alignment: .leading, spacing: 8) {
            ForEach(record.items, id: \.index) { item in
                MosaicTile(state: .of(item.state, sending: item.index == sending), side: Self.side,
                           picture: item.sha256 == nil ? nil : thumbnail(item.index))
                    .overlay(alignment: .bottom) {
                        HStack {
                            if let duration = item.duration { Text(VideoFile.length(duration)) }
                            Spacer(minLength: 0)
                            if let bytes = bytes(of: item) {
                                Text(ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file))
                            }
                        }
                        .font(.caption2.monospacedDigit().weight(.semibold))
                        .lineLimit(1).minimumScaleFactor(0.7)
                        .padding(5)
                        .background(.black.opacity(0.45))
                    }
                    .clipShape(RoundedRectangle(cornerRadius: Self.side / 8))
                    .accessibilityElement(children: .combine)
            }
        }
        .accessibilityLabel(record.spoken)
    }

    private func bytes(of item: SendItem) -> Int64? {
        if case .sent = item.state { return item.bytes.map(Int64.init) }
        return item.index == sending ? flowing : item.bytes.map(Int64.init)
    }
}

/// The count inside a thin ring, which closes into a check mark when all of it arrived.
struct ProgressRing: View {
    let fraction: Double
    let complete: Bool
    @Environment(\.accessibilityReduceMotion) private var still
    @ScaledMetric(relativeTo: .largeTitle) private var side = 56.0
    @State private var closed = false

    var body: some View {
        ZStack {
            Circle().stroke(Color.white.opacity(0.12), lineWidth: 4)
            Circle().trim(from: 0, to: complete ? 1 : fraction)
                .stroke(complete ? Ink.truth : Ink.accent, style: StrokeStyle(lineWidth: 4, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .animation(.easeOut(duration: 0.4), value: fraction)
            if complete {
                Image(systemName: "checkmark").font(.system(size: side * 0.45, weight: .bold))
                    .foregroundStyle(Ink.truth)
                    .scaleEffect(closed || still ? 1 : 0.3)
                    .opacity(closed ? 1 : 0)
                    .onAppear {
                        withAnimation(still ? .easeIn(duration: 0.3) : .spring(duration: 0.5, bounce: 0.45)) {
                            closed = true
                        }
                    }
            }
        }
        .frame(width: side, height: side)
        .accessibilityHidden(true)
    }
}
