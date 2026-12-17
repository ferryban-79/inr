#!/usr/bin/env python3
"""
Merge all posts' metadata + CDN video URLs into a single JSON file.

Reads each post's:
  kuji_output/<shortcode>/metadata/COMPLETE_POST_DETAILS.json
  kuji_output/<shortcode>/metadata/yt_dlp_original.json   (has the live CDN mp4 urls)
  kuji_output/<shortcode>/metadata/instagram_media_object.json  (fallback CDN url)

Writes:
  all_posts_cdn.json  — one array with every post + best-quality videoUrl
"""
from __future__ import annotations
import json
import os
from pathlib import Path

# Folder produced by download_all.sh / process_batch.py
ROOT = Path(__file__).resolve().parent / "kuji_output"
OUTPUT_FILE = Path(__file__).resolve().parent / "all_posts_cdn.json"


def load_json(path: Path):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def find_meta_file(shortcode_dir: Path, filename: str):
    """
    Resilient lookup: process_batch.py writes into `01_METADATA/<filename>` directly,
    but extract-fixed.py's organizer may later move loose JSONs into
    `01_METADATA/datasets/<filename>`. Search both (and anywhere else under the
    shortcode folder) instead of hardcoding one exact path — this was the actual
    bug: this file used to look only in a `metadata/` folder that process_batch.py
    never creates, so it silently found nothing regardless of whether the scrape
    succeeded.
    """
    candidates = [
        shortcode_dir / "01_METADATA" / filename,
        shortcode_dir / "01_METADATA" / "datasets" / filename,
        shortcode_dir / "metadata" / filename,  # legacy path, kept as a fallback
    ]
    for c in candidates:
        if c.exists():
            return c
    # last resort: search anywhere under the shortcode folder
    matches = list(shortcode_dir.rglob(filename))
    return matches[0] if matches else None


def best_video_from_ytdlp(yt_data: dict):
    """Pick the highest-bitrate progressive mp4 URL from yt-dlp's format list."""
    if not yt_data:
        return None, [], None

    formats = yt_data.get("formats", [])
    video_formats = [f for f in formats if f.get("video_ext") == "mp4" and f.get("url")]
    video_formats.sort(key=lambda f: f.get("tbr") or 0, reverse=True)

    best_url = video_formats[0]["url"] if video_formats else None
    all_formats = [
        {
            "format_id": f.get("format_id"),
            "url": f.get("url"),
            "width": f.get("width"),
            "height": f.get("height"),
            "tbr": f.get("tbr"),
            "ext": f.get("ext"),
        }
        for f in video_formats
    ]

    thumb = yt_data.get("thumbnail") or yt_data.get("thumbnails")
    if isinstance(thumb, list) and thumb:
        thumbnail = thumb[-1].get("url")
    elif isinstance(thumb, str):
        thumbnail = thumb
    else:
        thumbnail = None

    return best_url, all_formats, thumbnail


def fallback_video_from_media_object(ig_data: dict):
    """If yt-dlp json is missing, try Instagram's raw media object instead."""
    if not ig_data:
        return None, None
    video_versions = ig_data.get("video_versions") or []
    video_url = video_versions[0]["url"] if video_versions else None

    candidates = (ig_data.get("image_versions2") or {}).get("candidates") or []
    thumbnail = candidates[0]["url"] if candidates else None

    return video_url, thumbnail


