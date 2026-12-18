#!/usr/bin/env python3
"""
Platform-independent downloader (replaces download_all.sh).
Works the same on Windows (plain cmd/PowerShell, no Git Bash needed), Linux, and Mac.

Reads links.txt (full URLs or bare shortcodes, one per line — trailing newline or
not, both fine), fetches each with yt-dlp, and writes kuji_output/<code>/...

Can be run standalone (downloads everything up front) or imported — run_pipeline.py
calls download_one(code) per link so download -> process -> extract happens for
each link before moving to the next, instead of downloading everything first.

Exit codes (standalone run): 0 = everything downloaded fine. 2 = SOME links failed
but at least one succeeded. 1 = total failure (no links.txt / no valid links / every
single link failed).
"""
import os
import random
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR / "kuji_output"
LIST = SCRIPT_DIR / "links.txt"
LOG = ROOT / "download.log"

# Accepts both link styles Instagram hands out:
#   https://www.instagram.com/reel/<code>/            (classic)
#   https://www.instagram.com/<username>/reel/<code>/ (newer "copy link" style)
# plus /p/, /reels/ and /tv/ paths.
CODE_RE = re.compile(
    r"^https?://(?:www\.)?instagram\.com/(?:[^/?#]+/)?(?:p|reel|reels|tv)/([^/?#]+)", re.I)


def log(msg: str):
    print(msg)
    ROOT.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def to_shortcode(raw: str) -> str:
    raw = raw.strip()
    m = CODE_RE.match(raw)
    return m.group(1) if m else raw


def _plan():
    """Collection plan (ig_collections.load_plan) or None when there is no collections/ folder."""
    try:
        import ig_collections as ic
        return ic.load_plan(SCRIPT_DIR)
    except Exception as e:
        print(f"⚠️  collections plan failed ({e}) — falling back to plain links.txt")
        return None


def read_codes():
    plan = _plan()
    if plan is not None:
        # Collections mode: every collections/*/links.txt, duplicates across collections
        # removed (a post is downloaded once), ordered by primary category.
        codes = list(plan["codes"])
    else:
        if not LIST.exists():
            return []
        raw_lines = LIST.read_text(encoding="utf-8").splitlines()  # handles missing trailing newline fine
        codes = []
        for l in raw_lines:
            if l.strip():
                c = to_shortcode(l)
                if c not in codes:          # drop duplicate links
                    codes.append(c)
    # Runner chunking: worker N of M takes links N, N+M, N+2M ... (no-op when unset)
    total = int(os.environ.get("TOTAL_CHUNKS", "1") or 1)
    idx = int(os.environ.get("CHUNK_INDEX", "0") or 0)
    if total > 1:
        codes = [c for i, c in enumerate(codes) if i % total == idx]
    return codes


def code_categories():
    """{code: [category, ...]} (primary first) in collections mode, {} otherwise."""
    plan = _plan()
    return dict(plan["cats"]) if plan is not None else {}


def find_yt_dlp_cmd():
    """Prefer a real yt-dlp on PATH; fall back to `python -m yt_dlp` (covers pip
    installs on Windows where the yt-dlp.exe shim isn't on PATH)."""
    if shutil.which("yt-dlp"):
        return ["yt-dlp"]
    return [sys.executable, "-m", "yt_dlp"]


def _is_image_post(dest, code):
    """yt-dlp only handles video. For an image-only post or an all-image carousel it
    exits non-zero ("No video formats found") and writes no info.json — but the page
    dump it saved (--write-pages) still holds the post's full media object, including
    the real image urls, which process_batch.py / extract-fixed.py can work from.
    Returns True only when that dump positively identifies this post as an image or
    carousel — never for a video whose download merely failed."""
    try:
        import process_batch as pb  # lazy import: download.py stays usable on its own
    except Exception:
        return False
    for dump in dest.glob("*.dump"):
        if f"_p_{code}.dump" not in dump.name:
            continue
        try:
            media, _xig, _dialog, _html = pb.extract_from_dump(dump, code)
        except Exception:
            continue
        if not media:
            continue
        is_video = bool(media.get("media_type") == 2
                        or media.get("product_type") in ("clips", "igtv")
                        or media.get("video_versions")
                        or media.get("video_dash_manifest")
                        or "Video" in str(media.get("__typename") or ""))
        has_images = bool(media.get("carousel_media")
                          or ((media.get("image_versions2") or {}).get("candidates")))
        if has_images and not is_video:
            return True
    return False


