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
PRESETS = {"cinematic", "pulse", "ambient", "rave", "hardstyle", "phonk"}
KINDS = {"impact", "riser", "kick", "snare", "hat", "bass", "whoosh", "lead", "crash", "clap"}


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
    engine = spec.get("engine", "v2")
    if engine not in ("v2", "legacy"):
        raise AudioError("engine must be v2 or legacy")
    if engine == "legacy" and preset not in ("cinematic", "pulse", "ambient"):
        raise AudioError("legacy engine supports cinematic, pulse and ambient")
    for field, default in (("drive", .65), ("lead", .7), ("width", .8), ("ducking", .65), ("swing", 0)):
        number(spec.get(field, default), field, 0, 1)
    if "drop_beat" in spec:
        number(spec["drop_beat"], "drop_beat", 0, duration * bpm / 60)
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


def synthesize_legacy(spec, output, default_duration=None):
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



def synthesize_v2(spec, output, default_duration=None):
    """48 kHz stereo subtractive/FM synthesizer, sequencer and bus mixer."""
    import numpy as np
    preset, bpm, seed, duration = validate(spec, default_duration)
    rate = 48000
    n = round(duration * rate)
    beat = 60 / bpm
    beats = math.ceil(duration / beat)
    rng = np.random.default_rng(seed % (2**64))
    rhythm = np.zeros((n, 2), dtype=np.float32)
    harmony = np.zeros_like(rhythm)
    duck = np.ones(n, dtype=np.float32)
    drive = spec.get("drive", .65)
    lead = spec.get("lead", .7)
    width = spec.get("width", .8)
    swing = spec.get("swing", 0)
    bass = spec.get("bass", .7)
    drums = spec.get("drums", .7)
    pad = spec.get("pad", .7)
    drop = spec.get("drop_beat", 4 if beats >= 12 and preset != "ambient" else 0)
    sine = np.sin
    exp = np.exp

    def oscillator(frequency, t, brightness=1):
        phase = TAU * frequency * t
        # Finite harmonics avoid most aliasing of naive saw oscillators.
        max_h = max(1, min(8, int(rate*.45/max(frequency, 1))))
        result = sine(phase)
        for h in range(2, max_h+1):
            result += sine(h*phase) * brightness**(h-1)/h
        return result * .65

    def add(kind, at, length, gain, frequency=55, pan=0):
        start = round(at * rate)
        size = min(round(length * rate), n-start)
        if size <= 0 or gain <= 0:
            return
        t = np.arange(size,dtype=np.float32)/rate
        u = t/length
        attack = np.minimum(1,t/.003)
        release = np.clip((length-t)/.018,0,1)
        is_music = kind in ("bass","lead","pad")
        if kind == "kick":
            phase = TAU*(43*t+140*(1-exp(-46*t))/46)
            raw = sine(phase)*exp(-4.6*t)
            if preset in ("hardstyle","rave"):
                raw = np.tanh(raw*(2.5+8*drive))
                raw *= exp(-2.8*t)
            click = rng.uniform(-1,1,size).astype(np.float32)*exp(-145*t)*.16
            signal = raw+click
            if spec.get("ducking",.65) > 0:
                curve = 1-spec.get("ducking",.65)*exp(-t/max(.055,beat*.36))
                duck[start:start+size] = np.minimum(duck[start:start+size],curve)
        elif kind in ("snare","clap","hat","crash"):
            noise = rng.uniform(-1,1,size).astype(np.float32)
            high = np.diff(noise,prepend=0).astype(np.float32)*.65
            if kind == "snare":
                signal = (high*.65+sine(TAU*(185*t-35*t*t))*.35)*exp(-12*t)
            elif kind == "clap":
                bursts = sum(exp(-np.maximum(0,t-offset)*30)*(t>=offset) for offset in (0,.013,.028))
                signal = high*bursts*.4*exp(-5*t)
            else:
                metal = sum(sine(TAU*f*t) for f in (3113,4783,6577,8029))*.12
                signal = (high*.6+metal)*exp(-(42 if kind=="hat" else 3.2)*t)
        elif kind == "bass":
            raw = oscillator(frequency,t,.8)+sine(TAU*frequency*t)*.9
            signal = np.tanh(raw*(1+6*drive))*.78*exp(-.9*t)
            if preset == "hardstyle":
                signal *= .8+.2*sine(TAU*9*t)
        elif kind == "lead":
            if preset == "phonk":
                phase = TAU*frequency*t
                signal = sine(phase+2.6*sine(phase*1.48)*exp(-12*t))*exp(-5*t)
                signal += .28*sine(phase*2.7)*exp(-9*t)
            else:
                signal = (oscillator(frequency,t,.74)+.55*oscillator(frequency*1.006,t,.65)+.55*oscillator(frequency*.994,t,.65))/2
                signal = np.tanh(signal*(1.4+drive*2))*exp(-1.6*t)
            attack = np.minimum(1,t/.012)
        elif kind == "pad":
            signal = (oscillator(frequency,t,.35)+.5*oscillator(frequency*1.004,t,.45)+.5*oscillator(frequency*.996,t,.45))*.45
            attack = np.minimum(1,t/.15)
            release = np.clip((length-t)/.22,0,1)
        elif kind == "impact":
            signal = (sine(TAU*(30*t+65*(1-exp(-8*t))/8))*.78+rng.uniform(-1,1,size)*.22)*exp(-3.2*t)
            signal = np.tanh(signal*(1+drive*3))
        else:
            noise = rng.uniform(-1,1,size).astype(np.float32)
            high = np.diff(noise,prepend=0).astype(np.float32)*.45
            env = np.minimum(1,u)**1.8 if kind=="riser" else sine(np.pi*np.minimum(1,u))
            signal = (high*.65+sine(TAU*(frequency*t+380*t*t/length))*.28)*env
        signal = (signal*gain*attack*release).astype(np.float32)
        pan = float(np.clip(pan*width,-1,1))
        bus = harmony if is_music else rhythm
        bus[start:start+size,0] += signal*math.sqrt((1-pan)/2)
        bus[start:start+size,1] += signal*math.sqrt((1+pan)/2)

    # A minor progression, with a different rhythm and voice for each preset.
    roots = (55.,43.6535,65.4064,49.)
    motif = (0,7,12,10,7,3,7,15,12,7,3,10,7,12,15,10)
    for step in range(beats):
        at = step*beat
        root = roots[(step//4)%4]
        bar_pos = step%4
        active = step>=drop
        final_fill = active and step%16==15
        energy = 1 if active else .33
        if preset != "ambient":
            if (active and preset in ("pulse","rave","hardstyle")) or (preset=="phonk" and bar_pos in (0,2)) or bar_pos in (0,2):
                add("kick",at,beat*.96,drums*.92*energy)
            if bar_pos in (1,3):
                add("clap" if preset in ("rave","hardstyle") else "snare",at,.25,drums*.57*energy)
            if active:
                for j in range(4 if final_fill or preset=="phonk" else 2):
                    div = 4 if final_fill or preset=="phonk" else 2
                    offset = (j+(swing*.3 if j%2 else 0))*beat/div
                    add("hat",at+offset,.09,drums*(.16 if j%2 else .26),pan=(-.55 if j%2 else .55))
                if preset in ("hardstyle","rave"):
                    add("bass",at+beat*.48,beat*.49,bass*.75,root)
                else:
                    add("bass",at,beat*.85,bass*.72,root*(2 if bar_pos==3 else 1))
                if final_fill:
                    for j in (1,2,3):
                        add("snare",at+j*beat/4,.12,drums*.33*j/3)
            div = 4 if preset=="phonk" and active else 2
            for j in range(div):
                idx = (step*div+j)%len(motif)
                frequency = root*(8 if preset=="phonk" else 4)*2**(motif[idx]/12)
                if active or (bar_pos==0 and j==0):
                    add("lead",at+j*beat/div,beat/div*.87,lead*.4*energy,frequency,pan=.35*(-1 if j%2 else 1))
        if bar_pos==0:
            for j, semitone in enumerate((0,3,7,12)):
                add("pad",at,4*beat,pad*.14,root*2*2**(semitone/12),pan=(-.7,.7,-.35,.35)[j])
        if active and step%8==0 and preset!="ambient":
            add("impact",at,1.1,drums*.65)
            add("crash",at,1.25,drums*.23,pan=.5)

    if drop>0 and preset!="ambient":
        add("riser",max(0,(drop-2)*beat),min(2,drop)*beat,drums*.65,120,pan=.25)
        add("impact",drop*beat,1.2,drums*.9)
        add("crash",drop*beat,1.4,drums*.42,pan=-.3)
    for e in spec.get("events",[]):
        add(e["kind"],e.get("at",0),e.get("duration",.5),e.get("gain",.7),e.get("frequency",55))

    # Cross-channel tempo delays on synths, then kick-driven sidechain.
    for delay,gain in ((beat*.75,.16),(beat*1.5,.075)):
        shift = round(delay*rate)
        if 0<shift<n:
            harmony[shift:] += harmony[:-shift,::-1].copy()*gain*width
    harmony *= duck[:,None]
    rhythm += harmony
    del harmony,duck
    # Soft-clipping provides loudness while preserving transients.
    np.multiply(rhythm,1.15+drive*1.7,out=rhythm)
    np.tanh(rhythm,out=rhythm)
    peak = float(np.max(np.abs(rhythm)))
    if peak>0:
        rhythm *= .94/peak
    fade = min(round(rate*.02),n//2)
    if fade:
        ramp = np.linspace(0,1,fade,dtype=np.float32)
        rhythm[:fade] *= ramp[:,None]
        rhythm[-fade:] *= ramp[::-1,None]
    pcm = (rhythm*32767).astype("<i2")
    output = Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with wave.open(str(output),"wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return {"path":str(output),"duration":n/rate,"bpm":bpm,"sample_rate":rate,
            "channels":2,"engine":"v2","drop_second":round(drop*beat,6),
            "beats":[round(i*beat,6) for i in range(beats)]}


def synthesize(spec, output, default_duration=None):
    if isinstance(spec,dict) and spec.get("engine")=="legacy":
        return synthesize_legacy(spec,output,default_duration)
    return synthesize_v2(spec,output,default_duration)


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
