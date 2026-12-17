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
