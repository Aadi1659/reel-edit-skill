#!/usr/bin/env python3
"""dewind.py <in.wav> <out.wav> [--hp 80] [--pop 200] [--report]

Wind / breath-pop fix for a lavalier or wired mic held too close to the mouth. Only touches the wind:
- a steady high-pass at --hp (80 Hz, 24 dB/oct), below the speaking voice, removes the constant rumble;
- each pop (20 ms frames where the <90 Hz band is louder than the 400 Hz+ voice band; normal speech sits ~19 dB under)
  gets a --pop (200 Hz) high-pass for just that burst, 30 ms in / 60 ms out. Everything else is the raw voice:
  no EQ above 80 Hz, no denoise, no compression. Loudness is set later by recut.py as usual.
Run on edit/voice_src.wav (keep the original as voice_src_raw.wav), then re-run recut.py with the same pinned ranges.
"""
import argparse, array, math, os, subprocess, tempfile, wave

ap = argparse.ArgumentParser()
ap.add_argument("inp"); ap.add_argument("out")
ap.add_argument("--hp", type=float, default=80); ap.add_argument("--pop", type=float, default=200)
ap.add_argument("--report", action="store_true")
a = ap.parse_args()
tmp = tempfile.mkdtemp()
ff = lambda *x: subprocess.run(["ffmpeg", "-v", "error", "-y", *x], check=True)
SR = 8000
lo, hi = os.path.join(tmp, "lo.wav"), os.path.join(tmp, "hi.wav")
ff("-i", a.inp, "-ac", "1", "-ar", str(SR), "-af", "lowpass=f=90,lowpass=f=90,lowpass=f=90", lo)
ff("-i", a.inp, "-ac", "1", "-ar", str(SR), "-af", "highpass=f=400,highpass=f=400", hi)


def db(f, win=0.02):
    w = wave.open(f); x = array.array("h", w.readframes(w.getnframes())); n = int(SR * win)
    return [20 * math.log10(math.sqrt(sum(v * v for v in x[i:i + n]) / n) + 1e-9) - 90.3 for i in range(0, len(x) - n, n)]


L, H = db(lo), db(hi)
hot = [l > -42 and l > h for l, h in zip(L, H)]
bursts, i = [], 0
while i < len(hot):
    if hot[i]:
        j = i
        while j < len(hot) and any(hot[j:j + 3]): j += 1
        bursts.append((max(0.0, i * 0.02 - 0.04), j * 0.02 + 0.04)); i = j
    else:
        i += 1
if a.report:
    print(f"{len(bursts)} pops:", ", ".join(f"{s:.2f}-{e:.2f}" for s, e in bursts))

# envelope as audio (1 kHz, 0..1): 1 inside a pop, 30 ms ramp in, 60 ms ramp out
dur = len(L) * 0.02 + 1
ER = 1000
env = [0.0] * int(dur * ER)
for s, e in bursts:
    for k in range(max(0, int((s - 0.03) * ER)), min(len(env), int((e + 0.06) * ER))):
        t = k / ER
        env[k] = max(env[k], min(1.0, (t - (s - 0.03)) / 0.03, ((e + 0.06) - t) / 0.06))
ew, iw = os.path.join(tmp, "env.wav"), os.path.join(tmp, "inv.wav")
for path, vals in ((ew, env), (iw, [1 - v for v in env])):
    w = wave.open(path, "w"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(ER)
    w.writeframes(array.array("h", [int(v * 32767) for v in vals]).tobytes()); w.close()

info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels", "-of", "csv=p=0", a.inp],
                      capture_output=True, text=True).stdout.strip().split(",")
sr, ch = info[0], info[1]
lay = "mono" if ch == "1" else "stereo"
up = f"aresample={sr},aformat=sample_fmts=fltp," + ("pan=mono|c0=c0" if ch == "1" else "pan=stereo|c0=c0|c1=c0")
hp = f"highpass=f={a.hp}:p=2,highpass=f={a.hp}:p=2"
pp = f"highpass=f={a.pop}:p=2,highpass=f={a.pop}:p=2"
graph = (f"[0:a]aformat=sample_fmts=fltp,asplit=2[x][y];[1:a]{up}[ie];[2:a]{up}[pe];"
         f"[x]{hp}[xa];[y]{pp}[yb];[xa][ie]amultiply[A];[yb][pe]amultiply[B];[A][B]amix=inputs=2:normalize=0:duration=first[o]")
ff("-i", a.inp, "-i", iw, "-i", ew, "-filter_complex", graph, "-map", "[o]", "-c:a", "pcm_s16le", "-ar", sr, a.out)
print(f"dewind: {len(bursts)} pops softened, steady {a.hp:.0f} Hz high-pass -> {a.out}")
