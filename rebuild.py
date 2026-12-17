#!/usr/bin/env python3
"""
Rebuild everything, cross-platform (Windows/Linux/Mac):
    python rebuild.py
    python rebuild.py --workers 8
    python rebuild.py --transcribe        (also run transcribe_all.py — off by default, slow)
    python rebuild.py --fresh             (start a NEW output folder instead of resuming)

Runs run_pipeline.py (parallel downloads, resumable — safe to re-run after a
Ctrl+C or crash, it picks up where it left off) and then zips the CURRENT
Batch--.../ output folder (the actual final, named files) — not kuji_output,
which only holds raw fetch data and metadata, no final media anymore.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import process_batch as pb  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--transcribe", action="store_true", help="also run transcribe_all.py")
    ap.add_argument("--fresh", action="store_true", help="start a new output folder instead of resuming")
    args = ap.parse_args()

    folder_marker = pb.ROOT / "CURRENT_BATCH_FOLDER.txt"
    if args.fresh and folder_marker.exists():
        folder_marker.unlink()

    print("=== STEP 1: download + process + extract (parallel, resumable) ===")
    rc = subprocess.run([sys.executable, str(SCRIPT_DIR / "run_pipeline.py"),
                          "--workers", str(args.workers)], cwd=SCRIPT_DIR).returncode
    if rc != 0:
        print("run_pipeline.py failed — stopping before zip.")
        return rc

    if args.transcribe:
        print("=== STEP 2: transcribe ===")
        subprocess.run([sys.executable, str(SCRIPT_DIR / "transcribe_all.py")], cwd=SCRIPT_DIR)

    if not folder_marker.exists():
        print("No output folder recorded — nothing to zip.")
        return 1
    batch_folder = SCRIPT_DIR / folder_marker.read_text(encoding="utf-8").strip()
    if not batch_folder.exists():
        print(f"Expected output folder not found: {batch_folder}")
        return 1

    print(f"=== STEP {'3' if args.transcribe else '2'}: zip output ({batch_folder.name}) ===")
    zip_path = SCRIPT_DIR / f"{batch_folder.name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    shutil.make_archive(str(zip_path.with_suffix("")), "zip", root_dir=batch_folder)

    print("=== REBUILD DONE ===")
    print(zip_path, "-", zip_path.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
