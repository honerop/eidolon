#!/usr/bin/env python3
"""Acquire, inspect and preprocess video backgrounds for the Babel timeline."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlparse


class VideoError(Exception):
    pass


def executable(name):
    return os.environ.get("EIDOLON_" + name.upper().replace("-", "_"), name)


def log(message):
    print("eidolon videos: " + message, file=sys.stderr, flush=True)


def run_visible(args, timeout=300):
    try:
        p = subprocess.run(args, stdout=sys.stderr, stderr=None, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoError(str(exc)) from exc
    if p.returncode:
        raise VideoError(f"{Path(args[0]).name} exited with status {p.returncode}")


def run(args, timeout=300):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoError(str(exc)) from exc
    if p.returncode:
        raise VideoError((p.stderr or p.stdout or "command failed").strip()[-2000:])
    return p.stdout


def allowed_url(value):
    if not isinstance(value, str):
        return False
    try:
        u = urlparse(value)
        h = u.hostname or ""
        return (u.scheme == "https" and not u.username and not u.password
                and any(h == x or h.endswith("." + x)
                        for x in ("youtube.com", "youtu.be", "x.com", "twitter.com")))
    except ValueError:
        return False


def offline():
    return os.environ.get("EIDOLON_OFFLINE") == "1"


def cache_root():
    return Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "eidolon" / "videos"


def key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def yt_args():
    args = [executable("yt-dlp"), "--ignore-config", "--no-playlist"]
    if "/" in executable("ffmpeg"):
        args += ["--ffmpeg-location", str(Path(executable("ffmpeg")).parent)]
    return args


def search(query, limit=5):
    if not isinstance(query, str) or not query.strip() or not 1 <= limit <= 20:
        raise VideoError("search requires a nonempty query and limit 1..20")
    cache = cache_root() / ("search-" + key([query, limit]) + ".json")
    if cache.is_file():
        log(f"Using cached search: {query}")
        return json.loads(cache.read_text())
    if offline():
        raise VideoError("Video search needs network access (query not cached)")
    log(f"Searching YouTube: {query}")
    raw = run(yt_args() + ["--flat-playlist", "--dump-single-json",
                           "--", f"ytsearch{limit}:{query}"])
    entries = json.loads(raw).get("entries", [])
    results = []
    for item in entries:
        if not item:
            continue
        url = item.get("webpage_url") or item.get("url")
        if not allowed_url(url) and item.get("id"):
            url = "https://www.youtube.com/watch?v=" + item["id"]
        if allowed_url(url):
            results.append({"url": url, "title": item.get("title"),
                            "duration": item.get("duration"),
                            "creator": item.get("channel") or item.get("uploader"),
                            "license": item.get("license") or "unverified"})
    cache.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=cache.parent, delete=False) as handle:
        json.dump(results, handle)
        temp = handle.name
    os.replace(temp, cache)
    return results


def download(url, section=None):
    if not allowed_url(url):
        raise VideoError("Expected an HTTPS YouTube or X video URL")
    root = cache_root()
    root.mkdir(parents=True, exist_ok=True)
    folder = root / key(url if section is None else [url, section])
    video, metadata = folder / "video.mp4", folder / "source.json"
    if video.is_file() and metadata.is_file() and video.stat().st_size:
        log(f"Using cached {'segment' if section else 'video'}: {url}")
        return video, json.loads(metadata.read_text())
    if offline():
        raise VideoError("Video not cached and EIDOLON_OFFLINE=1")
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as td:
        tmp = Path(td)
        args = yt_args() + ["--newline", "--progress", "--socket-timeout", "20",
                            "--retries", "2", "--fragment-retries", "2", "--max-filesize", "500M"]
        if section is not None:
            log(f"Downloading only requested range {section[0]}–{section[1]}s: {url}")
            args += ["--download-sections", f"*{section[0]}-{section[1]}",
                     "--force-keyframes-at-cuts", "-f",
                     "bv[height<=1080][ext=mp4]/b[height<=1080][ext=mp4]/bv[height<=1080]/b[height<=1080]"]
        else:
            log(f"Downloading video: {url}")
            args += ["-f", "bv*[height<=1080]+ba/b[height<=1080]/b"]
        run_visible(args + ["--merge-output-format", "mp4", "--write-info-json",
                            "-o", str(tmp / "source.%(ext)s"), "--", url], timeout=900)
        candidates = [p for p in tmp.glob("source.*") if p.suffix in
                      (".mp4", ".webm", ".mkv", ".mov")]
        if len(candidates) != 1:
            raise VideoError("Expected exactly one downloaded video")
        info_path = tmp / "source.info.json"
        info = json.loads(info_path.read_text()) if info_path.exists() else {}
        meta = {"provider": "yt-dlp", "source_url": url,
                "title": info.get("title"), "creator": info.get("uploader"),
                "license": info.get("license") or "unverified",
                "duration": info.get("duration"), "downloaded_range": section}
        normalized = tmp / "normalized.mp4"
        if candidates[0].suffix == ".mp4":
            os.replace(candidates[0], video)
        else:
            log("Remuxing downloaded media without re-encoding")
            try:
                run([executable("ffmpeg"), "-v", "error", "-y", "-i", str(candidates[0]),
                     "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                     "-movflags", "+faststart", str(normalized)], timeout=300)
            except VideoError:
                log("Container requires conversion; encoding compatible MP4")
                run([executable("ffmpeg"), "-v", "error", "-y", "-i", str(candidates[0]),
                     "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264",
                     "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-pix_fmt", "yuv420p",
                     "-preset", "ultrafast", "-c:a", "aac", str(normalized)], timeout=900)
            os.replace(normalized, video)
        tempmeta = tmp / "source.json"
        tempmeta.write_text(json.dumps(meta, indent=2))
        os.replace(tempmeta, metadata)
    return video, meta


def number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise VideoError(f"{name} must be a number in [{low}, {high}]")
    return value


PRESETS = {
    "monochrome": "hue=s=0",
    "contrast": "eq=contrast=1.35:brightness=-0.04:saturation=0.8",
    "red": "hue=s=0,colorbalance=rs=.35:gs=-.15:bs=-.15",
    "cyan": "hue=s=0,colorbalance=rs=-.15:gs=.15:bs=.25",
    "grain": "noise=alls=14:allf=t+u",
    "glitch": "rgbashift=rh=5:bh=-5",
    "vignette": "vignette=PI/4",
    "flip": "hflip",
}


def validate(media):
    trim = media.get("trim")
    if trim is not None:
        if not isinstance(trim, list) or len(trim) != 2:
            raise VideoError("media.trim must be [start_seconds, end_seconds]")
        a, b = [number(x, "trim time", 0, 86400) for x in trim]
        if b <= a:
            raise VideoError("trim end must be after start")
    number(media.get("speed", 1), "media.speed", 0.1, 8)
    effects = media.get("effects", [])
    if not isinstance(effects, list) or any(not isinstance(x, str) or x not in PRESETS for x in effects):
        raise VideoError("media.effects must be a list of supported preset names")
    if "search" in media:
        if media.get("provider", "youtube") != "youtube":
            raise VideoError("Video search provider must be youtube")
        if not isinstance(media["search"], str) or not media["search"].strip():
            raise VideoError("Video search requires a query")
        rank = media.get("result", 0)
        if isinstance(rank, bool) or not isinstance(rank, int) or not 0 <= rank <= 19:
            raise VideoError("Video result must be an integer from 0 to 19")
    elif not isinstance(media.get("src"), str) or not media["src"].strip():
        raise VideoError("Video media requires src or search")
    elif "://" in media["src"] and not allowed_url(media["src"]):
        raise VideoError("Unsupported remote video URL")


def probe(path):
    return json.loads(run([executable("ffprobe"), "-v", "error",
                           "-show_format", "-show_streams", "-of", "json", str(path)]))


def inspect(path, threshold=0.32):
    threshold = number(threshold, "threshold", 0, 1)
    info = probe(path)
    # FFmpeg emits scene scores with timestamps without decoding into Python.
    args = [executable("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path),
            "-vf", f"select=gt(scene\\,{threshold}),showinfo", "-an", "-f", "null", "-"]
    try:
        p = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoError(str(exc)) from exc
    if p.returncode:
        raise VideoError(p.stderr[-2000:])
    cuts = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", p.stderr)]
    return {"path": str(path), "duration": float(info["format"].get("duration", 0)),
            "streams": info["streams"], "cuts": [0.0] + cuts}


def prepare_video(media, root, work):
    validate(media)
    meta = None
    trim, speed, effects = media.get("trim"), media.get("speed", 1), media.get("effects", [])
    if "search" in media:
        rank = media.get("result", 0)
        results = search(media["search"], rank + 1)
        if rank >= len(results):
            raise VideoError("No matching video search result")
        source, meta = download(results[rank]["url"], section=trim) if trim else download(results[rank]["url"])
        meta = dict(meta, query=media["search"], result=rank)
    elif allowed_url(media["src"]):
        source, meta = download(media["src"], section=trim) if trim else download(media["src"])
    else:
        source = (root / media["src"]).resolve()
    if trim and meta is not None:
        trim = [0, trim[1] - trim[0]]
    if trim or speed != 1 or effects:
        if not source.is_file():
            raise VideoError(f"Missing video: {source}")
        work.mkdir(parents=True, exist_ok=True)
        st = source.stat()
        target = work / (key([str(source), st.st_mtime_ns, st.st_size, trim, speed, effects]) + ".mp4")
        if not target.is_file():
            log("Applying trim, playback speed and effects")
            args = [executable("ffmpeg"), "-v", "error", "-y", "-i", str(source)]
            # Trim before changing timestamps so end is in source time.
            filters = []
            if trim:
                args = [executable("ffmpeg"), "-v", "error", "-y", "-ss", str(trim[0]), "-i", str(source)]
                filters.append(f"trim=duration={trim[1]-trim[0]}")
            filters.append(f"setpts=(PTS-STARTPTS)/{speed}")
            filters += [PRESETS[x] for x in effects]
            filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
            args += ["-map", "0:v:0", "-an", "-vf", ",".join(filters),
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", str(target)]
            try:
                run(args, timeout=900)
                if not target.stat().st_size:
                    raise VideoError("Empty processed video")
            except (VideoError, OSError):
                target.unlink(missing_ok=True)
                raise
        source = target
    for field in ("search", "provider", "result", "trim", "speed", "effects"):
        media.pop(field, None)
    media["src"] = str(source)
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=5)
    d = sub.add_parser("download")
    d.add_argument("url")
    d.add_argument("--output", type=Path)
    i = sub.add_parser("inspect")
    i.add_argument("source")
    i.add_argument("--threshold", type=float, default=0.32)
    args = parser.parse_args()
    try:
        if args.command == "search":
            result = search(args.query, args.limit)
        elif args.command == "download":
            path, meta = download(args.url)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, args.output)
                path = args.output
                path.with_suffix(path.suffix + ".attribution.json").write_text(json.dumps(meta, indent=2))
            result = dict(meta, path=str(path))
        else:
            source = download(args.source)[0] if allowed_url(args.source) else Path(args.source)
            result = inspect(source, args.threshold)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (VideoError, OSError, ValueError, KeyError) as exc:
        print("eidolon videos: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
