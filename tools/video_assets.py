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
    "vertical-flip": "vflip",
    "negative": "negate",
    "blur": "gblur=sigma=3",
    "sharpen": "unsharp=5:5:1.2",
    "warm": "colorbalance=rs=.13:bs=-.1",
    "cold": "colorbalance=rs=-.1:bs=.18",
    "scanlines": "drawgrid=w=iw:h=4:t=1:c=black@0.22",
    "vivid": "eq=contrast=1.6:saturation=1.35",
    "soft-glow": "gblur=sigma=0.8,eq=brightness=0.06:saturation=1.15",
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



LAYER_PATTERNS = {"testsrc2", "smptebars", "smptehdbars", "rgbtestsrc"}
BLENDS = {"normal", "screen", "multiply", "addition", "overlay", "difference", "lighten", "darken"}
BACKGROUNDS = {"ink":"080d19","navy":"101c34","black":"000000","white":"f1f7ff",
               "cyan":"48dff0","ice":"b9f9ff","muted":"8b9cb2","panel":"17253b",
               "slate":"324059","blue":"6189ff","purple":"b592ff","rose":"ff8da9",
               "red":"ff7088","orange":"ffbd75","yellow":"ffe18c","green":"7df1bc"}


def layer_int(value, field, lo, hi):
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise VideoError(f"{field} must be an integer in [{lo}, {hi}]")
    return value



KEYFRAME_FIELDS = {"x":(-8192,8192), "y":(-8192,8192),
                   "rotation":(-3600,3600), "opacity":(0,1)}
EASINGS = {"linear","smooth","ease-in","ease-out","hold"}


def validate_animation(layer, length):
    keys = layer.get("keyframes", {})
    if not isinstance(keys, dict) or any(k not in KEYFRAME_FIELDS for k in keys):
        raise VideoError("keyframes must map x, y, rotation or opacity to point arrays")
    for field, points in keys.items():
        if not isinstance(points, list) or not 1 <= len(points) <= 64:
            raise VideoError(f"{field} keyframes require 1 to 64 points")
        previous = -1
        for p in points:
            if not isinstance(p, dict):
                raise VideoError("keyframe must be an object")
            at = number(p.get("at"), "keyframe.at", 0, length)
            number(p.get("value"), "keyframe.value", *KEYFRAME_FIELDS[field])
            if at <= previous:
                raise VideoError("keyframe times must strictly increase")
            if p.get("ease","linear") not in EASINGS:
                raise VideoError("unknown keyframe easing")
            previous = at
    number(layer.get("rotation",0), "rotation", -3600, 3600)
    number(layer.get("fade_in",0), "fade_in", 0, length)
    number(layer.get("fade_out",0), "fade_out", 0, length)
    shake = layer.get("shake")
    if shake is not None:
        if not isinstance(shake,dict):
            raise VideoError("shake must be an object")
        number(shake.get("amount",8),"shake.amount",0,200)
        number(shake.get("frequency",12),"shake.frequency",0.1,60)


def key_expr(points, default, time):
    """Compile bounded, validated numeric keyframes to an FFmpeg expression."""
    if not points:
        return str(default)
    result = str(points[-1]["value"])
    for a,b in reversed(list(zip(points,points[1:]))):
        u = f"clip(({time}-{a['at']})/{b['at']-a['at']},0,1)"
        ease = b.get("ease","linear")
        if ease == "smooth":
            u = f"({u})*({u})*(3-2*({u}))"
        elif ease == "ease-in":
            u = f"({u})*({u})"
        elif ease == "ease-out":
            u = f"1-(1-({u}))*(1-({u}))"
        elif ease == "hold":
            u = "0"
        value = f"{a['value']}+({b['value']-a['value']})*({u})"
        result = f"if(lt({time},{b['at']}),{value},{result})"
    return f"if(lt({time},{points[0]['at']}),{points[0]['value']},{result})"


def effect_list(value, field):
    if not isinstance(value,list) or len(value)>12 or any(not isinstance(x,str) or x not in PRESETS for x in value):
        raise VideoError(f"{field} must be a list of up to 12 known effects")
    return [PRESETS[x] for x in value]


