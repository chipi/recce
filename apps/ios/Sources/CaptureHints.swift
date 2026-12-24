import Foundation
import simd

/// The two hints that take the NEXT line: the phone is moving too fast for a sharp photograph, or the whole
/// run has stayed at about one height. Times are seconds on one monotonic clock (ARKit's frame timestamps).
struct CaptureHints {
    enum Hint: Equatable {
        case slower, height

        var text: String {
            switch self {
            case .slower: return "Slower"
            case .height: return "Also from higher or lower"
            }
        }
    }

    // Chosen by estimate, not yet tuned on a device: at 45 degrees a second and 1/60 s the picture smears
    // about 20 pixels of a 1920-wide frame.
    static let fastDegreesPerSecond: Float = 45
    static let fastMetresPerSecond: Float = 0.6
    static let slowerFor: TimeInterval = 1.5
    static let heightAfter = 30
    static let heightSpan: Float = 0.3
    static let heightFor: TimeInterval = 5
    /// Shorter steps amplify ARKit's jitter; after a longer one (a pause) the difference says nothing.
    static let sampleStep: ClosedRange<TimeInterval> = 0.08...0.5

    private var last: (pose: simd_float4x4, time: TimeInterval)?
    private var slowerUntil: TimeInterval = 0
    private var count = 0
    private var lowest = Float.infinity
    private var highest = -Float.infinity
    private var heightPending = false
    private var heightUntil: TimeInterval = 0

    /// One camera pose; nil while tracking is not normal, so a relocalization jump does not count as speed.
    mutating func motion(pose: simd_float4x4?, at time: TimeInterval) {
        guard let pose else { last = nil; return }
        guard let previous = last else { last = (pose, time); return }
        let dt = time - previous.time
        guard dt >= Self.sampleStep.lowerBound else { return }
        last = (pose, time)
        guard dt <= Self.sampleStep.upperBound else { return }
        let (metres, degrees) = CaptureController.change(previous.pose, pose)
        if degrees / Float(dt) > Self.fastDegreesPerSecond || metres / Float(dt) > Self.fastMetresPerSecond {
            slowerUntil = time + Self.slowerFor
        }
    }

    /// One photograph's camera height. The height hint is decided once, at the 30th.
    mutating func photograph(height: Float) {
        count += 1
        lowest = min(lowest, height)
        highest = max(highest, height)
        if count == Self.heightAfter, highest - lowest < Self.heightSpan { heightPending = true }
    }

    /// What the line says now. The height hint's seconds start when it is first shown.
    mutating func hint(at time: TimeInterval) -> Hint? {
        if time < slowerUntil { return .slower }
        if heightPending {
            heightPending = false
            heightUntil = time + Self.heightFor
        }
        return time < heightUntil ? .height : nil
    }
}