def process_post(shortcode_dir: Path) -> dict:
    shortcode = shortcode_dir.name

    meta = load_json(find_meta_file(shortcode_dir, "COMPLETE_POST_DETAILS.json") or Path("/nonexistent")) or {}
    yt_data = (
        load_json(find_meta_file(shortcode_dir, "yt_dlp_original.json") or Path("/nonexistent"))
        or load_json(find_meta_file(shortcode_dir, "yt_dlp_original.info.json") or Path("/nonexistent"))
        or load_json(find_meta_file(shortcode_dir, "yt_dlp.json") or Path("/nonexistent"))
    )
    ig_data = load_json(find_meta_file(shortcode_dir, "instagram_media_object.json") or Path("/nonexistent"))
    comments_data = load_json(find_meta_file(shortcode_dir, "comments.json") or Path("/nonexistent")) or {}

    video_url, all_formats, thumbnail = best_video_from_ytdlp(yt_data)

    # fallback if yt-dlp didn't have it
    if not video_url:
        fb_url, fb_thumb = fallback_video_from_media_object(ig_data)
        video_url = video_url or fb_url
        thumbnail = thumbnail or fb_thumb

    post_info = meta.get("post", {})
    account_info = meta.get("account", {})
    metrics_info = meta.get("metrics", {})

    # actual comment text/user/likes list (not just the count)
    comments_list = comments_data.get("comments") or []
    simplified_comments = [
        {
            "username": c.get("user", {}).get("username"),
            "text": c.get("text"),
            "like_count": c.get("like_count"),
            "created_at_utc": c.get("created_at_utc"),
        }
        for c in comments_list
    ]

    # extractor-compatible comment objects: pk/id/text/created_at(unix)/owner{username}
    # this is what extract-fixed.py's extract_comments_globally() looks for directly
    raw_comments_list = [
        {
            "pk": c.get("comment_pk") or c.get("comment_id"),
            "id": c.get("comment_pk") or c.get("comment_id"),
            "text": c.get("text"),
            "created_at": c.get("created_at_unix"),
            "created_at_utc": c.get("created_at_utc"),
            "like_count": c.get("like_count"),
            "owner": {"username": c.get("user", {}).get("username")},
            "user": {"username": c.get("user", {}).get("username")},
        }
        for c in comments_list
    ]

    post_id = post_info.get("pk")
    taken_at_unix = post_info.get("taken_at_unix")
    owner_dict = {
        "username": account_info.get("username"),
        "id": account_info.get("pk"),
        "full_name": account_info.get("full_name"),
    }

    return {
        "shortcode": shortcode,
        "url": f"https://www.instagram.com/p/{shortcode}/",
        "id": post_id,
        "pk": post_id,
        "caption": post_info.get("caption") or "",
        "timestamp": post_info.get("taken_at_utc"),
        "timestampUnix": taken_at_unix,
        "taken_at_timestamp": taken_at_unix,   # <- extractor's has_media / build_filenames key

        "ownerUsername": account_info.get("username"),
        "ownerFullName": account_info.get("full_name"),
        "ownerId": account_info.get("pk"),
        "owner": owner_dict,                   # <- extractor reads owner.username for filenames

        "likesCount": metrics_info.get("like_count"),
        "commentsCount": metrics_info.get("comment_count"),  # total reported by Instagram
        "commentsExtractedCount": len(simplified_comments),   # how many we actually have text for
        "comments": simplified_comments,                      # human-readable comment list
        "raw_comments_list": raw_comments_list,                # <- extractor reads this directly per post
        "viewCount": metrics_info.get("view_count"),
        "playCount": metrics_info.get("play_count"),

        "videoDuration": post_info.get("duration_seconds"),
        "productType": post_info.get("product_type"),
        "is_video": True,
        "originalWidth": post_info.get("original_width"),
        "originalHeight": post_info.get("original_height"),

        # --- the actual CDN links (both naming styles for compatibility) ---
        "videoUrl": video_url,          # camelCase (our own tools)
        "video_url": video_url,         # snake_case (extract-fixed.py / Instagram-native tools)
        "displayUrl": thumbnail,
        "display_url": thumbnail,
        "allVideoFormats": all_formats, # every quality option, if available

        "_cdnAvailable": video_url is not None,
        "_note": None if video_url else "No CDN url captured — Instagram gated this post during scrape (logged-out).",
    }


def main():
    if not ROOT.exists():
        raise SystemExit(f"ERROR: {ROOT} not found. Run download_all.sh + process_batch.py first.")

    post_dirs = sorted(p for p in ROOT.iterdir() if p.is_dir())
    all_posts = [process_post(p) for p in post_dirs]

    OUTPUT_FILE.write_text(
        json.dumps(all_posts, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    with_url = sum(1 for p in all_posts if p["_cdnAvailable"])
    print(f"Total posts:        {len(all_posts)}")
    print(f"With CDN video URL: {with_url}")
    print(f"Missing CDN URL:    {len(all_posts) - with_url}")
    print(f"Saved to:           {OUTPUT_FILE}")
    missing = [p for p in all_posts if not p["_cdnAvailable"]]
    if missing:
        print("\n⚠️  Shortcodes with NO CDN url (fix these before re-running):")
        for p in missing:
            reason = "post/account fields are all empty too -> yt-dlp never actually fetched this one" \
                if not p.get("ownerUsername") and not p.get("timestamp") \
                else "post metadata present but no video formats -> check yt_dlp_original.json for this shortcode"
            print(f"   - {p['shortcode']}: {reason}")


if __name__ == "__main__":
    main()