def validate_layers(scene, width, height, fps):
    width = layer_int(width, "width", 64, 8192)
    height = layer_int(height, "height", 64, 8192)
    fps = layer_int(fps, "fps", 1, 120)
    if width % 2 or height % 2:
        raise VideoError("Layered video requires even canvas dimensions")
    frames = layer_int(scene.get("frames", fps * scene.get("duration", 4)), "frames", 1, 18000)
    duration = frames / fps
    effect_list(scene.get("post_effects",[]), "post_effects")
    layers = scene.get("layers")
    if "media" in scene:
        raise VideoError("Use either scene.media or scene.layers; put the background video first in layers")
    if not isinstance(layers, list) or not 1 <= len(layers) <= 16:
        raise VideoError("layers must contain 1 to 16 layers, ordered bottom to top")
    for i, layer in enumerate(layers, 1):
        try:
            if not isinstance(layer, dict):
                raise VideoError("layer must be an object")
            kind = layer.get("kind", "video")
            if kind == "video":
                validate(layer)
            elif kind == "pattern":
                if layer.get("pattern") not in LAYER_PATTERNS:
                    raise VideoError("unknown built-in test pattern")
            elif kind == "solid":
                if not isinstance(layer.get("color"),str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",layer["color"]):
                    raise VideoError("solid layer requires color #RRGGBB")
            elif kind == "image":
                src = layer.get("src")
                if not isinstance(src,str) or not src.strip() or "://" in src:
                    raise VideoError("image layer requires a local src")
            else:
                raise VideoError("layer kind must be video, image, solid or pattern")
            effect_list(layer.get("effects",[]),"effects")
            x = layer_int(layer.get("x", 0), "x", -8192, 8192)
            y = layer_int(layer.get("y", 0), "y", -8192, 8192)
            w = layer_int(layer.get("width", width), "width", 2, 8192)
            h = layer_int(layer.get("height", height), "height", 2, 8192)
            number(layer.get("opacity", 1), "opacity", 0, 1)
            start = number(layer.get("start", 0), "start", 0, duration)
            end = number(layer.get("end", duration), "end", 0, duration)
            if start >= end:
                raise VideoError("end must be after start")
            validate_animation(layer,end-start)
            if layer.get("fit", "cover") not in ("cover", "contain", "stretch"):
                raise VideoError("fit must be cover, contain or stretch")
            if not isinstance(layer.get("loop", True), bool):
                raise VideoError("loop must be a boolean")
            blend = layer.get("blend", "normal")
            if not isinstance(blend, str) or blend not in BLENDS:
                raise VideoError("unsupported blend mode")
            chroma = layer.get("chroma_key")
            if chroma is not None:
                if not isinstance(chroma, dict) or not isinstance(chroma.get("color"), str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", chroma["color"]):
                    raise VideoError("chroma_key.color must be #RRGGBB")
                number(chroma.get("similarity", .15), "similarity", .01, 1)
                number(chroma.get("softness", .1), "softness", 0, 1)
            if blend != "normal" and (x or y or w != width or h != height or start != 0 or chroma is not None or not layer.get("loop", True) or layer.get("rotation",0) or layer.get("shake") or any(k in layer.get("keyframes",{}) for k in ("x","y","rotation"))):
                raise VideoError("non-normal blend requires full canvas, start=0, loop=true and no chroma_key")
        except (VideoError, TypeError) as exc:
            raise VideoError(f"Layer {i}: {exc}") from exc
    return frames


def composite_layers(scene, project, root, work):
    width, height, fps = (project.get(k, d) for k,d in (("width",1280),("height",720),("fps",30)))
    frames = validate_layers(scene, width, height, fps)
    duration = frames / fps
    work.mkdir(parents=True, exist_ok=True)
    background = BACKGROUNDS.get(scene.get("background", "ink"), "080d19")
    args = [executable("ffmpeg"), "-v", "error", "-y", "-filter_complex_threads", "1",
            "-f", "lavfi", "-i", f"color=c=0x{background}:s={width}x{height}:r={fps}"]
    graph = ["[0:v]format=yuv444p[b0]"]
    credits = []
    fingerprints = [scene, width, height, fps]
    for i, original in enumerate(scene["layers"], 1):
        layer = dict(original)
        kind = layer.get("kind", "video")
        if kind == "pattern":
            args += ["-f", "lavfi", "-i", f"{layer['pattern']}=s={width}x{height}:r={fps}"]
        elif kind == "solid":
            args += ["-f","lavfi","-i",f"color=c=0x{layer['color'][1:]}:s={width}x{height}:r={fps}"]
        elif kind == "image":
            source = (root / layer["src"]).resolve()
            if not source.is_file():
                raise VideoError(f"Layer {i}: missing image {source}")
            st = source.stat()
            fingerprints.append([str(source),st.st_size,st.st_mtime_ns])
            args += ["-loop","1","-framerate",str(fps),"-i",str(source)]
        else:
            layer["kind"] = "video"
            meta = prepare_video(layer, root, work)
            source = Path(layer["src"])
            if not source.is_file():
                raise VideoError(f"Layer {i}: missing video {source}")
            st = source.stat()
            fingerprints.append([str(source),st.st_size,st.st_mtime_ns])
            if meta:
                credits.append(dict(meta, layer=i))
            if layer.get("loop", True):
                args += ["-stream_loop", "-1"]
            args += ["-i", str(source)]
        w,h = layer.get("width",width),layer.get("height",height)
        x,y = layer.get("x",0),layer.get("y",0)
        start,end = layer.get("start",0),layer.get("end",duration)
        opacity = layer.get("opacity",1)
        fit = layer.get("fit","cover")
        blend = layer.get("blend","normal")
        filters = [f"fps={fps}", "format=rgba"]
        if fit == "cover":
            filters += [f"scale={w}:{h}:force_original_aspect_ratio=increase",f"crop={w}:{h}"]
        elif fit == "contain":
            filters += [f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black@0"]
        else:
            filters.append(f"scale={w}:{h}")
        if kind != "video":
            filters += effect_list(layer.get("effects",[]),"effects")
        filters += ["setsar=1","format=rgba","setpts=PTS-STARTPTS"]
        keys = layer.get("keyframes",{})
        rotation = key_expr(keys.get("rotation"),layer.get("rotation",0),"t")
        if keys.get("rotation") or layer.get("rotation",0):
            filters.append(f"rotate=angle='({rotation})*PI/180':ow=iw:oh=ih:c=none")
        chroma = layer.get("chroma_key")
        if chroma:
            filters.append(f"colorkey=0x{chroma['color'][1:]}:{chroma.get('similarity',.15)}:{chroma.get('softness',.1)}")
        if blend == "normal":
            if keys.get("opacity"):
                alpha = key_expr(keys["opacity"],opacity,"T")
                filters += ["format=gbrap",f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*({alpha})'","format=rgba"]
            else:
                filters.append(f"colorchannelmixer=aa={opacity}")
            if layer.get("fade_in",0):
                filters.append(f"fade=t=in:st=0:d={layer['fade_in']}:alpha=1")
            if layer.get("fade_out",0):
                filters.append(f"fade=t=out:st={end-start-layer['fade_out']}:d={layer['fade_out']}:alpha=1")
            filters.append(f"setpts=PTS-STARTPTS+{start}/TB")
        else:
            filters += ["format=gbrp","setpts=PTS-STARTPTS"]
        graph.append(f"[{i}:v]"+",".join(filters)+f"[v{i}]")
        enable = f"gte(t,{start})*lt(t,{end})"
        if blend == "normal":
            clock = f"(t-{start})"
            xx = key_expr(keys.get("x"),x,clock)
            yy = key_expr(keys.get("y"),y,clock)
            shake = layer.get("shake")
            if shake:
                amount, frequency = shake.get("amount",8),shake.get("frequency",12)
                xx += f"+{amount}*sin(2*PI*{frequency}*{clock})"
                yy += f"+{amount}*0.7*cos(2*PI*{frequency}*1.17*{clock})"
            op = f"overlay=x='{xx}':y='{yy}':enable='{enable}':eof_action=pass:repeatlast=0:format=auto"
        else:
            # Blend in RGB, with A as the base and B as the upper layer.
            graph.append(f"[b{i-1}]format=gbrp[c{i}]")
            formulas = {
                "screen": "255-(255-A)*(255-B)/255",
                "multiply": "A*B/255",
                "addition": "min(255,A+B)",
                "overlay": "if(lt(A,128),2*A*B/255,255-2*(255-A)*(255-B)/255)",
                "difference": "abs(A-B)",
                "lighten": "max(A,B)",
                "darken": "min(A,B)",
            }
            alpha = key_expr(keys.get("opacity"),opacity,"T")
            if layer.get("fade_in",0):
                alpha = f"({alpha})*clip(T/{layer['fade_in']},0,1)"
            if layer.get("fade_out",0):
                alpha = f"({alpha})*clip(({end}-T)/{layer['fade_out']},0,1)"
            expr = f"A*(1-({alpha}))+({alpha})*({formulas[blend]})"
            op = f"blend=all_expr='{expr}':enable='{enable}'"
        base = f"b{i-1}" if blend=="normal" else f"c{i}"
        graph.append(f"[{base}][v{i}]{op}[b{i}]")
    post = effect_list(scene.get("post_effects",[]),"post_effects")
    graph.append(f"[b{len(scene['layers'])}]"+",".join(post+["scale="+str(width)+":"+str(height),"format=yuv420p"])+"[out]")
    target = work / ("layers-"+key(fingerprints)+".mp4")
    if not target.is_file() or not target.stat().st_size:
        log(f"Compositing {len(scene['layers'])} video layers ({frames} frames)")
        args += ["-filter_complex",";".join(graph),"-map","[out]","-frames:v",str(frames),
                 "-an","-c:v","libx264","-preset","ultrafast","-crf","17",str(target)]
        try:
            run(args,timeout=900)
            if not target.stat().st_size:
                raise VideoError("Empty layered video")
        except (VideoError,OSError):
            target.unlink(missing_ok=True)
            raise
    scene.pop("layers")
    scene["media"] = {"kind":"video","src":str(target.resolve()),"fit":"cover"}
    return credits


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
