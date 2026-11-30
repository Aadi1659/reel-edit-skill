#!/usr/bin/env python3
"""Precise cut: one clean range per line, word endings kept, inner pauses out, 1.2x, frame-exact face.

python3 precut.py P --takes "a-b,c-d,..." [--th DB] [--minp 0.2] [--pad 0.05] [--tail 0.12] [--speed 1.2] [--run]

--takes   one range per line, in play order (source seconds), each inside ONE clean attempt. Check them with
          verify.py --scan first: two attempts inside one range = the line plays twice; a range that starts on the
          previous take's tail = a stray sound before the line. End each range at the NEXT utterance's start and let
          this script trim, so no line gets chopped.
--th      speech level in dBFS. Default: the voice's median 10 ms level minus 3 dB (edgecheck.py prints it). A
          threshold at or above the median eats soft word endings.
--tail    kept after the last loud frame. Below 0.12 s, soft endings ("-s", "-t", trailing vowels) get clipped.
--minp    shortest inner pause that is cut. Make the edit tighter or looser with this, not with --th or --tail.
Per range: head/tail trimmed to the first/last 10 ms frame >= --th; every inner run below --th lasting >= --minp s
is cut (--pad kept each side). Without --run it only prints (dry run).
With --run: recut.py pinned (--add keep --cut cuts --pre 0 --post 0 --order), then facefix.py (frame-exact face).
Writes edit/precut.txt (keep / cut lists). Then run verify.py P --output.
"""
import argparse, math, os, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("project"); ap.add_argument("--takes", required=True)
ap.add_argument("--th", type=float, default=None); ap.add_argument("--minp", type=float, default=0.2)
ap.add_argument("--pad", type=float, default=0.05); ap.add_argument("--tail", type=float, default=0.12)
ap.add_argument("--speed", type=float, default=1.2); ap.add_argument("--run", action="store_true")
a = ap.parse_args()
P = os.path.abspath(a.project); E = os.path.join(P, "edit")
PAD, HEAD, TAIL = a.pad, 0.03, a.tail

raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(E, "voice_src.wav"), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                     capture_output=True, check=True).stdout
x = struct.unpack(f"<{len(raw) // 2}h", raw)
db = [20 * math.log10(math.sqrt(sum(v * v for v in x[i:i + 160]) / max(1, len(x[i:i + 160]))) / 32768 + 1e-9)
      for i in range(0, len(x), 160)]
if a.th is None:
    a.th = round(sorted(db)[len(db) // 2] - 3)
    print(f"--th {a.th} (median voice level - 3 dB)")

keep, cuts = [], []
for r in a.takes.split(","):
    s0, e0 = (float(v) for v in r.split("-"))
    fr = [k for k in range(int(s0 * 100), min(len(db), int(e0 * 100))) if db[k] >= a.th]
    if not fr:
        sys.exit(f"no voice above {a.th} dB in {r}")
    s = round(max(s0, fr[0] / 100 - HEAD), 2); e = round(min(e0, (fr[-1] + 1) / 100 + TAIL), 2)
    k, inner = int(s * 100), []
    while k < int(e * 100):
        if db[k] < a.th:
            j = k
            while j < int(e * 100) and db[j] < a.th:
                j += 1
            if (j - k) / 100 >= a.minp and k / 100 > s + 0.05 and j / 100 < e - 0.05:
                inner.append((round(k / 100 + PAD, 2), round(j / 100 - PAD, 2)))
            k = j
        else:
            k += 1
    keep.append((s, e)); cuts += inner
    flag = "  <- ends at your range end: is the last word cut? widen the range" if abs(e - e0) < 0.02 else ""
    print(f"{s:8.2f}-{e:8.2f}" + (f"  pauses out {inner}" if inner else "") + flag)

fmt = lambda rr: ",".join(f"{p:.2f}-{q:.2f}" for p, q in rr)
open(os.path.join(E, "precut.txt"), "w").write(f"takes {a.takes}\nkeep {fmt(keep)}\ncut {fmt(cuts)}\n")
if a.run:
    subprocess.run([sys.executable, os.path.join(HERE, "recut.py"), P, "--th", "-20", "--merge", "0.01", "--minlen", "99",
                    "--pre", "0", "--post", "0", "--speed", str(a.speed), "--order", "--add", fmt(keep)]
                   + (["--cut", fmt(cuts)] if cuts else []), check=True, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, os.path.join(HERE, "facefix.py"), P, "--speed", str(a.speed)], check=True)
    print("cut done -> now: python3 verify.py", P, "--output")
