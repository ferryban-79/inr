import glob, json, os
rows = []
for f in sorted(glob.glob("**/NodeReport_*.json", recursive=True), key=lambda p: p):
    try:
        rows.append(json.load(open(f, encoding="utf-8")))
    except Exception as e:
        print(f"bad report {f}: {e}")
rows.sort(key=lambda r: r.get("node", 0))
lines = ["## IG pipeline summary", "", "| Node | Status | Links | OK | Download failed | Upload failed | Files |", "|---|---|---|---|---|---|---|"]
for r in rows:
    lines.append(f"| {r.get('node')} | {r.get('status')} | {r.get('links_assigned')} | {r.get('links_ok')} | "
                 f"{len(r.get('links_download_failed') or []) if isinstance(r.get('links_download_failed'), list) else r.get('links_download_failed')} | "
                 f"{len(r.get('upload_failed') or [])} | {r.get('files_count')} |")
out = "\n".join(lines)
print(out)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(out + "\n")
