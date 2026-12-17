#!/bin/bash
# Batch 2 downloader: @kuji.seoul saved posts (42 links)
set -u

# Use the folder this script is run from (works on Windows Git Bash, Linux, Mac)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/kuji_output"
LIST="$(dirname "${BASH_SOURCE[0]}")/links.txt"
LOG="$ROOT/download.log"
mkdir -p "$ROOT"
: > "$LOG"

if [ ! -f "$LIST" ]; then
  echo "ERROR: links.txt not found at $LIST"
  exit 1
fi
# Normalize links.txt (accepts full URLs or bare shortcodes) and save clean codes
sed -E 's#^https?://(www\.)?instagram\.com/(p|reel)/##; s#/.*##' "$LIST" | sed '/^$/d' > "$ROOT/links.txt"

i=0; total=$(grep -c . "$LIST")
FAILED_CODES=()
while IFS= read -r raw_line || [ -n "$raw_line" ]; do
  [ -z "$raw_line" ] && continue
  # Accept either a full URL (https://www.instagram.com/p/XXXX/) or a bare shortcode
  code=$(echo "$raw_line" | sed -E 's#^https?://(www\.)?instagram\.com/(p|reel)/##; s#/.*##')
  [ -z "$code" ] && continue
  i=$((i+1))
  dest="$ROOT/$code"
  mkdir -p "$dest"
  if ls "$dest/$code".mp4 >/dev/null 2>&1 || ls "$dest/$code".jpg >/dev/null 2>&1; then
    echo "[$i/$total] SKIP $code (exists)" | tee -a "$LOG"; continue
  fi
  echo "[$i/$total] START $code $(date -Is)" | tee -a "$LOG"
  (cd "$dest" && yt-dlp \
      --write-info-json --write-pages --write-comments --write-thumbnail \
      --no-playlist --retries 3 --fragment-retries 3 \
      -o "$dest/$code.%(ext)s" \
      "https://www.instagram.com/p/$code/" >> "$LOG" 2>&1)
  rc=$?
  echo "[$i/$total] END $code rc=$rc $(date -Is)" | tee -a "$LOG"
  if [ $rc -ne 0 ] || [ ! -f "$dest/$code.info.json" ]; then
    echo "[$i/$total] ⚠️  FAILED $code — yt-dlp exit=$rc, info.json present? $([ -f "$dest/$code.info.json" ] && echo yes || echo NO)" | tee -a "$LOG"
    FAILED_CODES+=("$code")
  fi
  sleep $((RANDOM % 4 + 2))
done < "$LIST"

# move stray dump files into their folders
for f in "$ROOT"/*.dump; do
  [ -e "$f" ] || continue
  base=$(basename "$f")
  code=${base%%_*}
  mkdir -p "$ROOT/$code/06_RAW"
  mv "$f" "$ROOT/$code/06_RAW/$base"
done
echo "ALLDONE $(date -Is)" | tee -a "$LOG"
echo ""
if [ ${#FAILED_CODES[@]} -gt 0 ]; then
  echo "⚠️  ${#FAILED_CODES[@]} link(s) FAILED (no real data fetched — do NOT proceed to process_batch.py for these):"
  printf '   - %s\n' "${FAILED_CODES[@]}"
  echo "   Check $LOG for the yt-dlp error (private post, login wall, rate limit, or dead link)."
  echo ""
fi
echo "Output saved in: $ROOT"
[ ${#FAILED_CODES[@]} -gt 0 ] && exit 1
exit 0
