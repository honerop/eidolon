# Video layers

Use scene.layers instead of scene.media. Layers are drawn in array order, bottom to top; animated Babel elements and captions still render above the combined video. Each video source supports existing local paths, YouTube/X URLs, YouTube search, trim, speed, and effects.

```json
{
  "frames": 90,
  "layers": [
    {"kind":"video","src":"background.mp4","trim":[2,5]},
    {"kind":"video","src":"foreground.mp4","trim":[0,3],"opacity":0.45}
  ]
}
```

Fields per layer: opacity (0–1), x/y (pixels, default 0), width/height (pixels, default canvas), fit (cover, contain, stretch), start/end (seconds relative to scene, default full scene), loop (default true), and blend (normal, screen, multiply, addition, overlay, difference, lighten, darken). Non-normal blend modes currently require full-canvas layers, start=0, loop=true and no chroma key. For green-screen removal, use normal blend and add chroma_key: {"color":"#00ff00","similarity":0.15,"softness":0.1}. Normal layers can be sized, placed and delayed independently. Local alpha-channel video is preserved if no trim/speed/effects preprocessing is required; that legacy preprocessing encodes opaque H.264. Source audio is not mixed. Final MP4 is opaque; layer opacity controls compositing, not export transparency.

Layers are precomposited by FFmpeg in a single filter graph and then fed into the existing Babel renderer. The latter still uses intermediate frames. Layers follow the nominal scene length; if narration extends a scene, the existing renderer loops the combined clip. Use even canvas dimensions.

Offline demo (built-in FFmpeg patterns, no files or downloads required):

```sh
nix run . -- examples/video-layers.json layers.mp4
```

The test pattern kind accepts testsrc2, smptebars, smptehdbars and rgbtestsrc. Ordinary content should use kind video.
