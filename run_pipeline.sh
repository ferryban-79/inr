#!/bin/bash
# One command = whole pipeline: download_all.sh -> process_batch.py -> merge_cdn_urls.py
# Stops immediately and tells you exactly which step + which link failed,
# instead of silently producing empty/null output 3 steps later.
set -u
cd "$(dirname "${BASH_SOURCE[0]}")"

echo "════════════════════════════════════════"
echo " STEP 1/3: download_all.sh (yt-dlp fetch)"
echo "════════════════════════════════════════"
bash download_all.sh
rc=$?
if [ $rc -ne 0 ]; then
  echo ""
  echo "❌ STOPPED after step 1 — one or more links failed to download."
  echo "   Fix/re-check links.txt or the failed shortcode(s) above, then re-run this script."
  exit 1
fi

echo ""
echo "════════════════════════════════════════"
echo " STEP 2/3: process_batch.py (build metadata)"
echo "════════════════════════════════════════"
python3 process_batch.py
rc=$?
if [ $rc -ne 0 ]; then
  echo ""
  echo "❌ STOPPED after step 2 — process_batch.py crashed. See error above."
  exit 1
fi
# process_batch.py catches per-post errors internally (doesn't crash), so also
# check BATCH2_ALL_POSTS.json for any {"error": ...} entries and warn loudly.
python3 - <<'PYEOF'
import json, sys
from pathlib import Path
f = Path("kuji_output/BATCH2_ALL_POSTS.json")
if f.exists():
    data = json.loads(f.read_text())
    failed = [d for d in data if d.get("error")]
    if failed:
        print("\n⚠️  These shortcodes FAILED in step 2 (no raw data was ever fetched for them):")
        for d in failed:
            print(f"   - {d.get('shortcode')}: {d.get('error')}")
        print("   Their CDN URL will be missing in step 3 — this is expected, re-run step 1 for them.\n")
PYEOF

echo ""
echo "════════════════════════════════════════"
echo " STEP 3/3: merge_cdn_urls.py (final CDN json)"
echo "════════════════════════════════════════"
python3 merge_cdn_urls.py

echo ""
echo "✅ Pipeline finished. Check the warnings above (if any) before trusting all_posts_cdn.json."
