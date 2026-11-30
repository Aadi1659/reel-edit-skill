# reel-edit: a Claude skill that edits your face-cam reels

Record yourself talking to the camera. Drop the clips into Claude Code, say **"edit this reel"**, and get a finished
1080x1920 reel: dead air cut, colour graded, every word animated on screen, screenshots and sound effects added, rendered.

What it does, step by step:

- **prep**: iPhone HDR (HLG) to normal SDR, 30 fps, a cinematic grade; your voice stays raw
- **precise cut**: one clean take per line, inner pauses out, whole word endings kept, frame-exact joins with no jitter,
  checked by transcribing every line (`edgecheck.py`, `verify.py`, `precut.py`, `facefix.py`). Voice levelled to -14 LUFS
- **recut**: the gentle alternative that keeps every sentence and its pauses whole, with soft joins
- **logos**: fetches the real app icons of the tools you mention (App Store artwork or the product's own site logo)
- **words**: Whisper word timings, so every word on screen lands exactly when you say it
- **edit**: big serif kinetic type over your face, plus cutaways (real screenshots in a card, logo statements)
- **check, snap, render**: catches overlap errors, shows a cheap preview strip, then one final render

Built on [HyperFrames](https://github.com/heygen-com/hyperframes) (HTML to video, Apache-2.0).

## Install

You need: **macOS** (the HDR and gaze steps use Swift), **Claude Code**, **ffmpeg**, **Node 18+**, **Python 3**, and
**whisper-cpp** for the verify step.

```bash
brew install ffmpeg node whisper-cpp
git clone https://github.com/Aadi1659/reel-edit-skill
mkdir -p ~/.claude/skills && cp -R reel-edit-skill/skills/reel-edit ~/.claude/skills/
```

Then open Claude Code in any folder and say:

> edit this reel: /path/to/IMG_1234.MOV. Here's my script: ...

Claude follows `SKILL.md`: it creates `reels/reel-01/`, runs the pipeline, builds the edit, shows you frames, and renders
`reels/reel-01/renders/reel-01.mp4`.

You can also run the steps yourself:

```bash
R=~/.claude/skills/reel-edit/scripts/reel.py
python3 $R new    reels/reel-01
python3 $R prep   reels/reel-01 /path/IMG_1234.MOV
S=~/.claude/skills/reel-edit/scripts
python3 $S/edgecheck.py reels/reel-01 --takes "1.2-4.8,6.0-9.5"   # one range per line, source seconds
python3 $S/verify.py    reels/reel-01 --scan  "1.2-4.8,6.0-9.5"
python3 $S/precut.py    reels/reel-01 --takes "1.2-4.8,6.0-9.5" --run
python3 $S/verify.py    reels/reel-01 --output
python3 $R words  reels/reel-01
python3 $R render reels/reel-01 reel-01
```

## Assets and licences

- **Code and templates**: MIT (see `LICENSE`).
- **Font**: Instrument Serif, SIL Open Font License 1.1 (`template/assets/fonts/OFL.txt`).
- **Sound effects** are not in this repo. `new` copies them from HyperFrames' bundled library (Pixabay Content License).
- **Logos** are not in this repo. `new` downloads a few from [simple-icons](https://simpleicons.org) (CC0) and `logos.py`
  downloads official app icons at edit time. The marks belong to their owners. Only use them to refer to the product.
- **Inter** font: SIL Open Font License 1.1 (`template/assets/fonts/Inter-NOTICE.txt`).
- Use only footage, screenshots and music you have the rights to.
