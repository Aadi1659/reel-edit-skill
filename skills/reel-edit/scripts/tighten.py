#!/usr/bin/env python3
"""Aggressive cut with a look-away pass: inner pauses out, look-aways out, 1.2x, no chopped last words.
precut.py is the main cut; use this one when you also want eyes-off-camera moments removed.

usage: tighten.py P --add "a-b,c-d,..." [--speed 1.2] [--tag A] [--no-run]

  --add    the chosen takes, in play order (source seconds, like recut.py --add). One beat per range.
  --tag    name for this variant (hook A/B/C): writes edit/tight_<tag>.json and edit/cuts_<tag>.json

Steps (all on edit/voice_src.wav + edit/face_src.mp4 from `reel.py prep`):
  1. head/tail of each range trimmed to the speech; every pause >= 0.14 s inside a range -> --cut (0.05 s kept each side)
  2. gaze scan (gaze.swift, Apple Vision, 15 fps, cached in edit/gaze.csv): frames where the pupils go to the side/down,
     the head turns, or the face is lost. Runs >= 2 frames, merged across gaps < 0.2 s.
       - at the start of a range and mostly silent  -> range starts after it
       - at the end of a range                        -> range ends where the look-away starts (then step 3)
       - inside a range and mostly silent             -> cut
       - inside a range while talking                 -> kept (cutting loses words); listed in the report
  3. tail check: every end that moved into speech is re-extended in 0.06 s steps until Whisper hears the same last word
     as the untrimmed range.
  4. recut.py --speed S --order --add <ranges> --cut <cuts> (pinned, no padding), unless --no-run.
Output edit/tight[_tag].json = {"keep": "a-b,...", "cut": "x-y,...", "orig": "<--add>"} (keep has one range per beat,
so a build can map beats from source ranges instead of span indexes).
Gaze thresholds (TH) were tuned on one face and one camera setup: check a contact sheet and retune for yours.
"""
import argparse, array, csv, json, math, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.expanduser("~/.cache/hyperframes/whisper/models/ggml-small.bin")
TH = dict(pxhi=0.040, pxlo=-0.085, pylo=0.012, nxhi=0.0, nyhi=-0.55)   # tuned on one face/setup: retune from a contact sheet

ap = argparse.ArgumentParser()
ap.add_argument("project"); ap.add_argument("--add", required=True); ap.add_argument("--speed", type=float, default=1.2)
ap.add_argument("--tag", default=""); ap.add_argument("--no-run", action="store_true")
ap.add_argument("--lang", default="hi", help="Whisper language for the tail check")
ap.add_argument("--pause", type=float, default=0.14); ap.add_argument("--silence", type=float, default=-34.0)
a = ap.parse_args()
P = os.path.abspath(a.project); E = os.path.join(P, "edit"); V = os.path.join(E, "voice_src.wav")
rng = [tuple(map(float, r.split("-"))) for r in a.add.split(",") if r]

# ---- audio: 30 ms dB track + silences
raw = os.path.join(E, "_v16.raw")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", V, "-ac", "1", "-ar", "16000", "-f", "s16le", raw], check=True)
pcm = array.array("h", open(raw, "rb").read()); os.remove(raw)
db = []
for i in range(0, len(pcm) - 480, 480):
    s = sum(x * x for x in pcm[i:i + 480]) / 480; db.append(10 * math.log10(s / 32768 ** 2 + 1e-12))
out = subprocess.run(["ffmpeg", "-i", V, "-af", f"silencedetect=n={a.silence}dB:d={a.pause}", "-f", "null", "-"], capture_output=True, text=True).stderr
v = [float(x) for x in re.findall(r"silence_(?:start|end): ([0-9.]+)", out)]
sil = list(zip(v[0::2], v[1::2]))
frac = lambda x, y: (lambda s: sum(1 for d in s if d > a.silence) / max(1, len(s)))(db[int(x / 0.03):int(y / 0.03) + 1])

# ---- gaze (cached)
G = os.path.join(E, "gaze.csv")
if not os.path.exists(G):
    binp = os.path.join(HERE, "gaze")
    if not os.path.exists(binp):
        subprocess.run(["swiftc", "-O", os.path.join(HERE, "gaze.swift"), "-o", binp], check=True, stderr=subprocess.DEVNULL)
    with open(G, "w") as f:
        subprocess.run([binp, os.path.join(E, "face_src.mp4"), "15"], stdout=f, stderr=subprocess.DEVNULL, check=True)


