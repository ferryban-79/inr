#!/bin/bash
# Rebuild everything: redownload media -> process -> transcribe -> zip
set -u
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== STEP 1: redownload (skips existing) ==="
bash download_all.sh

echo "=== STEP 2: gated/oembed re-save (posts Instagram blocked) ==="
mkdir -p kuji_output
for code in DbyBuw5RAKX DcBP_gRAZKa DcXMJP1pfHa DcTygltOqIuj; do
  mkdir -p "kuji_output/$code"
  curl -s -A "Mozilla/5.0 Chrome/131" "https://www.instagram.com/api/v1/oembed/?url=https://www.instagram.com/p/$code/" > "kuji_output/$code/${code}_oembed_gating.json"
done

echo "=== STEP 3: process ==="
python3 process_batch.py

echo "=== STEP 4: transcribe ==="
python3 transcribe_all.py

echo "=== STEP 5: zip output ==="
rm -f KUJI_BATCH2_COMPLETE.zip
cd kuji_output && zip -q -r -1 ../KUJI_BATCH2_COMPLETE.zip . -x "*.zip" -x "download.log" && cd ..

echo "=== REBUILD DONE ==="
ls -la KUJI_BATCH2_COMPLETE.zip
