import ARKit

/// What the debug panel shows about the live frame: enough that a screenshot of it debugs a capture.
struct DebugFields: Equatable {
    var rows: [(String, [(String, String)])] = []

    static func == (a: DebugFields, b: DebugFields) -> Bool {
        a.rows.map { $0.0 + $0.1.map { $0.0 + $0.1 }.joined() } == b.rows.map { $0.0 + $0.1.map { $0.0 + $0.1 }.joined() }
    }

    init() {}

    init(frame: ARFrame) {
        let cam = frame.camera, k = cam.intrinsics
        let w = CVPixelBufferGetWidth(frame.capturedImage), h = CVPixelBufferGetHeight(frame.capturedImage)
        let t = cam.transform.columns.3
        rows.append(("ARKIT", [
            ("tracking", CaptureConvert.trackingString(cam.trackingState)),
            ("world mapping", Self.mapping(frame.worldMappingStatus)),
            ("position m", String(format: "%.2f, %.2f, %.2f", t.x, t.y, t.z)),
            ("feature points", "\(frame.rawFeaturePoints?.points.count ?? 0)"),
        ]))
        rows.append(("INTRINSICS", [
            ("size px", "\(w) × \(h)"),
            ("fx, fy", String(format: "%.1f, %.1f", k[0][0], k[1][1])),
            ("cx, cy", String(format: "%.1f, %.1f", k[2][0], k[2][1])),
        ]))
        var light: [(String, String)] = [
            ("exposure", String(format: "%.4f s", cam.exposureDuration)),
            ("exposure offset", String(format: "%.2f EV", cam.exposureOffset)),
        ]
        if let e = frame.lightEstimate {
            light.append(("ambient", String(format: "%.0f lm", e.ambientIntensity)))
            light.append(("colour temperature", String(format: "%.0f K", e.ambientColorTemperature)))
        }
        rows.append(("CAMERA AND LIGHT", light))
        if let d = frame.sceneDepth, let conf = d.confidenceMap {
            rows.append(("DEPTH", [("high confidence", String(format: "%.0f %%", Self.highShare(conf) * 100))]))
        } else {
            rows.append(("DEPTH", [("depth", "none")]))
        }
        let exif = frame.exifData
        let keys = ["ExposureTime", "ISOSpeedRatings", "FNumber", "FocalLength", "BrightnessValue", "WhiteBalance", "LensModel"]
        let exifRows: [(String, String)] = keys.compactMap { key in
            guard let v = (exif[kCGImagePropertyExifDictionary as String] as? [String: Any])?[key] ?? exif[key] else { return nil }
            return (key, "\(v)".replacingOccurrences(of: "\n", with: " "))
        }
        if !exifRows.isEmpty { rows.append(("EXIF", exifRows)) }
    }

    func with(device: [String: String]) -> DebugFields {
        var copy = self
        if !device.isEmpty {
            copy.rows.insert(("CAPTURE DEVICE", device.sorted { $0.key < $1.key }.map { ($0.key, $0.value) }), at: 2)
        }
        return copy
    }

    private static func mapping(_ s: ARFrame.WorldMappingStatus) -> String {
        switch s {
        case .notAvailable: return "not available"
        case .limited: return "limited"
        case .extending: return "extending"
        case .mapped: return "mapped"
        @unknown default: return "unknown"
        }
    }

    /// The share of depth pixels ARKit rates high confidence (2), on a sparse sample.
    private static func highShare(_ map: CVPixelBuffer) -> Double {
        CVPixelBufferLockBaseAddress(map, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(map, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(map) else { return 0 }
        let w = CVPixelBufferGetWidth(map), h = CVPixelBufferGetHeight(map), row = CVPixelBufferGetBytesPerRow(map)
        var high = 0, all = 0
        for y in stride(from: 0, to: h, by: 4) {
            let line = base.advanced(by: y * row).assumingMemoryBound(to: UInt8.self)
            for x in stride(from: 0, to: w, by: 4) { all += 1; if line[x] == 2 { high += 1 } }
        }
        return all == 0 ? 0 : Double(high) / Double(all)
    }
}