def away(r):
    if "nan" in (r["px"], r["py"], r["nx"], r["ny"]): return True
    px, py, nx, ny = (float(r[k]) for k in ("px", "py", "nx", "ny"))
    return px > TH["pxhi"] or px < TH["pxlo"] or py < TH["pylo"] or nx > TH["nxhi"] or ny > TH["nyhi"]


dt = 1 / 15; runs, cur = [], None
for r in csv.DictReader(open(G)):
    t = float(r["t"])
    if away(r): cur = [t, t + dt] if cur is None else [cur[0], t + dt]
    else:
        if cur and cur[1] - cur[0] >= 2 * dt - 1e-6: runs.append(cur)
        cur = None
if cur: runs.append(cur)
look = []
for r in runs:
    if look and r[0] - look[-1][1] < 0.2: look[-1][1] = r[1]
    else: look.append(r)

# ---- whisper helper for the tail check
TMP = os.path.join(E, "_tf.wav")


def words(x, y):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(x), "-t", str(round(y - x, 3)), "-i", V, "-ac", "1", "-ar", "16000", TMP])
    o = subprocess.run(["whisper-cli", "-m", MODEL, "-l", a.lang, "-f", TMP, "-nt", "-np"], capture_output=True, text=True, errors="replace").stdout
    return re.sub(r"[।,.?!]", "", o).split()


keep, cuts, talking = [], [], []
for a0, b0 in rng:
    s, e = a0, b0
    for x, y in sil:                                   # trim to speech
        if x <= s + 0.02 and s < y < e: s = max(s, y - 0.04)
        if y >= e - 0.02 and s < x < e: e = min(e, x + 0.08)
    full_end = e
    for x, y in look:                                  # look-aways
        if not (x < e and y > s): continue
        x, y = max(s, x), min(e, y)
        if x <= s + 0.05 and frac(x, y) < 0.35: s = y
        elif y >= e - 0.05:                            # never earlier than 60 ms before the last loud frame
            ls = max([i * 0.03 + 0.03 for i in range(int(s / 0.03), int(e / 0.03)) if db[i] > a.silence] or [e])
            e = max(s + 0.2, x, min(e, ls - 0.06))
        elif frac(x, y) < 0.35: cuts.append((x, y))
        else: talking.append((round(x, 2), round(y, 2)))
    for x, y in sil:                                   # inner pauses
        if x > s + 0.05 and y < e - 0.05 and y - x >= a.pause: cuts.append((x + 0.05, y - 0.04))
    if b0 - e > 0.04:                                  # tail check against the untrimmed take
        ref = words(s, b0); last = ref[-1][:2] if ref else ""
        while e < b0:
            w = words(s, e)
            if w and len(w) >= len(ref) and w[-1][:2] == last: break
            e = round(min(b0, e + 0.06), 2)
    keep.append((round(s, 2), round(e, 2)))
if os.path.exists(TMP): os.remove(TMP)

cuts = [(round(x, 2), round(y, 2)) for x, y in sorted(cuts) if any(s < x and y < e for s, e in keep)]
fmt = lambda L: ",".join(f"{x:.2f}-{y:.2f}" for x, y in L)
tag = f"_{a.tag}" if a.tag else ""
json.dump({"keep": fmt(keep), "cut": fmt(cuts), "orig": a.add}, open(os.path.join(E, f"tight{tag}.json"), "w"))
before = sum(y - x for x, y in rng); after = sum(y - x for x, y in keep) - sum(y - x for x, y in cuts)
print(f"keep {len(keep)} ranges, {len(cuts)} inner cuts: {before:.1f}s -> {after:.1f}s source, {after / a.speed:.1f}s at {a.speed}x")
if talking: print("look-aways left in (you were talking):", " ".join(f"{x}-{y}" for x, y in talking))
if not a.no_run:
    subprocess.run([sys.executable, os.path.join(HERE, "recut.py"), P, "--th", "-20", "--merge", "0.01", "--minlen", "99", "--pre", "0", "--post", "0",
                    "--speed", str(a.speed), "--order", "--add", fmt(keep)] + (["--cut", fmt(cuts)] if cuts else []), check=True, stdout=subprocess.DEVNULL)
    if a.tag:
        import shutil; shutil.copy(os.path.join(E, "cuts.json"), os.path.join(E, f"cuts{tag}.json"))
    print("recut done ->", os.path.join(E, "cuts.json"))
