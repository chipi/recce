#if DEBUG
import Foundation
import ImageIO
import simd

/// A Debug-only stand-in for the camera, for the simulator: it sends a recorded run's photographs through
/// the app's own queue, with each photograph's recorded pose converted back to ARKit's convention, so the
/// upload, the Studio's placement, the event stream, the gaps and the end of run all run for real.
///
/// The recording is RC-M8's `export_capture.py` output: `events.jsonl` (its `photo_placed` cameras, in the
/// Studio's world: camera to world, OpenCV axes, z up) and `thumbs/<photo>.jpg`.
enum ReplayFeeder {
    struct Shot {
        let image: URL
        let transform: simd_float4x4
        let intrinsics: IntrinsicsRecord
    }

    /// The Studio's pose back to ARKit's: R_a = Y2Z^T R_s G and p_a = Y2Z^T p_s, with Y2Z the y-up to z-up
    /// turn and G the OpenGL/OpenCV axis flip (`recon.capture_set`), each its own inverse up to transpose.
    static func arkitTransform(position p: SIMD3<Double>, orientation q: simd_quatd) -> simd_float4x4 {
        let rs = simd_double3x3(q)
        let y2zT = simd_double3x3(rows: [SIMD3(1, 0, 0), SIMD3(0, 0, 1), SIMD3(0, -1, 0)])
        let g = simd_double3x3(diagonal: SIMD3(1, -1, -1))
        let ra = y2zT * rs * g
        let pa = y2zT * p
        let c = { (v: SIMD3<Double>) in SIMD4<Float>(Float(v.x), Float(v.y), Float(v.z), 0) }
        return simd_float4x4(c(ra.columns.0), c(ra.columns.1), c(ra.columns.2),
                             SIMD4<Float>(Float(pa.x), Float(pa.y), Float(pa.z), 1))
    }

    static func shots(in dir: URL) throws -> [Shot] {
        let text = try String(contentsOf: dir.appendingPathComponent("events.jsonl"), encoding: .utf8)
        var seen = Set<String>(), out: [Shot] = []
        for line in text.split(separator: "\n") {
            guard let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any],
                  obj["type"] as? String == "photo_placed",
                  let cam = (obj["data"] as? [String: Any])?["camera"] as? [String: Any],
                  let id = cam["photo_id"] as? String, !seen.contains(id),
                  let p = cam["position"] as? [String: Double], let o = cam["orientation"] as? [String: Double],
                  let k = cam["intrinsics"] as? [String: Double] else { continue }
            seen.insert(id)
            let stem = (id as NSString).deletingPathExtension
            let image = dir.appendingPathComponent("thumbs/\(stem).jpg")
            guard FileManager.default.fileExists(atPath: image.path) else { continue }
            // The thumbnails are smaller than the photographs the intrinsics belong to: scale them to the image.
            guard let src = CGImageSourceCreateWithURL(image as CFURL, nil),
                  let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any],
                  let w = props[kCGImagePropertyPixelWidth] as? Int, let h = props[kCGImagePropertyPixelHeight] as? Int
            else { continue }
            let s = Double(w) / (k["width"] ?? Double(w))
            let t = arkitTransform(position: SIMD3(p["x"] ?? 0, p["y"] ?? 0, p["z"] ?? 0),
                                   orientation: simd_quatd(ix: o["x"] ?? 0, iy: o["y"] ?? 0, iz: o["z"] ?? 0, r: o["w"] ?? 1))
            out.append(Shot(image: image, transform: t, intrinsics: IntrinsicsRecord(
                width: w, height: h, fx: (k["fx"] ?? 0) * s, fy: (k["fy"] ?? 0) * s,
                cx: (k["cx"] ?? 0) * s, cy: (k["cy"] ?? 0) * s)))
        }
        return out
    }

    /// Writes one shot as a queued photograph, the same files `CaptureController.store` writes.
    static func store(_ shot: Shot, index: Int, dir: URL) throws -> (QueuedPhoto, PhotoRecord) {
        let image = try Data(contentsOf: shot.image)
        let record = PhotoRecord(
            index: index, sensor: "cam0", sha256: FrameEncoder.sha256(image),
            pose: CaptureConvert.pose(from: shot.transform), intrinsics: shot.intrinsics,
            trackingState: "normal", timestampNs: Int64(Date().timeIntervalSince1970 * 1e9),
            exposureDurationS: nil, exposureOffset: nil, depthSource: nil)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let photo = QueuedPhoto(dir: dir, index: index, format: .jpeg)
        try CaptureConvert.encodeJSON(record).write(to: photo.metaURL)
        try image.write(to: photo.imageURL, options: .atomic)
        return (photo, record)
    }
}
#endif
