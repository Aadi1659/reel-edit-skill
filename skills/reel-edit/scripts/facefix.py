#!/usr/bin/env python3
"""Frame-exact face video: removes the fast jitter viewers see at jump cuts.
recut.py's 1.2x retime leaves a stray in-between frame at some joins, and some takes open while the head is still
moving into place. This rebuilds assets/face.mp4 from edit/face_src.mp4 + edit/cuts.json spans:
  per span: trim, setpts=(PTS-STARTPTS)/speed, fps=30 (whole frames dropped, never blended), trim=end_frame=N,
  N from the cumulative output time so the video stays locked to assets/voice.wav; then concat.
Then it measures every join (grey 72x128 frame differences) and freezes:
  - a stray frame (two big changes in a row around the join)  -> replaced by its neighbour
  - head still moving in the first 3 frames of a take           -> held on the first steady frame (max 3 frames)
python3 facefix.py P [--speed 1.2] [--no-freeze]      (precut.py --run calls it; verify.py --output re-checks)
"""
import argparse, json, os, subprocess

ap = argparse.ArgumentParser()
ap.add_argument("project"); ap.add_argument("--speed", type=float, default=1.2); ap.add_argument("--no-freeze", action="store_true")
a = ap.parse_args()
P = os.path.abspath(a.project); E = os.path.join(P, "edit"); A = os.path.join(P, "assets")
cj = json.load(open(os.path.join(E, "cuts.json")))
X264 = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-r", "30"]

fc, cum, joins = [], 0.0, []
for i, (s, e) in enumerate(cj["spans"]):
    d = (e - s) / a.speed; f0 = round(cum * 30); f1 = round((cum + d) * 30); cum += d
    fc.append(f"[0:v]trim=start={s}:end={e + 0.2},setpts=(PTS-STARTPTS)/{a.speed},fps=30,trim=end_frame={f1 - f0},setpts=PTS-STARTPTS[v{i}]")
    if i:
        joins.append(f0)
fc.append("".join(f"[v{i}]" for i in range(len(cj["spans"]))) + f"concat=n={len(cj['spans'])}:v=1:a=0[vo]")
open(os.path.join(E, "face_fc.txt"), "w").write(";\n".join(fc))
exact = os.path.join(E, "face_exact.mp4")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(E, "face_src.mp4"), "-filter_complex_script",
                os.path.join(E, "face_fc.txt"), "-map", "[vo]", *X264, exact], check=True)

W, H = 72, 128
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", exact, "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "-"],
                     capture_output=True, check=True).stdout
n = len(raw) // (W * H); fr = [raw[i * W * H:(i + 1) * W * H] for i in range(n)]
d = lambda p, q: sum(abs(u - v) for u, v in zip(fr[p], fr[q])) / (W * H)
base = sorted(d(i, i + 1) for i in range(0, n - 1, 3))[len(range(0, n - 1, 3)) // 2]
BIG = max(15.0, 4 * base)
freeze = []
for F in joins:
    if F < 3 or F + 4 >= n:
        continue
    before, at, after = d(F - 2, F - 1), d(F - 1, F), d(F, F + 1)
    if before > BIG and at > BIG:          # frame F-1 belongs to neither side
        freeze.append((F - 1, F - 1, F - 2))
    elif at > BIG and after > BIG:         # frame F belongs to neither side
        freeze.append((F, F, F + 1))
    else:
        k = max([j + 1 for j in range(3) if d(F + j, F + 3) > BIG] or [0])
        if k:
            freeze.append((F, F + k - 1, F + k))
print(f"face: {n} frames, voice {round(cj['total'] * 30)} frames, {len(joins)} joins, median motion {base:.1f}, freezes {freeze}")
out = os.path.join(A, "face.mp4")
if freeze and not a.no_freeze:
    g, cur = [], "[0:v]"
    for i, (p, q, r) in enumerate(freeze):
        g.append(f"{cur}split=2[m{i}][s{i}];[m{i}][s{i}]freezeframes=first={p}:last={q}:replace={r}[o{i}]"); cur = f"[o{i}]"
    open(os.path.join(E, "freeze_fc.txt"), "w").write(";".join(g))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", exact, "-filter_complex_script", os.path.join(E, "freeze_fc.txt"),
                    "-map", cur, *X264, out], check=True)
else:
    os.replace(exact, out)
json.dump({"joins": joins, "freeze": freeze}, open(os.path.join(E, "facefix.json"), "w"))
