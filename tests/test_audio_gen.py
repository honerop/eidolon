import importlib.util
from pathlib import Path
import tempfile
import unittest
import wave

path = Path(__file__).resolve().parents[1] / "tools" / "audio_gen.py"
spec = importlib.util.spec_from_file_location("audio_gen", path)
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


class AudioTests(unittest.TestCase):
    def test_deterministic_wave(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d)/"a.wav", Path(d)/"b.wav"
            cfg = {"duration":1,"bpm":120,"seed":42,"events":[{"kind":"impact","at":0.5}]}
            info = audio.synthesize(cfg,a)
            audio.synthesize(cfg,b)
            self.assertEqual(a.read_bytes(),b.read_bytes())
            self.assertEqual(info["beats"],[0.0,0.5])
            with wave.open(str(a)) as w:
                self.assertEqual(w.getframerate(),48000)
                self.assertEqual(w.getnchannels(),2)
                self.assertEqual(w.getnframes(),48000)
                self.assertNotEqual(w.readframes(48000),bytes(192000))

    def test_validation(self):
        for config in ({"bpm":0},{"preset":"bogus"},{"events":[{"kind":"invalid"}]}):
            with self.assertRaises(audio.AudioError):
                audio.validate(dict(config,duration=1))

    def test_timeline(self):
        self.assertEqual(audio.timeline_duration({"fps":24,"scenes":[{"frames":12},{"duration":2}]}),2.5)


    def test_hardstyle_drop(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)/"hardstyle.wav"
            cfg = {"duration":2,"bpm":180,"preset":"hardstyle","drop_beat":3,"drive":1}
            info = audio.synthesize(cfg,target)
            self.assertEqual(info["drop_second"],1.0)
            self.assertEqual(info["channels"],2)
            with wave.open(str(target)) as w:
                self.assertEqual(w.getnframes(),96000)

    def test_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)/"legacy.wav"
            audio.synthesize({"duration":0.2,"engine":"legacy"},target)
            with wave.open(str(target)) as w:
                self.assertEqual(w.getframerate(),24000)
                self.assertEqual(w.getnchannels(),1)
