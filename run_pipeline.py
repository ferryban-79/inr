#!/usr/bin/env python3
"""
One command, whole pipeline, works the same on Windows/Linux/Mac:
    python run_pipeline.py
    python run_pipeline.py --workers 8      (default is 4)
    python run_pipeline.py --workers 1      (old fully-sequential behavior)

Downloads happen in parallel across N worker threads (default 4) — that's the slow,
network-bound part, so parallelizing it is the real speedup. As soon as any one
link finishes downloading, it's immediately parsed (process_batch) and extracted
(extract-fixed.py) — but that part is serialized behind a lock, on purpose: all
links share one BATCH2_ALL_POSTS.json and one output Batch--.../ folder, and
extract-fixed.py isn't safe to run twice at once against the same files.

A failed download just skips that one link (logged) and moves on — it never blocks
the rest of the batch.

merge_cdn_urls.py is NOT run here on purpose — it's a separate, optional step you
run by hand afterwards if you want the flat all_posts_cdn.json:
    python merge_cdn_urls.py
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import download as dl          # noqa: E402
import mega_upload as mu       # noqa: E402
import process_batch as pb     # noqa: E402

DATASETS_DIR = SCRIPT_DIR / "datasets"
BATCH_JSON = pb.ROOT / "BATCH2_ALL_POSTS.json"

# Everything after download touches shared files (the one growing BATCH2_ALL_POSTS.json
# and the one shared output Batch--.../ folder) — this lock makes sure only one link's
# process+extract runs at a time, even though up to N downloads run concurrently.
_process_lock = threading.Lock()


def run_extractor(batch_folder_name):
    """Copy the (growing) BATCH2_ALL_POSTS.json into datasets/ and run extract-fixed.py.
    We pin EXTRACT_BATCH_FOLDER to the SAME folder name for every link in this run —
    without that, extract-fixed.py would pick a new timestamped output folder on every
    single invocation and re-copy every already-done post's media into it again."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BATCH_JSON, DATASETS_DIR / BATCH_JSON.name)
    env = dict(os.environ, EXTRACT_BATCH_FOLDER=batch_folder_name)
    subprocess.run([sys.executable, str(SCRIPT_DIR / "extract-fixed.py")], cwd=SCRIPT_DIR, env=env)


def process_and_extract(code, batch_folder_name, all_details_ref):
    """Runs process_batch + extract-fixed.py for one link. Must be called with
    _process_lock held by the caller."""
    print(f"-- process_batch (parse the raw dump) [{code}] --")
    try:
        detail = pb.process_one(code)
    except Exception as e:
        print(f"  FAIL {code} {e}")
        detail = {"shortcode": code, "error": str(e)}
    all_details_ref[:] = [d for d in all_details_ref if d.get("shortcode") != code] + [detail]
    pb.jdump(BATCH_JSON, all_details_ref)

    print(f"-- extract-fixed.py (final files) [{code}] --")
    run_extractor(batch_folder_name)


def _snapshot(batch_folder_name):
    """{relative path: (size, mtime_ns)} for every file under the batch folder.
    extract-fixed.py writes ALL posts of a run into ONE shared EXTRACTED_<json-name>/ folder,
    so 'which top-level folder is new' can't tell links apart — we diff individual files."""
    base = SCRIPT_DIR / batch_folder_name
    out = {}
    if base.exists():
        for p in base.rglob("*"):
            if p.is_file():
                st = p.stat()
                out[p.relative_to(base).as_posix()] = (st.st_size, st.st_mtime_ns)
    return out


