#!/usr/bin/env python3
"""Deterministic, offline music and sound effects for Eidolon."""
import argparse
from array import array
import json
import math
from pathlib import Path
import random
import sys
import wave

RATE = 24000
TAU = math.tau
PRESETS = {"cinematic", "pulse", "ambient"}
KINDS = {"impact", "riser", "kick", "snare", "hat", "bass", "whoosh"}


class AudioError(Exception):
    pass


def number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise AudioError(f"{name} must be a number in [{low}, {high}]")
    return float(value)


def validate(spec, default_duration=None):
    if not isinstance(spec, dict):
        raise AudioError("Generated music must be an object")
    if spec.get("type", "procedural") != "procedural":
        raise AudioError("Music type must be procedural")
    preset = spec.get("preset", "cinematic")
    if not isinstance(preset, str) or preset not in PRESETS:
        raise AudioError("Unknown music preset")
    bpm = number(spec.get("bpm", 120), "bpm", 40, 240)
    seed = spec.get("seed", 7)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise AudioError("seed must be an integer")
    duration = number(spec.get("duration", default_duration), "duration", 0.1, 180)
    for field in ("bass", "drums", "pad"):
        number(spec.get(field, 0.7), field, 0, 1)
    events = spec.get("events", [])
    if not isinstance(events, list) or len(events) > 200:
        raise AudioError("events must be an array of at most 200 sounds")
    for event in events:
        if not isinstance(event, dict) or not isinstance(event.get("kind"), str) or event["kind"] not in KINDS:
            raise AudioError("Unknown sound event")
        number(event.get("at", 0), "event.at", 0, duration)
        number(event.get("duration", 0.5), "event.duration", 0.02, 10)
        number(event.get("gain", 0.7), "event.gain", 0, 1)
        number(event.get("frequency", 55), "event.frequency", 20, 2000)
    return preset, bpm, seed, duration


def timeline_duration(project):
    fps = project.get("fps", 30)
    if isinstance(fps, bool) or not isinstance(fps, int) or fps <= 0:
        raise AudioError("fps must be a positive integer")
    frames = 0
    for scene in project.get("scenes", []):
        if not isinstance(scene, dict):
            raise AudioError("scene must be an object")
        count = scene.get("frames", fps * scene.get("duration", 4))
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            raise AudioError("scene length must be a positive integer")
        frames += count
    return frames / fps


def synthesize(spec, output, default_duration=None):
    preset, bpm, seed, duration = validate(spec, default_duration)
    n = round(duration * RATE)
    samples = array("f", [0.0]) * n
    rng = random.Random(seed)
    sin, exp = math.sin, math.exp
    beat = 60 / bpm

    def add(kind, at, length, gain, frequency=55):
        start = round(at * RATE)
        count = min(round(length * RATE), n - start)
        if count <= 0 or gain == 0:
            return
        previous = 0.0
        for i in range(count):
            t = i / RATE
            u = min(1.0, t / length)
            attack = min(1.0, t / 0.005)
            release = min(1.0, (length - t) / 0.035)
            if kind == "kick":
                phase = TAU * (45*t + 105*(1-exp(-35*t))/35)
                val = sin(phase)*exp(-9*t)
            elif kind in ("snare", "hat"):
                noise = rng.uniform(-1,1)
                high = noise - previous
                previous = noise
                val = (high*0.55 + (sin(TAU*170*t)*0.25 if kind == "snare" else 0))*exp(-(16 if kind == "snare" else 45)*t)
            elif kind == "bass":
                phase = TAU*frequency*t
                val = (sin(phase)+0.23*sin(2*phase)+0.11*sin(3*phase))*exp(-1.6*t)
            elif kind == "impact":
                noise = rng.uniform(-1,1)
                val = (0.72*sin(TAU*(32*t+55*(1-exp(-5*t))/5)) + 0.28*noise)*exp(-4*t)
            elif kind in ("riser","whoosh"):
                noise = rng.uniform(-1,1)
                previous = 0.85*previous+0.15*noise
                sweep = u if kind == "riser" else sin(math.pi*u)
                val = (0.55*previous+0.22*sin(TAU*(frequency*t+300*t*t/length)))*sweep
            else:
                val = (sin(TAU*frequency*t)+0.34*sin(TAU*frequency*1.003*t)+0.18*sin(TAU*2*frequency*t))*0.5
                attack = min(1.0,t/0.18)
                release = min(1.0,(length-t)/0.28)
            samples[start+i] += gain*val*attack*release

    bass = spec.get("bass", 0.7)
    drums = spec.get("drums", 0.7)
    pad = spec.get("pad", 0.7)
    roots = (55.0, 43.6535, 65.4064, 49.0)
    beats = math.ceil(duration / beat)
    for step in range(beats):
        at = step * beat
        root = roots[(step // 4) % len(roots)]
        intensity = 0.65 + 0.35*min(1.0, at/max(0.1,duration*0.7))
        if preset != "ambient":
            if preset == "pulse" or step % 4 in (0,2):
                add("kick",at,0.36,drums*0.85*intensity)
            if step % 4 in (1,3):
                add("snare",at,0.21,drums*0.48*intensity)
            for offset in (0, beat/2):
                add("hat",at+offset,0.09,drums*0.17*intensity)
            add("bass",at,beat*0.88,bass*0.43,root*(2 if step%4==3 else 1))
        if step % 4 == 0:
            for ratio in (2, 2*2**(3/12), 2*2**(7/12)):
                add("pad",at,4*beat,pad*0.14,root*ratio)
            if preset == "cinematic" and step % 8 == 0:
                add("impact",at,0.95,drums*0.65)
            if preset == "cinematic" and step >= 4:
                add("riser",max(0,at-beat),beat,drums*0.24,100)
    for e in spec.get("events", []):
        add(e["kind"],e.get("at",0),e.get("duration",0.5),e.get("gain",0.7),e.get("frequency",55))
    peak = max((abs(x) for x in samples),default=0)
    scale = min(1.0,0.92/max(peak,1e-9))
    fade = max(1,min(round(RATE*0.06),n//2))
    pcm = array("h",(round(32767*x*scale*min(1.0,i/fade,(n-1-i)/fade)) for i,x in enumerate(samples)))
    if sys.byteorder != "little":
        pcm.byteswap()
    output = Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with wave.open(str(output),"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return {"path":str(output),"duration":n/RATE,"bpm":bpm,"sample_rate":RATE,
            "beats":[round(i*beat,6) for i in range(beats)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command",required=True)
    g = sub.add_parser("generate",help="Render a procedural soundtrack spec to WAV")
    g.add_argument("spec",type=Path)
    g.add_argument("output",type=Path)
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        print(json.dumps(synthesize(spec,args.output),indent=2))
        return 0
    except (AudioError,ValueError,OSError) as exc:
        print("eidolon audio: "+str(exc),file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