def download_one(code, tag=""):
    """Download a single shortcode. Returns True on success (info.json present,
    yt-dlp exit 0), False otherwise. Safe to call repeatedly — skips if the media
    already exists on disk."""
    dest = ROOT / code
    dest.mkdir(parents=True, exist_ok=True)

    if (dest / f"{code}.mp4").exists() or (dest / f"{code}.info.json").exists():
        log(f"{tag} SKIP {code} (already fetched)")
        return True

    log(f"{tag} START {code} {datetime.now().astimezone().isoformat(timespec='seconds')}")
    cmd = find_yt_dlp_cmd() + [
        # We DO need yt-dlp to actually download the video here: Instagram Reels are
        # served as DASH (fragmented) and yt-dlp is the only thing in this pipeline
        # that can assemble those fragments into one real mp4 — a plain HTTP GET
        # (which is all extract-fixed.py's downloader does) can't. The public/
        # logged-out page dump also doesn't expose a direct progressive video url at
        # all, so there is no CDN-url shortcut for video like there is for the image.
        # extract-fixed.py MOVES (not copies) this file into its final named location,
        # so it still only exists once on disk when the pipeline finishes.
        "--write-info-json", "--write-pages", "--write-comments",
        "--no-playlist", "--retries", "3", "--fragment-retries", "3",
        "-o", str(dest / f"{code}.%(ext)s"),
        f"https://www.instagram.com/p/{code}/",
    ]
    with LOG.open("a", encoding="utf-8") as f:
        proc = subprocess.run(cmd, cwd=dest, stdout=f, stderr=subprocess.STDOUT)
    rc = proc.returncode
    log(f"{tag} END {code} rc={rc} {datetime.now().astimezone().isoformat(timespec='seconds')}")

    # move any stray *.dump files this run produced into the code's own 06_RAW
    for f in ROOT.glob("*.dump"):
        if f.name.startswith(code + "_") or f.name == "https_-_www.instagram.com_.dump":
            target_dir = dest / "06_RAW"
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(target_dir / f.name))

    info_ok = (dest / f"{code}.info.json").exists()
    if rc != 0 or not info_ok:
        if _is_image_post(dest, code):
            # Image-only post / image carousel: nothing for yt-dlp to download, but the
            # page dump has everything needed — let process + extract handle it.
            log(f"{tag} IMAGE POST {code} — no video in this post (yt-dlp exit={rc} is expected); "
                f"images will be fetched from the page dump")
        else:
            log(f"{tag} ⚠️  FAILED {code} — yt-dlp exit={rc}, info.json present? {'yes' if info_ok else 'NO'}")
            return False

    time.sleep(random.uniform(2, 6))
    return True


def main():
    codes = read_codes()
    if not LIST.exists() and _plan() is None:
        print(f"ERROR: links.txt not found at {LIST}")
        return 1
    if not codes:
        print(f"ERROR: no links found in {LIST}")
        return 1

    ROOT.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", encoding="utf-8")
    (ROOT / "links.txt").write_text("\n".join(codes) + "\n", encoding="utf-8")

    total = len(codes)
    failed = [code for i, code in enumerate(codes, 1) if not download_one(code, tag=f"[{i}/{total}]")]

    log(f"ALLDONE {datetime.now().astimezone().isoformat(timespec='seconds')}")
    print()
    if failed:
        print(f"⚠️  {len(failed)} link(s) FAILED (no real data fetched — do NOT trust these downstream):")
        for c in failed:
            print(f"   - {c}")
        print(f"   Check {LOG} for the yt-dlp error (private post, login wall, rate limit, or dead link).")
        print()
    print(f"Output saved in: {ROOT}")
    if not failed:
        return 0
    return 1 if len(failed) == total else 2  # 1 = everything failed, 2 = partial failure


if __name__ == "__main__":
    sys.exit(main())
