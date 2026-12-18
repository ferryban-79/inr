#!/usr/bin/env python3
"""MEGAcmd upload helper. One logged-in mega-cmd session / one account for everything.
If mega-put isn't installed (local runs) or MEGA_BASE is unset, upload is simply disabled
and the pipeline behaves exactly as before."""
import os
import shutil
import subprocess
import time

MEGA_BASE = os.environ.get("MEGA_BASE", "").strip().strip("/")


def enabled():
    return bool(MEGA_BASE) and shutil.which("mega-put") is not None


def _run(cmd, timeout):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def put(local_path, remote_dir, tries=3, timeout=3600):
    """Upload file(s) or a folder into remote_dir (created if missing). local_path may be a
    single path or a list of paths. True on success."""
    remote_dir = "/" + remote_dir.strip("/") + "/"
    paths = [str(x) for x in (local_path if isinstance(local_path, (list, tuple)) else [local_path])]
    for attempt in range(1, tries + 1):
        try:
            r = _run(["mega-put", "-c", *paths, remote_dir], timeout)
            if r.returncode == 0:
                return True
            print(f"  [mega] attempt {attempt}/{tries} rc={r.returncode}: {(r.stdout + r.stderr).strip()[:300]}")
        except Exception as e:
            print(f"  [mega] attempt {attempt}/{tries} exception: {e}")
        time.sleep(5 * attempt)
    return False


def remote_batch(batch_name):
    return f"{MEGA_BASE}/{batch_name}"


def mkdir_p(remote_dir, tries=3):
    """Create a remote folder chain (no error if it exists). Used by the 'prepare' job so
    parallel runners never race to create the same category folder (Mega allows two
    folders with the same name side by side, so a race would split a category in two)."""
    remote_dir = "/" + remote_dir.strip("/")
    for attempt in range(1, tries + 1):
        try:
            r = _run(["mega-mkdir", "-p", remote_dir], 300)
            if r.returncode == 0:
                return True
            print(f"  [mega] mkdir attempt {attempt}/{tries} rc={r.returncode}: {(r.stdout + r.stderr).strip()[:300]}")
        except Exception as e:
            print(f"  [mega] mkdir attempt {attempt}/{tries} exception: {e}")
        time.sleep(3 * attempt)
    return False


def cp(remote_src, remote_dst_dir, tries=3):
    """Server-side copy (no re-upload) of a remote folder into another remote folder."""
    src = "/" + remote_src.strip("/")
    dst = "/" + remote_dst_dir.strip("/") + "/"
    if not mkdir_p(remote_dst_dir):
        return False
    for attempt in range(1, tries + 1):
        try:
            r = _run(["mega-cp", src, dst], 600)
            if r.returncode == 0:
                return True
            print(f"  [mega] cp attempt {attempt}/{tries} rc={r.returncode}: {(r.stdout + r.stderr).strip()[:300]}")
        except Exception as e:
            print(f"  [mega] cp attempt {attempt}/{tries} exception: {e}")
        time.sleep(5 * attempt)
    return False


_MEDIA_EXT = {".mp4", ".m4a", ".webm", ".mkv", ".mov"}


def put_raw(local_dir, remote_dir):
    """Upload a post's raw material (yt-dlp info.json, page .dump, 06_RAW/, 01_METADATA/ ...)
    to remote_dir, skipping big media (the final video is uploaded with the post already).
    Loose files go flat into remote_dir, sub-folders keep their name. True if all went up."""
    from pathlib import Path
    d = Path(local_dir)
    if not d.is_dir():
        return True
    files = [p for p in sorted(d.iterdir()) if p.is_file() and p.suffix.lower() not in _MEDIA_EXT]
    dirs = [p for p in sorted(d.iterdir()) if p.is_dir() and any(p.rglob("*"))]
    ok = True
    if files:
        ok = put(files, remote_dir) and ok
    for sub in dirs:
        ok = put(sub, remote_dir) and ok
    return ok
