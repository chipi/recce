import CoreImage
import CoreVideo
import CryptoKit
import Foundation
import ImageIO
import UniformTypeIdentifiers

enum EncodeError: LocalizedError {
    case encoderFailed(String)
    case unsupportedBuffer(OSType)

    var errorDescription: String? {
        switch self {
        case .encoderFailed(let what): return "Encoding failed: \(what)"
        case .unsupportedBuffer(let t): return "Unsupported pixel format \(t)."
        }
    }
}

/// Turns ARKit's pixel buffers into the files the Studio reads.
enum FrameEncoder {
    private static let context = CIContext()
    private static let srgb = CGColorSpace(name: CGColorSpace.sRGB)!

    static func sha256(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    /// The still, encoded as the setting says. `capturedImage` is 8-bit YCbCr in the sensor's own
    /// orientation; it is not rotated, because the pose is the sensor's.
    static func encodeImage(_ buffer: CVPixelBuffer, format: ImageFormat, quality: Double) throws -> Data {
        let image = CIImage(cvPixelBuffer: buffer)
        let options: [CIImageRepresentationOption: Any] = [
            CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): quality,
        ]
        let data: Data?
        switch format {
        case .heic:
            data = context.heifRepresentation(of: image, format: .RGBA8, colorSpace: srgb, options: options)
        case .jpeg:
            data = context.jpegRepresentation(of: image, colorSpace: srgb, options: options)
        }
        guard let data, !data.isEmpty else { throw EncodeError.encoderFailed(format.label) }
        return data
    }

    /// `sceneDepth.depthMap` (Float32 metres) as a 16-bit grayscale PNG in millimetres; 0 means no data.
    static func depthPNG(_ buffer: CVPixelBuffer) throws -> Data {
        guard CVPixelBufferGetPixelFormatType(buffer) == kCVPixelFormatType_DepthFloat32 else {
            throw EncodeError.unsupportedBuffer(CVPixelBufferGetPixelFormatType(buffer))
        }
        let width = CVPixelBufferGetWidth(buffer), height = CVPixelBufferGetHeight(buffer)
        var samples = Data(count: width * height * 2)
        CVPixelBufferLockBaseAddress(buffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
        let rowBytes = CVPixelBufferGetBytesPerRow(buffer)
        let base = CVPixelBufferGetBaseAddress(buffer)!
        samples.withUnsafeMutableBytes { out in
            let dst = out.bindMemory(to: UInt16.self)
            for y in 0..<height {
                let row = (base + y * rowBytes).assumingMemoryBound(to: Float32.self)
                for x in 0..<width {
                    dst[y * width + x] = millimetres(row[x]).bigEndian
                }
            }
        }
        return try png(samples, width: width, height: height, bits: 16)
    }

    /// `sceneDepth.confidenceMap` (ARConfidenceLevel 0, 1, 2) as an 8-bit grayscale PNG, values as given.
    static func confidencePNG(_ buffer: CVPixelBuffer) throws -> Data {
        guard CVPixelBufferGetPixelFormatType(buffer) == kCVPixelFormatType_OneComponent8 else {
            throw EncodeError.unsupportedBuffer(CVPixelBufferGetPixelFormatType(buffer))
        }
        let width = CVPixelBufferGetWidth(buffer), height = CVPixelBufferGetHeight(buffer)
        var samples = Data(count: width * height)
        CVPixelBufferLockBaseAddress(buffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
        let rowBytes = CVPixelBufferGetBytesPerRow(buffer)
        let base = CVPixelBufferGetBaseAddress(buffer)!
        samples.withUnsafeMutableBytes { out in
            for y in 0..<height {
                memcpy(out.baseAddress! + y * width, base + y * rowBytes, width)
            }
        }
        return try png(samples, width: width, height: height, bits: 8)
    }

    /// Metres to whole millimetres; NaN, infinity, negative and over-range values are "no data".
    static func millimetres(_ metres: Float32) -> UInt16 {
        guard metres.isFinite, metres > 0 else { return 0 }
        let mm = (metres * 1000).rounded()
        return mm > Float32(UInt16.max) ? 0 : UInt16(mm)
    }

    /// `samples` hold one gray channel; 16-bit samples are big-endian, as PNG stores them.
    private static func png(_ samples: Data, width: Int, height: Int, bits: Int) throws -> Data {
        guard let provider = CGDataProvider(data: samples as CFData) else {
            throw EncodeError.encoderFailed("PNG data provider")
        }
        let order: CGBitmapInfo = bits == 16 ? .byteOrder16Big : []
        let info = CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue | order.rawValue)
        guard let image = CGImage(
            width: width, height: height, bitsPerComponent: bits, bitsPerPixel: bits,
            bytesPerRow: width * bits / 8, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: info,
            provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent
        ) else { throw EncodeError.encoderFailed("PNG image") }
        let out = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(out, UTType.png.identifier as CFString, 1, nil) else {
            throw EncodeError.encoderFailed("PNG destination")
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else { throw EncodeError.encoderFailed("PNG finalize") }
        return out as Data
    }
}
