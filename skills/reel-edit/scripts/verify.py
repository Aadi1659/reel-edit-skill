#!/usr/bin/env python3
"""Listening pass for an agent that cannot hear: transcripts and numbers catch wrong or repeated takes, chopped
words, pauses left in and jitter at joins. Run both checks; never render before --output passes.

python3 verify.py P --scan "a-b,c-d,..."   BEFORE cutting: for every chosen range
    - whisper in 1.1 s windows (0.9 s step) -> shows a second attempt hiding inside the range (a line started,
      dropped and said again without stopping the recording) and flags repeated 3-word runs
    - the 0.8 s BEFORE the range alone -> a previous take's tail must not be inside the range
    - the whole range alone, with its last word
python3 verify.py P --output                AFTER cutting (precut.py --run): FAILS on any of
    - a line whose transcript repeats a 3-word run (restart/double take)       -> re-pick the take
    - any silence >= 0.12 s at -38 dB in assets/voice.wav                    -> pause left in
    - a join with two big picture changes in a row, or face/voice frame count off by > 2 -> jitter / sync
    and prints every line's transcript: read each one, check its first and last word against the script.
"""
import argparse, json, os, re, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument("project"); ap.add_argument("--scan"); ap.add_argument("--output", action="store_true")
ap.add_argument("--lang", default="hi", help="Whisper language (hi keeps Hinglish in one transcript; en, auto, ...)")
ap.add_argument("--model", default=os.path.expanduser("~/.cache/hyperframes/whisper/models/ggml-medium.bin"))
a = ap.parse_args()
P = os.path.abspath(a.project); E = os.path.join(P, "edit"); A = os.path.join(P, "assets")
TMP = os.path.join(E, "_verify.wav"); os.makedirs(E, exist_ok=True)


def tr(src, s, e, pad=0.45):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, s):.3f}", "-t", f"{e - max(0, s):.3f}", "-i", src,
                    "-af", f"adelay={int(pad * 1000)}:all=1,apad=pad_dur={pad}", "-ar", "16000", "-ac", "1", TMP], check=True)
    o = subprocess.run(["whisper-cli", "-m", a.model, "-l", a.lang, "-f", TMP, "-t", "8", "-nt", "-np"],
                       capture_output=True, text=True, errors="replace").stdout
    return " ".join(o.split())


def repeats(text):
    """A restart repeats a run of words. Exact 3-word runs, or 4-word runs matched on each word's first letter
    (Whisper often spells two attempts of a mixed-language line differently). Two-word echoes pass."""
    w = [re.sub(r"[।,.?!%]", "", t) for t in text.split()]
    w = [t for t in w if t]
    tri = [" ".join(w[i:i + 3]) for i in range(len(w) - 2)]
    hit = {p for p in tri if tri.count(p) > 1}
    fl = [t[0] for t in w]
    quad = ["".join(fl[i:i + 4]) for i in range(len(fl) - 3)]
    for i, q in enumerate(quad):
        if quad.count(q) > 1:
            hit.add("~" + " ".join(w[i:i + 4]))
    return sorted(hit)


fail = []
if a.scan:
    src = os.path.join(E, "voice_src.wav")
    for r in a.scan.split(","):
        s, e = (float(v) for v in r.split("-"))
        print(f"\n=== {s}-{e}")
        print(f"  before {s - 0.8:.2f}-{s:.2f}: {tr(src, s - 0.8, s)}   <- must NOT be part of this line")
        t = s
        while t < e - 0.15:
            print(f"  {t:7.2f}-{min(e, t + 1.1):7.2f}: {tr(src, t, min(e, t + 1.1), 0.35)}")
            t += 0.9
        whole = tr(src, s, e)
        rep = repeats(whole)
        print(f"  WHOLE: {whole}" + (f"\n  !! repeated {rep}: two attempts in one range? keep only the last full one" if rep else ""))

if a.output:
    cj = json.load(open(os.path.join(E, "cuts.json"))); voice = os.path.join(A, "voice.wav")
    outs, cum = [], 0.0
    for s, e in cj["spans"]:
        d = (e - s) / cj.get("speed", 1.2); outs.append((cum, cum + d, s, e)); cum += d
    lines = []
    for x in outs:
        if lines and x[2] - lines[-1][-1][3] < 0.6:
            lines[-1].append(x)
        else:
            lines.append([x])
    print("--- lines (read every one: right take, first word, last word)")
    for L in lines:
        s, e = L[0][0], L[-1][1]
        t = tr(voice, s, e)
        rep = repeats(t)
        print(f"  out {s:6.2f}-{e:6.2f} src {L[0][2]}-{L[-1][3]}: {t}" + (f"   !! REPEAT {rep}" if rep else ""))
        if rep:
            fail.append(f"repeat in line at {s:.2f}: {rep}")
    sd = subprocess.run(["ffmpeg", "-i", voice, "-af", "silencedetect=n=-38dB:d=0.12", "-f", "null", "-"],
                        capture_output=True, text=True).stderr
    gaps = re.findall(r"silence_start: ([0-9.]+)[\s\S]*?silence_end: ([0-9.]+)", sd)
    gaps = [(float(p), float(q)) for p, q in gaps if float(q) < cj["total"] - 0.05 and float(p) > 0.05]
    print("--- pauses >= 0.12 s:", gaps or "none")
    fail += [f"pause {p:.2f}-{q:.2f}" for p, q in gaps]
    fx = os.path.join(E, "facefix.json")
    if not os.path.exists(fx):
        fail.append("facefix.py not run (face video not frame-exact)")
    else:
        W, H = 72, 128
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(A, "face.mp4"), "-vf", f"scale={W}:{H},format=gray",
                              "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        n = len(raw) // (W * H); fr = [raw[i * W * H:(i + 1) * W * H] for i in range(n)]
        d = lambda p, q: sum(abs(u - v) for u, v in zip(fr[p], fr[q])) / (W * H)
        base = sorted(d(i, i + 1) for i in range(0, n - 1, 3))[len(range(0, n - 1, 3)) // 2]
        BIG = max(15.0, 4 * base)
        bad = []
        for F in json.load(open(fx))["joins"]:
            if 3 <= F < n - 3:
                seq = [d(F + j, F + j + 1) for j in range(-2, 2)]
                if sum(1 for v in seq if v > BIG) >= 2 and any(seq[i] > BIG and seq[i + 1] > BIG for i in range(3)):
                    bad.append(F)
        vf = round(cj["total"] * 30)
        print(f"--- face {n} frames vs voice {vf}; jitter joins: {bad or 'none'}")
        if bad:
            fail.append(f"jitter at frames {bad}")
        if abs(n - vf) > 3:
            fail.append(f"face/voice length off by {n - vf} frames")

if os.path.exists(TMP):
    os.remove(TMP)
if a.output:
    print("\nVERIFY:", "FAIL\n  - " + "\n  - ".join(fail) if fail else "PASS (now read every line above against the script)")
    sys.exit(1 if fail else 0)
