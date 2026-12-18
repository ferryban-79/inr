#!/usr/bin/env python3
"""
Collection-aware link loading for the IG pipeline.

INPUT LAYOUT (what get_links_collections.js / the console scraper ZIP produce):

    collections/<Name>__<id>/links.txt      one folder per Instagram collection
    collections/<Name>__<id>/new_links.txt  (only used if links.txt is missing)
    collections/_Uncategorized/links.txt    saved posts that are in no collection
    collections/<Name>.txt                  flat form also works (file name = category)

If a `collections/` folder with at least one links file exists, those files define the
categories.  The root links.txt is then ignored (it is normally just the union of all of
them) unless INCLUDE_ROOT_LINKS=1, in which case links that are in no collection file go
to "_Uncategorized".  With no collections/ folder the pipeline behaves exactly as before
(plain links.txt, no categories).

A post that is saved in several collections is downloaded ONCE.  Its "primary" category
is the smallest collection it belongs to (specific beats generic; "_Uncategorized" always
loses); it is uploaded there.  All memberships go to _Index/collections_index.json, and
MULTI_CAT=copy additionally server-side copies it (mega-cp) into the other collections.

ENV FILTERS (comma separated, case-insensitive, match clean name or raw folder name):
    ONLY_COLLECTIONS=Cinema,Tech       run just these
    EXCLUDE_COLLECTIONS=😂,Islam       run everything except these

CLI:
    python ig_collections.py plan            -> JSON summary
    python ig_collections.py count           -> number of unique links that will run
    python ig_collections.py names           -> category names, one per line
    python ig_collections.py mega-mkdirs <remote_batch_dir>
                                              pre-create category folders on Mega
"""
import json
import os
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
COLLECTIONS_DIR_NAME = "collections"
UNCATEGORIZED = "_Uncategorized"

CODE_RE = re.compile(
    r"^https?://(?:www\.)?instagram\.com/(?:[^/?#]+/)?(?:p|reel|reels|tv)/([^/?#]+)", re.I)
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_ID_SUFFIX = re.compile(r"__(\d{5,})$")
_SKIP_STEMS = {"readme", "summary", "state", "collections_index"}


def to_shortcode(raw):
    raw = raw.strip()
    m = CODE_RE.match(raw)
    return m.group(1) if m else raw


def clean_name(raw):
    """Folder-name-safe category name: drops the trailing __<id>, replaces characters that
    Mega/Windows dislike, trims dots/spaces.  Emoji are kept.  Never returns ''."""
    name = _ID_SUFFIX.sub("", raw.strip())
    name = _BAD_CHARS.sub("_", name).strip(" .")
    return name or "collection"


def _read_links(path):
    out = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip().lstrip("\ufeff")
        if line and not line.startswith("#"):
            out.append(to_shortcode(line))
    return out


def _csv_env(name):
    return {x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()}


def discover_files(base):
    """[(raw_name, path)] of every collection links file under <base>/collections."""
    root = Path(base) / COLLECTIONS_DIR_NAME
    found = []
    if not root.is_dir():
        return found
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.is_dir():
            for fname in ("links.txt", "new_links.txt"):
                if (entry / fname).is_file():
                    found.append((entry.name, entry / fname))
                    break
        elif entry.suffix.lower() == ".txt" and entry.stem.lower() not in _SKIP_STEMS:
            found.append((entry.stem, entry))
    return found


