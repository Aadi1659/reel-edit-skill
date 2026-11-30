// Per-frame gaze scan with Apple Vision. usage: swift gaze.swift face.mp4 fps > gaze.csv
// Prints: t, yaw, pitch, pupilX, pupilY  (pupil offsets = pupil centre minus eye centre, / eye width; NaN when not found)
import AVFoundation
import Vision

let args = CommandLine.arguments
let url = URL(fileURLWithPath: args[1])
let fps = Double(args.count > 2 ? args[2] : "10")!
let asset = AVURLAsset(url: url)
let track = asset.tracks(withMediaType: .video)[0]
let reader = try! AVAssetReader(asset: asset)
let out = AVAssetReaderTrackOutput(track: track, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
reader.add(out); reader.startReading()
var next = 0.0
print("t,yaw,pitch,px,py,nx,ny")

func centre(_ pts: [CGPoint]) -> CGPoint {
    var x = 0.0, y = 0.0; for p in pts { x += p.x; y += p.y }
    return CGPoint(x: x / Double(pts.count), y: y / Double(pts.count))
}

while let sb = out.copyNextSampleBuffer() {
    let t = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sb))
    if t + 1e-6 < next { continue }
    next = t + 1.0 / fps
    guard let pb = CMSampleBufferGetImageBuffer(sb) else { continue }
    let req = VNDetectFaceLandmarksRequest()
    req.revision = VNDetectFaceLandmarksRequestRevision3
    try? VNImageRequestHandler(cvPixelBuffer: pb, options: [:]).perform([req])
    guard let f = (req.results)?.max(by: { $0.boundingBox.width < $1.boundingBox.width }) else {
        print(String(format: "%.3f,nan,nan,nan,nan,nan,nan", t)); continue
    }
    let yaw = f.yaw?.doubleValue ?? .nan, pitch = f.pitch?.doubleValue ?? .nan
    var px = Double.nan, py = Double.nan
    if let lm = f.landmarks, let le = lm.leftEye, let re = lm.rightEye, let lp = lm.leftPupil, let rp = lm.rightPupil {
        var dx = 0.0, dy = 0.0
        for (eye, pup) in [(le, lp), (re, rp)] {
            let ep = eye.normalizedPoints, c = centre(ep), p = centre(pup.normalizedPoints)
            let w = (ep.map { $0.x }.max()! - ep.map { $0.x }.min()!)
            dx += Double((p.x - c.x) / w); dy += Double((p.y - c.y) / w)
        }
        px = dx / 2; py = dy / 2
    }
    var nx = Double.nan, ny = Double.nan
    if let lm = f.landmarks, let le = lm.leftEye, let re = lm.rightEye, let nose = lm.nose {
        let a = centre(le.normalizedPoints), b = centre(re.normalizedPoints), n = centre(nose.normalizedPoints)
        let iod = Double(hypot(b.x - a.x, b.y - a.y)); let mx = Double((a.x + b.x) / 2), my = Double((a.y + b.y) / 2)
        nx = (Double(n.x) - mx) / iod; ny = (Double(n.y) - my) / iod
    }
    print(String(format: "%.3f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f", t, yaw, pitch, px, py, nx, ny))
}
