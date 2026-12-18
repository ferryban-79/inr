import glob, json, os

rows = []
for f in sorted(glob.glob("**/NodeReport_*.json", recursive=True)):
    try:
        rows.append(json.load(open(f, encoding="utf-8")))
    except Exception as e:
        print(f"bad report {f}: {e}")
rows.sort(key=lambda r: r.get("node", 0))


def n(v):
    return len(v) if isinstance(v, list) else (v or 0)


lines = ["## IG pipeline summary", "",
         "| Node | Status | Links | OK | Download failed | Upload failed | Files |",
         "|---|---|---|---|---|---|---|"]
for r in rows:
    lines.append(f"| {r.get('node')} | {r.get('status')} | {r.get('links_assigned')} | {r.get('links_ok')} | "
                 f"{n(r.get('links_download_failed'))} | {n(r.get('upload_failed'))} | {r.get('files_count')} |")

# ---- per-category (collections mode)
cat_tot = {}
for r in rows:
    for cat, v in (r.get("by_category") or {}).items():
        if cat == "-":
            continue
        t = cat_tot.setdefault(cat, {"assigned": 0, "ok": 0, "download_failed": 0, "upload_failed": 0})
        for k in t:
            t[k] += int(v.get(k, 0))
if cat_tot:
    lines += ["", "## By collection", "",
              "| Collection | Links | OK | Download failed | Upload failed |", "|---|---|---|---|---|"]
    for cat, t in sorted(cat_tot.items(), key=lambda kv: kv[0].lower()):
        flag = "" if not (t["download_failed"] or t["upload_failed"]) else " ⚠️"
        lines.append(f"| {cat}{flag} | {t['assigned']} | {t['ok']} | {t['download_failed']} | {t['upload_failed']} |")

# ---- failed links -> collections/<category>/links.txt, ready to drop back in as input for a re-run
failed = {}
for r in rows:
    for item in r.get("failed_links") or []:
        failed.setdefault(item.get("category") or "-", []).append(item.get("code"))
if failed:
    root = "failed_links_out"
    lines += ["", f"## {sum(len(v) for v in failed.values())} link(s) failed to download",
              "Artifact `failed-links` has them as `collections/<category>/links.txt` (retry input)."]
    for cat, codes in failed.items():
        d = root if cat == "-" else os.path.join(root, "collections", cat)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "links.txt"), "w", encoding="utf-8").write("\n".join(sorted(set(codes))) + "\n")

out = "\n".join(lines)
print(out)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(out + "\n")
