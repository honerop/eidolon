# Video montage workflow

Eidolon now accepts local footage, HTTPS YouTube/X links and YouTube search queries as video backgrounds. Babel still owns the timeline, text, animated vector overlays and soundtrack. Download only material you are allowed to use; neither search nor download proves publication rights. Remote credits are written to the existing attribution sidecar with license marked unverified when unavailable.

```sh
nix run . -- videos search "cinematic robotics" --limit 5
nix run . -- videos download 'https://www.youtube.com/watch?v=VIDEO_ID' --output footage.mp4
nix run . -- videos inspect footage.mp4
nix run . -- inspect montage.json --json
nix run . -- montage.json hype.mp4
```

Search returns candidate URLs, not a rights clearance. X is supported by explicit post URL, not search. Downloads use yt-dlp's public extractors, are normalized and cached under XDG_CACHE_HOME/eidolon/videos (default ~/.cache/eidolon/videos). EIDOLON_OFFLINE=1 permits cached URLs only. Sites may reject downloads or require authentication; this adapter does not bypass restrictions.

```json
{
  "width": 1280, "height": 720, "fps": 30,
  "scenes": [
    {
      "frames": 45,
      "media": {"kind":"video","src":"footage.mp4","trim":[2.4,5.4],
                "speed":2,"effects":["monochrome","contrast","grain"]},
      "elements":[{"kind":"text","value":"THE FUTURE","x":90,"y":400,
                   "font_size":90,"fill":"white","weight":"bold",
                   "from":{"opacity":0},"start_percent":0,"end_percent":35}]
    },
    {
      "frames":30,
      "media":{"kind":"video","provider":"youtube","search":"robotics footage",
               "result":0,"trim":[0,1],"effects":["cyan","glitch"]}
    }
  ]
}
```

Use frames for sub-second cuts. trim is a pair of source seconds, speed changes playback rate, and effects apply in order. Presets: monochrome, contrast, red, cyan, grain, glitch, vignette, flip. Short clips still loop to fill a scene as in the original Babel renderer; make scene frame counts match the edited clip when looping is undesirable. Original footage audio is not mixed by the video background renderer; use the existing scene audio or project music fields. The inspect command reports FFprobe metadata and FFmpeg scene-change timestamps, not semantic AI analysis. Beat synchronization and arbitrary overlapping video layers are not yet implemented.

Remote scenes with `trim` request just the selected range from yt-dlp, cached separately by URL and range. Download and processing progress goes to stderr; command JSON stays on stdout. Search results are cached as well. Range transfer depends on provider support and can still require extra data or time for keyframe alignment. Whole-file downloads remain available via `videos download`.
