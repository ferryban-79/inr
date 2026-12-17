#!/usr/bin/env python3
"""Parses the raw yt-dlp/Instagram dump into structured JSON (order + sort only).
No media downloading, extraction, or naming happens here — that is entirely
extract-fixed.py's job (via extract_step.py)."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent / "kuji_output"
ROOT.mkdir(parents=True, exist_ok=True)


def utc(ts):
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return str(ts)


def jdump(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


# NOTE: no download()/ff()/probe() helpers here anymore — this file does not fetch or
# process any media file at all. It ONLY parses the raw yt-dlp dump/info.json into
# structured JSON. All actual video/image/avatar production happens exactly once,
# in extract-fixed.py.


def find_media(obj, shortcode):
    """Find media dict + xig wrapper within big page JSON."""
    hits = []

    def walk(o):
        if isinstance(o, dict):
            if o.get("code") == shortcode and ("video_versions" in o or "like_count" in o or "image_versions2" in o):
                hits.append(o)
            if o.get("code") == shortcode and "comments_connection" in o:
                hits.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(obj)
    media = xig = None
    for h in hits:
        if "comments_connection" in h and "if_not_gated_logged_out" in h:
            xig = h
        if "video_versions" in h or "image_versions2" in h:
            media = h
    return media, xig


def extract_from_dump(dump_path: Path, shortcode: str):
    html = dump_path.read_text(encoding="utf-8", errors="replace")
    scripts = re.findall(r'<script type="application/json"[^>]*>(.*?)</script>', html, re.S)
    media = xig = dialog = None
    for s in scripts:
        if shortcode not in s and "xig_polaris" not in s and "xig_logged_out" not in s:
            continue
        try:
            data = json.loads(s)
        except Exception:
            continue
        m, x = find_media(data, shortcode)
        if m and not media:
            media = m
        if x and not xig:
            xig = x

        def hunt_dialog(o):
            nonlocal dialog
            if dialog:
                return
            if isinstance(o, dict):
                if "xig_logged_out_dynamic_dialog_info" in o:
                    dialog = o["xig_logged_out_dynamic_dialog_info"]
                    return
                for v in o.values():
                    hunt_dialog(v)
            elif isinstance(o, list):
                for v in o:
                    hunt_dialog(v)

        hunt_dialog(data)
    return media, xig, dialog, html


def num(v):
    try:
        return int(v)
    except Exception:
        return None


def caption_of(media, info):
    cap = media.get("caption") if isinstance(media, dict) else None
    if isinstance(cap, dict):
        return cap.get("text")
    return cap or info.get("description")


def process_one(code: str) -> dict:
    folder = ROOT / code
    raw_dir = folder / "06_RAW"
    meta_dir = folder / "01_METADATA"
    for d in (raw_dir, meta_dir):
        d.mkdir(parents=True, exist_ok=True)

    info_src = folder / f"{code}.info.json"
    already_processed_info = meta_dir / "yt_dlp_original.info.json"
    has_dump = (any(folder.glob(f"{code}_*.dump")) or (folder / "https_-_www.instagram.com_.dump").exists()
                or any(raw_dir.glob(f"{code}_*.dump")) or (raw_dir / "https_-_www.instagram.com_.dump").exists())
    has_gating = (folder / f"{code}_oembed_gating.json").exists() or (raw_dir / "oembed_gating.json").exists()
    if not info_src.exists() and not already_processed_info.exists() and not has_dump and not has_gating:
        raise RuntimeError(
            f"NO RAW DATA for {code} — yt-dlp/download step never produced any file in {folder}. "
            f"This shortcode was NOT actually fetched (check download.log). Re-run download.py for it "
            f"before trusting anything downstream."
        )
    if info_src.exists():
        info = json.loads(info_src.read_text(encoding="utf-8"))
    elif already_processed_info.exists():
        # Re-running on an already-processed link (resume after interruption) — the
        # original .info.json was already moved+renamed here on the first pass.
        info = json.loads(already_processed_info.read_text(encoding="utf-8"))
    else:
        info = {}

    # move dumps into raw dir & find the page dump
    for p in folder.glob(f"{code}_*.dump"):
        shutil.move(str(p), raw_dir / p.name)
    hp = folder / "https_-_www.instagram.com_.dump"
    if hp.exists():
        shutil.move(str(hp), raw_dir / hp.name)
    info_left = folder / f"{code}.info.json"
    # page dump = the /p/<code>/ webpage, NOT the ruling API dump
    dump = next((p for p in raw_dir.glob("*.dump") if f"_p_{code}.dump" in p.name), None) or \
        next((p for p in raw_dir.glob("*.dump") if ".instagram.com" in p.name
              and "api_v1" not in p.name and "graphql" not in p.name.lower()), None)
    ruling = next(raw_dir.glob(f"{code}_*ruling*"), None)

    media = xig = dialog = html = None
    gating = None
    gfile = folder / f"{code}_oembed_gating.json"
    if gfile.exists():
        try:
            gating = json.loads(gfile.read_text(encoding="utf-8"))
        except Exception:
            pass
    if dump and dump.exists():
        media, xig, dialog, html = extract_from_dump(dump, code)
        shutil.copy2(dump, raw_dir / "instagram_webpage.html")
    if gating:
        shutil.copy2(gfile, raw_dir / "oembed_gating.json")

    if media:
        slim = {k: v for k, v in media.items() if k != "video_dash_manifest"}
        jdump(meta_dir / "instagram_media_object.json", slim)
        if media.get("video_dash_manifest"):
            (meta_dir / "dash.mpd.xml").write_text(media["video_dash_manifest"], encoding="utf-8")
    if xig:
        jdump(meta_dir / "xig_polaris_media.json", {
            **{k: v for k, v in xig.items() if k != "if_not_gated_logged_out"},
            "if_not_gated_logged_out": "see instagram_media_object.json"})
    if dialog:
        jdump(meta_dir / "xig_logged_out_dynamic_dialog_info.json", dialog)
    if ruling and ruling.exists():
        try:
            jdump(meta_dir / "content_ruling.json", json.loads(ruling.read_text(encoding="utf-8")))
        except Exception:
            shutil.copy2(ruling, meta_dir / "content_ruling.txt")

    jdump(meta_dir / "yt_dlp.json", info)
    if info_left.exists():
        try:
            (meta_dir / "yt_dlp_original.info.json").write_bytes(info_left.read_bytes())
            info_left.unlink()
        except Exception:
            pass

    # comments
    comments_conn = (xig or {}).get("comments_connection") or {}
    comments = []
    for e in comments_conn.get("edges") or []:
        n = e.get("node") or {}
        cu = n.get("user") or {}
        comments.append({
            "comment_pk": n.get("pk"), "comment_id": n.get("id"), "typename": n.get("__typename"),
            "text": n.get("text"), "created_at_unix": n.get("created_at"),
            "created_at_utc": utc(n.get("created_at")),
            "like_count": n.get("comment_like_count"), "child_comment_count": n.get("child_comment_count"),
            "parent_comment_id": n.get("parent_comment_id"),
            "user": {"pk": cu.get("pk"), "id": cu.get("id"), "username": cu.get("username"),
                     "is_verified": cu.get("is_verified"), "profile_pic_url": cu.get("profile_pic_url")}})
    if not comments:
        for c in info.get("comments") or []:
            comments.append({
                "comment_pk": c.get("id"), "text": c.get("text"),
                "created_at_unix": c.get("timestamp"), "created_at_utc": utc(c.get("timestamp")),
                "like_count": c.get("like_count"),
                "user": {"pk": c.get("author_id"), "username": c.get("author")}})
    jdump(meta_dir / "comments.json", {
        "comment_count_reported": (media or {}).get("comment_count") or info.get("comment_count"),
        "extracted": len(comments),
        "page_info": comments_conn.get("page_info"),
        "comments": comments})

    user = (media or {}).get("user") or {}
    user_clean = {k: v for k, v in user.items() if k != "polaris_ordered_timeline_connection"}
    jdump(meta_dir / "user.json", user_clean or {
        "username": info.get("channel") or info.get("uploader"),
        "full_name": info.get("uploader"), "pk": info.get("uploader_id")})

    # ---- NO media downloading/extraction/naming here at all — that is entirely
    # extract-fixed.py's job now. This function only parses the raw dump/info.json
    # into structured fields and points at the ORIGINAL yt-dlp file by path; every
    # actual file (video, thumbnail, avatar, carousel images/video) gets produced
    # exactly once, by extract-fixed.py, with its own naming. ----
    mp4_src = next((folder / f"{code}.{x}" for x in ("mp4", "webm", "mkv") if (folder / f"{code}.{x}").exists()), None)
    jpg_src = next((folder / f"{code}.{x}" for x in ("jpg", "jpeg", "webp") if (folder / f"{code}.{x}").exists()), None)
    duration = info.get("duration")

    # carousel children (mixed image/video albums) — just record the URLs/info here;
    # extract-fixed.py's own carousel handling (if any) is responsible for fetching them.
    carousel_info = []
    for ci, child in enumerate((media or {}).get("carousel_media") or [], 1):
        c_uid = child.get("id") or f"c{ci}"
        entry = {"index": ci, "id": c_uid, "media_type": child.get("media_type"), "direct_urls": child.get("direct_urls")}
        ccc = ((child.get("image_versions2") or {}).get("candidates") or [])
        if ccc:
            entry["image_url"] = ccc[0].get("url")
        vv = child.get("video_versions") or []
        if vv:
            entry["video_url"] = vv[0].get("url")
        carousel_info.append(entry)


    cap = caption_of(media or {}, info)
    if gating and not media:
        details = {
            "source_url": f"https://www.instagram.com/p/{code}/",
            "shortcode": code,
            "metrics": {"like_count": None, "comment_count": None, "comments_extracted": 0,
                        "view_count": None, "play_count": None, "_note": "post gated/unavailable to logged-out viewers"},
            "post": {"gating": gating,
                     "gating_title": gating.get("title") or gating.get("message"),
                     "media_igid": gating.get("media_igid"),
                     "unavailable_reason": gating.get("description") or gating.get("message")},
            "account": {"username": info.get("channel") or info.get("uploader")},
            "comments_preview": [],
            "files": sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()),
        }
        jdump(meta_dir / "COMPLETE_POST_DETAILS.json", details)
        return details

    details = {
        "source_url": f"https://www.instagram.com/p/{code}/",
        "shortcode": code,
        "metrics": {
            "like_count": (media or {}).get("like_count") or info.get("like_count"),
            "comment_count": (media or {}).get("comment_count") or info.get("comment_count"),
            "comments_extracted": len(comments),
            "view_count": None, "play_count": None,
            "like_and_view_counts_disabled": (media or {}).get("like_and_view_counts_disabled"),
            "_note": "view/play/share/save counts not present in logged-out raw API",
        },
        "post": {
            "__typename": (media or {}).get("__typename"),
            "pk": (media or {}).get("pk"), "id": (media or {}).get("id"), "code": code,
            # Mirrored from "metrics" above: extract-fixed.py's report writer reads
            # like_count/comment_count straight off the post object, never from
            # "metrics" — without these every caption report / MasterReport said
            # "Likes: 0" and showed the number of preview comments as the total.
            "like_count": (media or {}).get("like_count") or info.get("like_count"),
            "comment_count": (media or {}).get("comment_count") or info.get("comment_count"),
            "taken_at_unix": (media or {}).get("taken_at") or info.get("timestamp"),
            "taken_at_utc": utc((media or {}).get("taken_at") or info.get("timestamp")),
            # ^ also mirrored as "taken_at_timestamp" below — extract-fixed.py's own
            # filename-timestamp lookup checks that exact key name (or "taken_at" /
            # "timestamp"), not "taken_at_unix", so without this every file was
            # silently falling back to its "0000-00-00_00-00-00" placeholder.
            "taken_at_timestamp": (media or {}).get("taken_at") or info.get("timestamp"),
            "media_type": (media or {}).get("media_type") or (2 if mp4_src else 1),
            # ^ Instagram's public/logged-out dump frequently returns media_type=None
            # even for real videos (privacy restriction on unauthenticated requests).
            # extract-fixed.py's own video/image detection relies on this field being
            # correct (media_type==2 means "it's a video") — without this fallback, it
            # silently treated every post as image-only and never even attempted the
            # video, regardless of whether video_url was populated below.
            "product_type": (media or {}).get("product_type"),
            "original_width": (media or {}).get("original_width") or info.get("width"),
            "original_height": (media or {}).get("original_height") or info.get("height"),
            "duration_seconds": duration,
            "has_audio": (media or {}).get("has_audio"),
            "is_dash_eligible": (media or {}).get("is_dash_eligible"),
            "number_of_qualities": (media or {}).get("number_of_qualities"),
            "caption": cap,
            "accessibility_caption": (media or {}).get("accessibility_caption"),
            "seo_canonical_url": (media or {}).get("seo_canonical_url"),
            "caption_is_edited": (media or {}).get("caption_is_edited"),
            "clips_metadata": (media or {}).get("clips_metadata"),
            "carousel_media_count": len((media or {}).get("carousel_media") or []),
            "carousel_children": carousel_info,
            "related_topic_pills": (media or {}).get("related_topic_pills"),
            "video_codec": info.get("vcodec"), "audio_codec": info.get("acodec"),
            "video_size_bytes": mp4_src.stat().st_size if mp4_src else None,
            # VIDEO: Instagram's public/logged-out page dump doesn't expose a direct
            # progressive video url, and Reels are DASH (fragmented) anyway — yt-dlp is
            # the only thing here that can assemble that into a real mp4, so we point
            # extract-fixed.py at that LOCAL file. extract-fixed.py's download() MOVES
            # (not copies) local paths, so this is still only one file at the end, just
            # renamed into the final output — not a second download, not a leftover copy.
            "video_url": mp4_src.resolve().as_posix() if mp4_src else None,
            # IMAGE: the thumbnail IS available as a real CDN url (image_versions2 /
            # yt-dlp's resolved thumbnail), so this one genuinely downloads straight from
            # Instagram — no local file needed, no yt-dlp thumbnail download necessary.
            "image_versions2": (media or {}).get("image_versions2"),
            "display_url": info.get("thumbnail") or (jpg_src.resolve().as_posix() if jpg_src else None),
            "video_versions": (media or {}).get("video_versions"),
        },
        "location": {"value": (media or {}).get("location"), "dialog_location": (dialog or {}).get("location") if dialog else None},
        "tagged_users": {"usertags": (media or {}).get("usertags"), "coauthor_producers": (media or {}).get("coauthor_producers")},
        "account": user_clean or {"username": info.get("channel") or info.get("uploader"), "pk": info.get("uploader_id")},
        "dialog": dialog,
        "comments_preview": comments,
        "comments_page_info": comments_conn.get("page_info"),
        "not_in_raw_api": ["view_count", "play_count", "share_count", "save_count", "follower_count",
                           "following_count", "media_count", "biography", "full comments beyond preview"],
        "files": sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()),
    }
    # Carousel posts: hand extract-fixed.py the children in the exact shape its own
    # get_media_list_raw() already walks natively (post["carousel_media"]). Without
    # this it only ever saw the top-level cover image and saved 1 slide out of N.
    # Only added when the post really is a carousel — a present-but-empty key would
    # change how extract-fixed.py labels ordinary reels.
    if (media or {}).get("carousel_media"):
        details["post"]["carousel_media"] = media["carousel_media"]
    jdump(meta_dir / "COMPLETE_POST_DETAILS.json", details)
    return details


def main():
    codes = [l.strip() for l in (ROOT / "links.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    all_details = []
    for i, code in enumerate(codes, 1):
        print(f"[{i}/{len(codes)}] {code}", flush=True)
        try:
            all_details.append(process_one(code))
        except Exception as e:
            print("  FAIL", code, e)
            all_details.append({"shortcode": code, "error": str(e)})

    jdump(ROOT / "BATCH2_ALL_POSTS.json", all_details)

    # account summary
    unames = {}
    for d in all_details:
        acc = d.get("account") or {}
        un = acc.get("username")
        if un:
            unames[un] = acc

    # INDEX.md
    lines = [
        "# @kuji.seoul — Saved posts Batch 2 (42 links) COMPLETE EXTRACT", "",
        "Source list: `IG_kuji.seoul_saved_Batch2_(42).txt`", "",
        "## Batch table", "",
        "| # | shortcode | account | taken_at UTC | likes | comments | extracted | WxH | type | caption | file |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, d in enumerate(all_details, 1):
        if d.get("error"):
            lines.append(f"| {i} | {d.get('shortcode')} | — | ERROR | | | | | | {d['error']} | |")
            continue
        p, m, acc = d["post"], d["metrics"], d.get("account") or {}
        cap = (p.get("caption") or "").replace("\n", " ")[:60].replace("|", "\\|")
        lines.append(
            f"| {i} | [{d['shortcode']}]({d['source_url']}) | @{acc.get('username')} | {p.get('taken_at_utc')} | "
            f"{m.get('like_count')} | {m.get('comment_count')} | {m.get('comments_extracted')} | "
            f"{p.get('original_width')}x{p.get('original_height')} | {p.get('product_type') or p.get('media_type')} | {cap} | "
            f"`{d['shortcode']}/{d['shortcode']}.mp4` |")
    lines += ["", "## Per-post folder layout", "", "```",
              "<shortcode>/",
              "  <shortcode>.mp4 / .jpg   — original yt-dlp download",
              "                             (extract-fixed.py copies this with its own naming",
              "                             into Batch--.../EXTRACTED_.../ — the only copy made)",
              "  COMPLETE details in 01_METADATA/COMPLETE_POST_DETAILS.json",
              "  01_METADATA/   parsed media object, comments, user, yt-dlp info, dash mpd, ruling",
              "  06_RAW/        Instagram HTML page dump + ruling API", "```", "",
              "## Accounts in this batch", ""]
    for un, acc in sorted(unames.items()):
        lines.append(f"- @{un} (pk {acc.get('pk')})")
    lines += ["", "## Metrics note", "",
              "Logged-out GraphQL does **not** include `view_count` / `play_count` / shares / saves.",
              "Likes + comment counts ARE in the dump. Comments are preview pages only.", ""]
    (ROOT / "00_INDEX.md").write_text("\n".join(lines), encoding="utf-8")

    # XLSX
    wb = Workbook()
    hf = PatternFill("solid", fgColor="111827")
    hfont = Font(color="FFFFFF", bold=True)
    alt = PatternFill("solid", fgColor="F3F4F6")
    wrap = Alignment(wrap_text=True, vertical="top")

    def write_sheet(name, headers, rows, widths=None):
        ws = wb.create_sheet(name)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows)+1}"
        for c, h in enumerate(headers, 1):
            cell = ws.cell(1, c, h); cell.fill = hf; cell.font = hfont
        for r_i, row in enumerate(rows, 2):
            for c_i, val in enumerate(row, 1):
                cell = ws.cell(r_i, c_i, val)
                cell.alignment = wrap
                if r_i % 2 == 0:
                    cell.fill = alt
        for i, w in enumerate(widths or [28] * len(headers), 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        return ws

    batch_rows, comment_rows = [], []
    for d in all_details:
        if d.get("error"):
            batch_rows.append([d.get("shortcode"), "ERROR", d.get("error")])
            continue
        p, m, acc = d["post"], d["metrics"], d.get("account") or {}
        loc = d.get("location") or {}
        tags = d.get("tagged_users") or {}
        batch_rows.append([
            d["shortcode"], d["source_url"], p.get("pk"), p.get("taken_at_utc"),
            m.get("like_count"), m.get("comment_count"), m.get("comments_extracted"),
            "NOT IN RAW API", "NOT IN RAW API", str(m.get("like_and_view_counts_disabled")),
            p.get("product_type"), p.get("media_type"), p.get("original_width"), p.get("original_height"),
            p.get("duration_seconds"), str(p.get("has_audio")), p.get("caption"), p.get("accessibility_caption"),
            json.dumps(loc.get("value")), json.dumps((tags.get("usertags") or {}).get("in") if isinstance(tags.get("usertags"), dict) else tags.get("usertags")),
            json.dumps(tags.get("coauthor_producers")),
            acc.get("username"), acc.get("full_name"), acc.get("pk"), acc.get("id"),
            str(acc.get("is_verified")), str(acc.get("is_private")),
            json.dumps(p.get("clips_metadata"), ensure_ascii=False),
            p.get("video_codec"), p.get("audio_codec"), p.get("video_size_bytes")])
        for c in d.get("comments_preview") or []:
            comment_rows.append([d["shortcode"], c.get("user", {}).get("username"), c.get("user", {}).get("pk"),
                                 c.get("like_count"), c.get("created_at_utc"), c.get("text"), c.get("comment_pk")])
    write_sheet("Batch_posts", [
        "shortcode", "url", "pk", "taken_at_utc", "likes", "comments_reported", "comments_extracted",
        "views", "plays", "like_and_view_counts_disabled", "product_type", "media_type",
        "width", "height", "duration_s", "has_audio", "caption", "accessibility_caption",
        "location", "usertags", "coauthors", "username", "full_name", "user_pk", "user_id",
        "verified", "private", "clips_metadata", "video_codec", "audio_codec", "video_bytes"],
        batch_rows,
        [14, 55, 22, 24, 10, 12, 12, 16, 16, 18, 12, 12, 10, 10, 12, 10, 50, 40, 18, 24, 16, 22, 18, 14, 18, 10, 10, 40, 12, 12, 14])
    write_sheet("Comments_preview", ["shortcode", "username", "user_pk", "likes", "created_utc", "text", "comment_pk"],
                comment_rows, [14, 22, 16, 8, 24, 80, 20])
    write_sheet("Accounts", ["username", "full_name", "pk", "profile_url", "posts_in_batch"],
                [[un, acc.get("full_name"), acc.get("pk"), f"https://www.instagram.com/{un}/",
                  sum(1 for d in all_details if (d.get("account") or {}).get("username") == un)] for un, acc in sorted(unames.items())],
                [22, 28, 16, 50, 14])
    write_sheet("Not_in_API", ["field", "status"],
                [[x, "not present in this logged-out raw dump"] for x in
                 ["view_count", "play_count", "video_view_count", "share_count", "save_count", "reshare_count",
                  "follower_count", "following_count", "media_count", "biography", "external_url", "category_name",
                  "likers / edge_liked_by", "full comments beyond preview page"]],
                [40, 50])
    if "Sheet" in wb.sheetnames:
        del wb["Sheet"]
    xlsx = ROOT / "BATCH2_ALL_POSTS.xlsx"
    wb.save(xlsx)
    print("wrote", xlsx, xlsx.stat().st_size)
    print("wrote", ROOT / "00_INDEX.md")
    print("DONE", len(all_details))


if __name__ == "__main__":
    main()
