import ARKit
import Foundation
import simd

// The wire shapes of one photograph (RC-03 §2.3), kept identical to what
// scripts/simulate_phone.py --as-arkit sends: a pose as ARKit writes it, intrinsics as given.

struct Vec3Record: Codable, Equatable {
    var x: Double
    var y: Double
    var z: Double
}

struct QuatRecord: Codable, Equatable {
    var x: Double
    var y: Double
    var z: Double
    var w: Double
}

struct PoseRecord: Codable, Equatable {
    var position: Vec3Record
    var orientation: QuatRecord
    var frame: String
    var source: String
}

struct IntrinsicsRecord: Codable, Equatable {
    var width: Int
    var height: Int
    var fx: Double
    var fy: Double
    var cx: Double
    var cy: Double
}

struct PhotoRecord: Codable, Equatable {
    var index: Int
    var sensor: String
    var sha256: String
    var pose: PoseRecord
    var intrinsics: IntrinsicsRecord
    var trackingState: String
    var timestampNs: Int64?
    var exposureDurationS: Double?
    var exposureOffset: Double?
    var depthSource: String?
    /// The size of the image and the hash and size of each map, taken when written.
    var bytes: Int?
    var depthSha256: String?
    var depthBytes: Int?
    var confidenceSha256: String?
    var confidenceBytes: Int?
}

/// The run header POST /runs carries (amendment 1, item 1): ARKit's own convention, stated.
struct RunHeader: Codable, Equatable {
    struct Convention: Codable, Equatable {
        var direction = "camera_to_world"
        var cameraAxes = "opengl"
        var worldUp = "+y"
    }
    struct Frame: Codable, Equatable { var name = "arkit" }
    struct Clock: Codable, Equatable { var epoch = "unix" }
    struct Depth: Codable, Equatable { var registration = "aligned" }

    var poseConvention = Convention()
    var frame = Frame()
    var clock = Clock()
    var depth: Depth?

    init(withDepth: Bool) {
        depth = withDepth ? Depth() : nil
    }
}

enum CaptureConvert {
    /// ARKit's camera transform as the engine's pose record: written as-is, never converted.
    static func pose(from transform: simd_float4x4) -> PoseRecord {
        var m = [[Double]](repeating: [0, 0, 0], count: 3)
        for r in 0..<3 {
            for c in 0..<3 { m[r][c] = Double(transform[c][r]) }
        }
        let q = quaternion(rotation: m)
        let t = transform[3]
        return PoseRecord(
            position: Vec3Record(x: Double(t.x), y: Double(t.y), z: Double(t.z)),
            orientation: QuatRecord(x: q.x, y: q.y, z: q.z, w: q.w),
            frame: "arkit",
            source: "belief"
        )
    }

    /// Unit quaternion of a rotation matrix with w >= 0; the branches of capture_set.matrix_to_quat.
    static func quaternion(rotation m: [[Double]]) -> (x: Double, y: Double, z: Double, w: Double) {
        let tr = m[0][0] + m[1][1] + m[2][2]
        var x = 0.0, y = 0.0, z = 0.0, w = 0.0
        if tr > 0 {
            let s = (tr + 1.0).squareRoot() * 2
            w = s / 4
            x = (m[2][1] - m[1][2]) / s
            y = (m[0][2] - m[2][0]) / s
            z = (m[1][0] - m[0][1]) / s
        } else if m[0][0] > m[1][1] && m[0][0] > m[2][2] {
            let s = (1.0 + m[0][0] - m[1][1] - m[2][2]).squareRoot() * 2
            w = (m[2][1] - m[1][2]) / s
            x = s / 4
            y = (m[0][1] + m[1][0]) / s
            z = (m[0][2] + m[2][0]) / s
        } else if m[1][1] > m[2][2] {
            let s = (1.0 + m[1][1] - m[0][0] - m[2][2]).squareRoot() * 2
            w = (m[0][2] - m[2][0]) / s
            x = (m[0][1] + m[1][0]) / s
            y = s / 4
            z = (m[1][2] + m[2][1]) / s
        } else {
            let s = (1.0 + m[2][2] - m[0][0] - m[1][1]).squareRoot() * 2
            w = (m[1][0] - m[0][1]) / s
            x = (m[0][2] + m[2][0]) / s
            y = (m[1][2] + m[2][1]) / s
            z = s / 4
        }
        if w < 0 { (w, x, y, z) = (-w, -x, -y, -z) }
        return (x, y, z, w)
    }

    /// ARKit's intrinsics as given: fx, fy on the diagonal, the principal point in the third column,
    /// pixels from the top-left corner. The engine converts the principal point and records it.
    static func intrinsics(_ k: simd_float3x3, width: Int, height: Int) -> IntrinsicsRecord {
        IntrinsicsRecord(
            width: width, height: height,
            fx: Double(k[0][0]), fy: Double(k[1][1]),
            cx: Double(k[2][0]), cy: Double(k[2][1])
        )
    }

    static func trackingString(_ state: ARCamera.TrackingState) -> String {
        switch state {
        case .normal: return "normal"
        case .notAvailable: return "not_available"
        case .limited(let reason):
            switch reason {
            case .initializing: return "limited:initializing"
            case .excessiveMotion: return "limited:excessive_motion"
            case .insufficientFeatures: return "limited:insufficient_features"
            case .relocalizing: return "limited:relocalizing"
            @unknown default: return "limited"
            }
        }
    }

    static func encodeJSON<T: Encodable>(_ value: T) throws -> Data {
        let enc = JSONEncoder()
        enc.keyEncodingStrategy = .convertToSnakeCase
        enc.outputFormatting = [.sortedKeys]
        return try enc.encode(value)
    }
}
