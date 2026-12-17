#!/usr/bin/env python3
"""
Transcribe every downloaded reel in kuji_output/ with faster-whisper.

Actual structure (confirmed from your zip):
    kuji_output/<shortcode>/<shortcode>.mp4

Usage:
    python transcribe_all.py
    python transcribe_all.py --model small --device cpu
    python transcribe_all.py --model base --beam-size 5   (better quality, slower)
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

try:
    from faster_whisper import WhisperModel
except ImportError:
    raise SystemExit("faster-whisper missing. Run: pip install faster-whisper")

ROOT = Path(__file__).resolve().parent / "kuji_output"


def find_video(folder: Path) -> Path | None:
    """Video lives directly at kuji_output/<code>/<code>.mp4 — no subfolder."""
    direct = folder / f"{folder.name}.mp4"
    if direct.exists():
        return direct
    # fallback: any mp4 directly inside the folder
    vids = sorted(folder.glob("*.mp4"))
    return vids[0] if vids else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="small",
                    help="tiny/base/small/medium/large-v3 (default: small — good CPU balance)")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--compute-type", default="int8")
    ap.add_argument("--beam-size", type=int, default=1)
    args = ap.parse_args()

    if not ROOT.exists():
        raise SystemExit(f"kuji_output not found next to this script: {ROOT}")

    print(f"Loading model={args.model} device={args.device} compute_type={args.compute_type}")
    model = WhisperModel(args.model, device=args.device, compute_type=args.compute_type)

    codes = [l.strip() for l in (ROOT / "links.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    results = []

    for code in codes:
        folder = ROOT / code
        if not folder.exists():
            results.append({"shortcode": code, "status": "folder missing"})
            continue

        video = find_video(folder)
        if video is None:
            results.append({"shortcode": code, "status": "no video (photo/carousel-images/gated)"})
            continue

        txt_out = folder / f"{video.stem}.transcript.txt"
        json_out = folder / f"{video.stem}.transcript.json"

        if txt_out.exists():
            results.append({
                "shortcode": code, "video": video.name,
                "status": "skipped (already done)",
                "preview": txt_out.read_text(encoding="utf-8", errors="replace")[:150]
            })
            print(f"SKIP  {code}  (already transcribed)", flush=True)
            continue

        try:
            segments, info = model.transcribe(str(video), beam_size=args.beam_size)
            seg_list = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
                        for s in segments]
            text = " ".join(s["text"] for s in seg_list).strip()

            txt_out.write_text(text or "(no speech detected)", encoding="utf-8")
            json_out.write_text(json.dumps({
                "shortcode": code,
                "video": video.name,
                "model": args.model,
                "language": info.language,
                "language_probability": round(info.language_probability, 3),
                "duration_s": round(info.duration, 1),
                "transcript": text,
                "segments": seg_list,
            }, indent=2, ensure_ascii=False), encoding="utf-8")

            results.append({"shortcode": code, "video": video.name,
                             "status": "ok", "lang": info.language, "chars": len(text)})
            print(f"OK    {code}  lang={info.language}  chars={len(text)}", flush=True)

        except Exception as e:
            results.append({"shortcode": code, "video": video.name,
                             "status": "error", "error": str(e)})
            print(f"FAIL  {code}  {e}", flush=True)

    (ROOT / "TRANSCRIPTS_ALL.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [f"# Transcripts ({args.model}, beam={args.beam_size})", ""]
    for r in results:
        lines.append(f"## {r['shortcode']}  —  {r['status']}")
        if r["status"] == "ok":
            tf = ROOT / r["shortcode"] / f"{Path(r['video']).stem}.transcript.txt"
            lines.append(f"**{r['video']}** ({r.get('lang','?')}):\n")
            lines.append(tf.read_text(encoding="utf-8", errors="replace"))
        lines.append("")
    (ROOT / "TRANSCRIPTS_ALL.md").write_text("\n".join(lines), encoding="utf-8")

    ok = sum(1 for r in results if r["status"] == "ok")
    skip = sum(1 for r in results if r["status"] == "skipped (already done)")
    novid = sum(1 for r in results if "no video" in r["status"])
    fail = sum(1 for r in results if r["status"] == "error")
    print(f"\nDONE — ok={ok} skipped={skip} no_video={novid} failed={fail}")


if __name__ == "__main__":
    main()