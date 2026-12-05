# Procedural audio

Eidolon can synthesize original instrumental audio locally without a model, API, samples, or network. A project may use its usual local music file or a procedural music object:

```json
{"music_volume":85,"music":{"type":"procedural","preset":"cinematic","bpm":120,"seed":42,"bass":0.85,"drums":0.85,"pad":0.65,"events":[{"kind":"impact","at":4,"duration":1,"gain":0.9}]}}
```

Presets: cinematic, pulse, ambient. BPM 40–240, duration 0.1–180 seconds, bass/drums/pad and event gain 0–1, seed integer. Duration defaults to the nominal scene timeline, before narration expansion. Generated music uses the existing soundtrack mixer and loops if narration extends the project. Set music_volume in percent (default mixer volume is 15). Event time is absolute seconds; kinds: impact, riser, kick, snare, hat, bass, whoosh. Event frequency is optional. Output is 24 kHz mono PCM WAV, mixed into MP4 by Babel/FFmpeg. This is a deterministic synthesizer, not text-to-music AI or a sampled orchestra.

Render the example from a checkout:

```sh
nix run . -- examples/audio-hype.json hype.mp4
```

Generate WAV independently using a JSON file containing just the music object (include duration):

```sh
nix run . -- audio generate music.json music.wav
```

The audio command returns JSON with beat timestamps for aligning scene cuts. The renderer does not automatically retime scenes to beats.
