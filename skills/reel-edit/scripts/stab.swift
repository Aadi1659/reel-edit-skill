// stab.swift: measure (or smooth) handheld footage.
// Recommended use is MEASURE only: `stab <in> /tmp/x.mp4 <start> <dur> 18 1 measure` prints the shake of a window so
// you can pick the calmest one. Stabilizing phone-filmed screens tends to look worse than leaving the movement in.
// Smoothing (Apple Vision frame-to-frame registration -> smoothed camera path -> warp).
// usage: stab <in.mp4> <out.mp4> <start_s> <dur_s> [sigma_frames=18] [zoom=1.12]
// Tracks translation + rotation between consecutive frames (homographic registration on a 270-px proxy),
// accumulates the camera path, Gaussian-smooths it (big sigma = near tripod), and shifts each frame by
// (smoothed - raw). A fixed zoom hides the moving edges. Output: 1080x1920 H.264, source fps, no audio.
import Foundation
import AVFoundation
import Vision
import CoreImage
import simd

let a = CommandLine.arguments
guard a.count >= 5 else { print("usage: stab <in> <out> <start> <dur> [sigma] [zoom]"); exit(1) }
let inURL = URL(fileURLWithPath: a[1]), outURL = URL(fileURLWithPath: a[2])
let t0 = Double(a[3])!, dur = Double(a[4])!
let sigma = a.count > 5 ? Double(a[5])! : 18
let zoom = a.count > 6 ? CGFloat(Double(a[6])!) : 1.12

let asset = AVURLAsset(url: inURL)
let track = asset.tracks(withMediaType: .video)[0]
let fps = Double(track.nominalFrameRate)

func readFrames() -> [CVPixelBuffer] {
    let r = try! AVAssetReader(asset: asset)
    r.timeRange = CMTimeRange(start: CMTime(seconds: t0, preferredTimescale: 6000), duration: CMTime(seconds: dur, preferredTimescale: 6000))
    let o = AVAssetReaderTrackOutput(track: track, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
    o.alwaysCopiesSampleData = true
    r.add(o); r.startReading()
    var f: [CVPixelBuffer] = []
    while let sb = o.copyNextSampleBuffer() { if let pb = CMSampleBufferGetImageBuffer(sb) { f.append(pb) } }
    return f
}
let frames = readFrames()
let n = frames.count
guard n > 1 else { print("no frames"); exit(1) }
let W = CGFloat(CVPixelBufferGetWidth(frames[0])), H = CGFloat(CVPixelBufferGetHeight(frames[0]))
let ctx = CIContext(options: [.workingColorSpace: NSNull()])
let ps: CGFloat = (ProcessInfo.processInfo.environment["STAB_PROXY"].flatMap { Double($0) }.map { CGFloat($0) } ?? 1080) / W
func proxy(_ pb: CVPixelBuffer) -> CGImage {
    let ci = CIImage(cvPixelBuffer: pb).transformed(by: CGAffineTransform(scaleX: ps, y: ps))
    return ctx.createCGImage(ci, from: ci.extent)!
}

// 1) per-frame motion: dx, dy (full-res px), rotation (rad), frame i relative to frame i-1
var dx = [Double](repeating: 0, count: n), dy = dx, dr = dx
var prev = proxy(frames[0])
for i in 1..<n {
    let cur = proxy(frames[i])
    let req = VNTranslationalImageRegistrationRequest(targetedCGImage: prev)
    try? VNImageRequestHandler(cgImage: cur, options: [:]).perform([req])
    if let obs = req.results?.first as? VNImageTranslationAlignmentObservation {
        dx[i] = Double(obs.alignmentTransform.tx / ps); dy[i] = Double(obs.alignmentTransform.ty / ps)
    }
    let hreq = VNHomographicImageRegistrationRequest(targetedCGImage: prev)
    try? VNImageRequestHandler(cgImage: cur, options: [:]).perform([hreq])
    if let h = hreq.results?.first as? VNImageHomographicAlignmentObservation {
        let m = h.warpTransform
        dr[i] = atan2(Double(m.columns.0.y), Double(m.columns.0.x))
    }
    prev = cur
}
// 2) cumulative path + Gaussian smoothing
func cum(_ v: [Double]) -> [Double] { var s = 0.0; return v.map { s += $0; return s } }
func gauss(_ v: [Double], _ sg: Double) -> [Double] {
    let r = Int(ceil(sg * 3)); var out = v
    for i in 0..<v.count {
        var ws = 0.0, acc = 0.0
        for k in -r...r { let j = min(max(i + k, 0), v.count - 1); let w = exp(-Double(k * k) / (2 * sg * sg)); ws += w; acc += w * v[j] }
        out[i] = acc / ws
    }
    return out
}
if a.count > 7 && a[7] == "measure" {
    let m = (1..<n).map { sqrt(dx[$0] * dx[$0] + dy[$0] * dy[$0]) }
    let jit = (2..<n).map { abs(dx[$0] - dx[$0 - 1]) + abs(dy[$0] - dy[$0 - 1]) }
    print(String(format: "motion mean %.2f px/frame, jitter mean %.2f px, max motion %.1f", m.reduce(0, +) / Double(m.count), jit.reduce(0, +) / Double(jit.count), m.max()!))
    exit(0)
}
let px = cum(dx), py = cum(dy), pr = cum(dr)
let sx = gauss(px, sigma), sy = gauss(py, sigma), sr = gauss(pr, sigma)
var maxShift = 0.0
for i in 0..<n { maxShift = max(maxShift, abs(sx[i] - px[i]), abs(sy[i] - py[i])) }

// 3) warp + write
try? FileManager.default.removeItem(at: outURL)
let w = try! AVAssetWriter(outputURL: outURL, fileType: .mp4)
let vin = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: Int(W), AVVideoHeightKey: Int(H),
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 24_000_000],
    AVVideoColorPropertiesKey: [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
                                AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,
                                AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2]])