def load_plan(base=SCRIPT_DIR):
    """Returns None when there is no collections/ input (legacy mode), else:
       {"codes": [ordered unique codes], "cats": {code: [categories, primary first]},
        "sizes": {category: total links}, "primary_counts": {category: n},
        "folders": {category: raw name}}"""
    files = discover_files(base)
    if not files:
        return None

    only, exclude = _csv_env("ONLY_COLLECTIONS"), _csv_env("EXCLUDE_COLLECTIONS")
    members = {}          # category -> ordered unique codes
    raw_of = {}
    taken = set()         # lower-cased clean names already used
    for raw, path in files:
        cname = clean_name(raw)
        if cname.lower() in taken:      # two collections with the same name -> keep both
            m = _ID_SUFFIX.search(raw.strip())
            cname = f"{cname}__{m.group(1)}" if m else f"{cname}__dup{len(taken)}"
        taken.add(cname.lower())
        keys = {raw.lower(), cname.lower(), clean_name(raw).lower()}
        if only and not (keys & only):
            continue
        if exclude and (keys & exclude):
            continue
        seen, lst = set(), []
        for c in _read_links(path):
            if c not in seen:
                seen.add(c)
                lst.append(c)
        members[cname] = lst
        raw_of[cname] = raw

    if os.environ.get("INCLUDE_ROOT_LINKS", "").strip() in ("1", "true", "yes"):
        root_links = Path(base) / "links.txt"
        if root_links.is_file() and not only:
            known = {c for lst in members.values() for c in lst}
            extra = [c for c in dict.fromkeys(_read_links(root_links)) if c not in known]
            if extra:
                members.setdefault(UNCATEGORIZED, [])
                members[UNCATEGORIZED] = list(dict.fromkeys(members[UNCATEGORIZED] + extra))
                raw_of.setdefault(UNCATEGORIZED, UNCATEGORIZED)

    sizes = {c: len(v) for c, v in members.items()}

    def prio(cat):   # specific (small) collections first; uncategorized last
        return (cat.lower() == UNCATEGORIZED.lower(), sizes[cat], cat.lower())

    cats = {}
    order = sorted(members, key=prio)
    for cat in order:
        for code in members[cat]:
            cats.setdefault(code, []).append(cat)
    # ordered unique codes: grouped by primary category so chunks stay balanced
    codes = []
    for cat in order:
        for code in members[cat]:
            if cats[code][0] == cat:
                codes.append(code)
    primary_counts = {}
    for code in codes:
        primary_counts[cats[code][0]] = primary_counts.get(cats[code][0], 0) + 1
    return {"codes": codes, "cats": cats, "sizes": sizes,
            "primary_counts": primary_counts, "folders": raw_of}


def write_index(plan, out_path):
    Path(out_path).write_text(json.dumps(
        {"codes_total": len(plan["codes"]), "collection_sizes": plan["sizes"],
         "primary_counts": plan["primary_counts"], "posts": plan["cats"]},
        ensure_ascii=False, indent=1), encoding="utf-8")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "plan"
    plan = load_plan()
    if cmd == "plan":
        if plan is None:
            print(json.dumps({"mode": "plain links.txt", "categories": 0}))
            return 0
        print(json.dumps({"mode": "collections", "unique_links": len(plan["codes"]),
                          "categories": len(plan["sizes"]),
                          "primary_counts": plan["primary_counts"]}, ensure_ascii=False, indent=1))
        return 0 if plan["codes"] else 1
    if cmd == "count":      # unique links that will run (collections mode or plain links.txt)
        if plan is not None:
            print(len(plan["codes"]))
        else:
            lt = SCRIPT_DIR / "links.txt"
            print(len({to_shortcode(l) for l in lt.read_text(encoding="utf-8").splitlines() if l.strip()}) if lt.exists() else 0)
        return 0
    if cmd == "names":
        for c in (plan["sizes"] if plan else []):
            print(c)
        return 0
    if cmd == "mega-mkdirs":
        import mega_upload as mu
        if len(argv) < 3:
            print("usage: ig_collections.py mega-mkdirs <remote_batch_dir>")
            return 2
        if plan is None:
            print("no collections/ input: nothing to pre-create")
            return 0
        bad = 0
        for d in [f"{argv[2].strip('/')}/{c}" for c in plan["sizes"]] + [f"{argv[2].strip('/')}/_Index"]:
            if not mu.mkdir_p(d):
                print(f"  [mega] FAILED to create /{d}")
                bad += 1
        print(f"pre-created {len(plan['sizes']) + 1 - bad} folder(s) on Mega")
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