def finish(batch_folder_name, chunk, total, ok, failed, uploaded, upload_failed):
    """Upload this chunk's shared report files + logs, and write NodeReport_<chunk>.json."""
    base = SCRIPT_DIR / batch_folder_name
    rep_remote = f"{mu.remote_batch(batch_folder_name)}/_Reports/chunk_{chunk}"
    if mu.enabled():
        extras = [p for p in (base.glob("*") if base.exists() else []) if p.is_file()]
        extras += [p for p in (pb.ROOT / "download.log", BATCH_JSON) if p.exists()]
        for p in extras:
            mu.put(p, rep_remote)
    files_count = sum(1 for p in base.rglob("*") if p.is_file()) if base.exists() else 0
    status = "ok" if not failed and not upload_failed else ("partial" if ok else "failed")
    (SCRIPT_DIR / f"NodeReport_{chunk}.json").write_text(json.dumps({
        "timestamp": datetime.now().isoformat(timespec="seconds"), "node": chunk,
        "batch_folder": batch_folder_name, "links_assigned": total, "links_ok": ok,
        "links_download_failed": failed, "uploaded_posts": len(uploaded),
        "upload_failed": upload_failed, "status": status, "files_count": files_count,
        "mega_upload": mu.enabled()}, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4, help="parallel download workers (default: 4)")
    args = ap.parse_args()

    codes = dl.read_codes()
    if not codes:
        print(f"ERROR: no links found in {dl.LIST}")
        return 1

    pb.ROOT.mkdir(parents=True, exist_ok=True)
    all_details = json.loads(BATCH_JSON.read_text(encoding="utf-8")) if BATCH_JSON.exists() else []

    # Reuse the SAME output folder across separate runs (e.g. after a Ctrl+C and
    # re-run) — without this, resuming would pick a fresh timestamped folder and
    # extract-fixed.py's "already done, skip" check would never fire, so it would
    # re-copy every already-finished link's media all over again.
    folder_marker = pb.ROOT / "CURRENT_BATCH_FOLDER.txt"
    env_batch = os.environ.get("BATCH_FOLDER_NAME", "").strip()   # set by the GitHub workflow
    chunk = int(os.environ.get("CHUNK_INDEX", "0") or 0)
    if env_batch:
        batch_folder_name = env_batch
    elif folder_marker.exists():
        batch_folder_name = folder_marker.read_text(encoding="utf-8").strip()
    else:
        batch_folder_name = "Batch--" + datetime.now().strftime("%Y-%m-%d-%A_%I-%M-%S-%p")
        folder_marker.write_text(batch_folder_name, encoding="utf-8")
    print(f"Output folder for this run: {batch_folder_name}"
          + ("  (resuming previous run)" if (SCRIPT_DIR / batch_folder_name).exists() else ""))

    total = len(codes)
    ok_count = fail_count = 0
    uploaded, upload_failed = [], []
    uploaded_files, pending_uploads = set(), {}
    print(f"Chunk {chunk}/{os.environ.get('TOTAL_CHUNKS', '1')}: {total} link(s); "
          f"Mega upload {'ON -> /' + mu.remote_batch(batch_folder_name) if mu.enabled() else 'OFF'}")
    print(f"Downloading with {args.workers} parallel worker(s)...")

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(dl.download_one, code, f"[{i}/{total}]"): code
                   for i, code in enumerate(codes, 1)}
        for future in as_completed(futures):
            code = futures[future]
            try:
                ok = future.result()
            except Exception as e:
                print(f"⚠️  {code} download raised an exception: {e}")
                ok = False

            if not ok:
                print(f"⚠️  {code} failed to download — skipping process/extract for it, moving on.")
                fail_count += 1
                continue

            # Serialize everything past this point — shared JSON + shared output folder.
            with _process_lock:
                print(f"\n{'=' * 44}\n {code}\n{'=' * 44}")
                before = _snapshot(batch_folder_name)
                process_and_extract(code, batch_folder_name, all_details)
                after = _snapshot(batch_folder_name)
                new_files = sorted(k for k, v in after.items()
                                   if before.get(k) != v and "/" in k)   # per-post files (not root reports)
            ok_count += 1
            # Upload THIS link's files to Mega right away (fetch -> extract -> upload).
            # Remote layout: /<base>/<batch>/<shortcode>/<files>
            if mu.enabled():
                if not new_files:
                    print(f"  [mega] {code}: no new files to upload")
                elif mu.put([SCRIPT_DIR / batch_folder_name / k for k in new_files],
                            f"{mu.remote_batch(batch_folder_name)}/{code}"):
                    uploaded.append(code)
                    uploaded_files.update(new_files)
                    print(f"  [mega] uploaded {len(new_files)} file(s) for {code}")
                else:
                    upload_failed.append(code)
                    pending_uploads[code] = new_files
                    print(f"  [mega] ❌ upload FAILED {code} ({len(new_files)} files) — will retry at the end")

    # Retry any link whose upload failed, then reconcile: upload every per-post file that never went up.
    if mu.enabled():
        for code, files in list(pending_uploads.items()):
            if mu.put([SCRIPT_DIR / batch_folder_name / k for k in files],
                      f"{mu.remote_batch(batch_folder_name)}/{code}"):
                upload_failed.remove(code); uploaded.append(code); uploaded_files.update(files)
                print(f"  [mega] retry OK {code}")
        left = sorted(k for k in _snapshot(batch_folder_name) if "/" in k and k not in uploaded_files)
        if left:
            print(f"  [mega] {len(left)} file(s) never uploaded — sending to _leftover/chunk_{chunk}")
            if mu.put([SCRIPT_DIR / batch_folder_name / k for k in left],
                      f"{mu.remote_batch(batch_folder_name)}/_leftover/chunk_{chunk}"):
                uploaded_files.update(left)
            else:
                upload_failed.append("_leftover")

    finish(batch_folder_name, chunk, total, ok_count, fail_count, uploaded, upload_failed)
    print(f"\n✅ Pipeline finished — {ok_count}/{total} links fully processed"
          + (f", {fail_count} failed to download" if fail_count else "") + ".")
    print("(Optional: run `python merge_cdn_urls.py` for the flat CDN-links json.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