vin.expectsMediaDataInRealTime = false
let ad = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: vin, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: Int(W), kCVPixelBufferHeightKey as String: Int(H)])
w.add(vin); w.startWriting(); w.startSession(atSourceTime: .zero)
let cs = CGColorSpace(name: CGColorSpace.itur_709)!
for i in 0..<n {
    // correction moves the frame from the raw camera position onto the smoothed one
    let cx = CGFloat(sx[i] - px[i]), cy = CGFloat(sy[i] - py[i]), cr = CGFloat(sr[i] - pr[i])
    var t = CGAffineTransform(translationX: -W / 2, y: -H / 2)
    t = t.concatenating(CGAffineTransform(rotationAngle: cr))
    t = t.concatenating(CGAffineTransform(scaleX: zoom, y: zoom))
    t = t.concatenating(CGAffineTransform(translationX: W / 2 + cx * zoom, y: H / 2 + cy * zoom))
    let img = CIImage(cvPixelBuffer: frames[i]).clampedToExtent().transformed(by: t).cropped(to: CGRect(x: 0, y: 0, width: W, height: H))
    while !vin.isReadyForMoreMediaData { usleep(2000) }
    var pb: CVPixelBuffer?
    CVPixelBufferPoolCreatePixelBuffer(nil, ad.pixelBufferPool!, &pb)
    ctx.render(img, to: pb!, bounds: CGRect(x: 0, y: 0, width: W, height: H), colorSpace: cs)
    ad.append(pb!, withPresentationTime: CMTime(value: CMTimeValue(i), timescale: CMTimeScale(fps.rounded())))
}
vin.markAsFinished()
let sem = DispatchSemaphore(value: 0); w.finishWriting { sem.signal() }; sem.wait()
print(String(format: "stab %d frames, max shift %.1f px, zoom %.2f", n, maxShift, Double(zoom)))
