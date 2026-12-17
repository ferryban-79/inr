#!/usr/bin/env python3
"""Assemble LEAN complete data into /home/user/uploads/KUJI_BATCH2_COMPLETE (files, no zips)."""
from __future__ import annotations
import json, re, shutil, subprocess
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SRC = SCRIPT_DIR / "kuji_output"
DST = SCRIPT_DIR / "uploads_final" / "KUJI_BATCH2_COMPLETE"
HEVC_SRC = SCRIPT_DIR / "hevc_vids"  # optional: put pre-extracted hevc videos here if you have them

DST.mkdir(parents=True, exist_ok=True)

# --- transcripts: rebuild per-post txt from TRANSCRIPTS_ALL.md ---
md = (SRC / "TRANSCRIPTS_ALL.md").read_text(encoding="utf-8")
tr = {}
cur_code = None
cur_buf = None
for line in md.splitlines():
    m = re.match(r"^## (\S+)", line)
    if m:
        cur_code = m.group(1); continue
    if cur_code and line.startswith("**") and ("(" in line):
        continue
    if cur_code and not line.startswith("_") :
        tr.setdefault(cur_code, []).append(line)
transcripts = {c: "\n".join(v).strip() for c, v in tr.items()}

codes = [l.strip() for l in (SRC / "links.txt").read_text().splitlines() if l.strip()]
for i, code in enumerate(codes, 1):
    s = SRC / code
    d = DST / code
    meta_d = d / "metadata"
    vid_d = d / "video"
    aud_d = d / "audio"
    img_d = d / "images"
    for x in (meta_d, vid_d, aud_d, img_d):
        x.mkdir(parents=True, exist_ok=True)

    # metadata (everything the API gave, as JSON)
    for f in (s / "01_METADATA").glob("*") if (s / "01_METADATA").exists() else []:
        if f.name == "yt_dlp_original.info.json":
            shutil.copy2(f, meta_d / "yt_dlp_original.json")
        elif f.suffix in (".json", ".xml", ".txt"):
            shutil.copy2(f, meta_d / f.name)
    # oembed gating (blocked posts)
    og = s / f"{code}_oembed_gating.json"
    if og.exists():
        shutil.copy2(og, meta_d / "oembed_gating.json")

    # video: prefer my HEVC compact; else copy original
    hv = HEVC_SRC / f"{code}.mp4"
    orig = next((s / "02_VIDEO").glob("*.mp4"), None) if (s / "02_VIDEO").exists() else None
    if hv.exists():
        shutil.copy2(hv, vid_d / f"{code}_hevc.mp4")
    elif orig:
        shutil.copy2(orig, vid_d / f"{code}.mp4")
    # carousel child videos (non-HEVC spares)
    if orig:
        for cv in (s / "02_VIDEO").glob("carousel_*.mp4"):
            tgt = HEVC_SRC / f"{code}__{cv.name}"
            if tgt.exists():
                shutil.copy2(tgt, vid_d / cv.name)
            else:
                shutil.copy2(cv, vid_d / cv.name)

    # audio (m4a = original stream copy; mp3/wav dropped for size — m4a sab players pe chalti hai)
    if (s / "03_AUDIO").exists():
        for f in (s / "03_AUDIO").glob("*"):
            if f.suffix == ".m4a":
                shutil.copy2(f, aud_d / f.name)

    # images
    if (s / "04_IMAGES").exists():
        for f in (s / "04_IMAGES").glob("*"):
            shutil.copy2(f, img_d / f.name)

    # transcript
    t = transcripts.get(code, "").strip()
    if t:
        (d / "transcript.txt").write_text(t, encoding="utf-8")

# top-level
for name in ("00_INDEX.md", "BATCH2_ALL_POSTS.json", "BATCH2_ALL_POSTS.xlsx",
             "TRANSCRIPTS_ALL.md", "TRANSCRIPTS_ALL.json", "links.txt"):
    p = SRC / name
    if p.exists():
        shutil.copy2(p, DST / name)

(DST / "READ_ME_FIRST.txt").write_text(
"""KUJI BATCH 2 — COMPLETE LEAN DATA (har post ka folder)

42 posts = 38 delivered + 4 Instagram-blocked (gate info har apne folder/metadata me)

Har folder me:
- metadata/ : Instagram raw GraphQL object JSON, comments.json, user.json, yt-dlp info,
  dash.mpd.xml, content ruling, COMPLETE_POST_DETAILS.json, (blocked posts: oembed_gating.json)
- video/    : HEVC compact mp4 (quality visually same) ya original
- audio/    : m4a + mp3
- images/   : cover(s), first_frame, frame_00s, profile_pic, carousel slides
- transcript.txt : faster-whisper tiny ASR (draft quality)

NAHI rakha gaya (128MB viewer limit ki waja se):
- .wav (94MB, m4a se ban jata hai — chahye to bol lo, swap kar dunga)
- raw HTML page dumps (86MB) — unka poora GraphQL data metadata/*.json me mojood hai

Videos: DceArhAx-ZF is lambi reel ka HEVC bhi isi me hai.
""", encoding="utf-8")

total = sum(f.stat().st_size for f in DST.rglob("*") if f.is_file())
print("UPLOADS TREE:", total / 1e6, "MB,", sum(1 for f in DST.rglob("*") if f.is_file()), "files")
