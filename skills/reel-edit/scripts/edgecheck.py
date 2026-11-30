#!/usr/bin/env python3
"""Pre-cut check: pick precut's --th from the real voice level, and find phone jolts at range edges.

python3 edgecheck.py P [--takes "a-b,c-d,..."] [--spike 15] [--win 0.45]

1. Levels: 10 ms RMS percentiles of edit/voice_src.wav and a suggested `precut.py --th` (median - 3 dB).
   Recording levels vary by 10 dB between shoots; a fixed threshold sitting at the voice's median eats word endings.
2. Jolts: frame-to-frame motion (96x170 gray, mean abs diff) in the last --win s (default 1.0) before each range end (+ the tail
   precut will add) and the first 0.3 s after each range start. Normal talking = 1-5, hand gestures 8-13, a phone
   jolt 20-50+. Any frame over --spike is reported with a safe end/start to use instead.
"""
import argparse, math, os, struct, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument("project")
ap.add_argument("--takes", default="")
ap.add_argument("--spike", type=float, default=15.0)
ap.add_argument("--win", type=float, default=1.0)
ap.add_argument("--tail", type=float, default=0.12)
a = ap.parse_args()
P = os.path.abspath(a.project)
E = os.path.join(P, "edit")

# ---- levels
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(E, "voice_src.wav"), "-ac", "1", "-ar", "16000",
                      "-f", "s16le", "-"], capture_output=True).stdout
x = struct.unpack(f"<{len(raw) // 2}h", raw)
db = []
for i in range(0, len(x) - 160, 160):
    seg = x[i:i + 160]
    db.append(20 * math.log10(math.sqrt(sum(v * v for v in seg) / 160) / 32768 + 1e-9))
s = sorted(db)
pct = {p: round(s[int(len(s) * p / 100)], 1) for p in (10, 25, 50, 75, 90)}
print("voice level percentiles (dBFS, 10 ms):", pct)
print(f"suggested: precut.py --th {round(pct[50] - 3)} --minp 0.2 --pad 0.05 --tail 0.12   (noise floor ~{pct[10]})")

if not a.takes:
    sys.exit(0)

# ---- jolts
W, H = 96, 170


def motion(t0, dur):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(max(0, t0)), "-t", str(dur), "-i", os.path.join(E, "face_src.mp4"),
                        "-vf", f"fps=30,scale={W}:{H},format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    n = len(r) // (W * H)
    fr = [r[k * W * H:(k + 1) * W * H] for k in range(n)]
    return [(max(0, t0) + (k + 1) / 30, sum(abs(p - q) for p, q in zip(fr[k], fr[k + 1])) / (W * H)) for k in range(n - 1)]


bad = 0
for rng in a.takes.split(","):
    st, en = (float(v) for v in rng.split("-"))
    tail = [(t, m) for t, m in motion(en - a.win, a.win + a.tail) if m > a.spike]
    head = [(t, m) for t, m in motion(st, 0.3) if m > a.spike]
    msg = []
    if tail:
        t, m = tail[0]
        msg.append(f"END jolt {m:.0f} at {t:.2f} -> end the range at {t - 0.03:.2f}")
    if head:
        t, m = head[-1]
        msg.append(f"START jolt {m:.0f} at {t:.2f} -> start at {t + 0.04:.2f}")
    bad += bool(msg)
    print(f"  {rng:>16}  " + ("; ".join(msg) if msg else "ok"))
print("jolts found:", bad, "range(s)" if bad else "(clean)")
