#!/usr/bin/env python3
"""
Runs the extraction step using extract-fixed.py itself (not a separate parser).

extract-fixed.py already has a built-in branch that recognizes process_batch.py's
output format — a JSON list where each item has a "post" key (it prints
"Detected BATCH2_ALL_POSTS format..." when it sees this). So instead of duplicating
extraction logic, this script just:
  1. Confirms kuji_output/BATCH2_ALL_POSTS.json exists (i.e. process_batch.py ran).
  2. Drops a copy into ./datasets/ (the folder extract-fixed.py reads from).
  3. Runs extract-fixed.py itself, cross-platform, via the current Python interpreter.

Run order: download.py -> process_batch.py -> extract_step.py (this file).
merge_cdn_urls.py is a separate, optional step — run it by hand if/when you want
the flat all_posts_cdn.json; it is not part of this required chain.
"""
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
BATCH_JSON = SCRIPT_DIR / "kuji_output" / "BATCH2_ALL_POSTS.json"
DATASETS_DIR = SCRIPT_DIR / "datasets"


def main() -> int:
    if not BATCH_JSON.exists():
        print(f"ERROR: {BATCH_JSON} not found.")
        print("Run process_batch.py first (or run_pipeline.py, which does this in order).")
        return 1

    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BATCH_JSON, DATASETS_DIR / BATCH_JSON.name)

    proc = subprocess.run([sys.executable, str(SCRIPT_DIR / "extract-fixed.py")], cwd=SCRIPT_DIR)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
