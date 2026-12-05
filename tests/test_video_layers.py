import importlib.util
from pathlib import Path
import tempfile
import unittest
import shutil
import subprocess

path = Path(__file__).resolve().parents[1] / "tools" / "video_assets.py"
spec = importlib.util.spec_from_file_location("video_assets",path)
video = importlib.util.module_from_spec(spec)
spec.loader.exec_module(video)


class LayerTests(unittest.TestCase):
    def test_bad_opacity(self):
        with self.assertRaises(video.VideoError):
            video.validate_layers({"layers":[{"src":"x.mp4","opacity":2}]},320,180,24)

    def test_invalid_blend_geometry(self):
        with self.assertRaises(video.VideoError):
            video.validate_layers({"layers":[{"src":"x.mp4","blend":"screen","x":10}]},320,180,24)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_composite(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scene = {"frames":24,"layers":[
                {"kind":"pattern","pattern":"testsrc2"},
                {"kind":"pattern","pattern":"smptebars","opacity":0.5,"start":0.25,"width":160,"height":90,"x":80,"y":45}]}
            video.composite_layers(scene,{"width":320,"height":180,"fps":24},root,root/"work")
            self.assertNotIn("layers",scene)
            info = video.probe(scene["media"]["src"])
            self.assertAlmostEqual(float(info["format"]["duration"]),1.0,delta=0.1)
            self.assertEqual(info["streams"][0]["width"],320)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_screen(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scene = {"frames":8,"layers":[{"kind":"pattern","pattern":"testsrc2"},
                {"kind":"pattern","pattern":"rgbtestsrc","blend":"screen","opacity":0.5}]}
            video.composite_layers(scene,{"width":320,"height":180,"fps":24},root,root/"work")
            self.assertTrue(Path(scene["media"]["src"]).stat().st_size)


    def test_keyframe_validation(self):
        for keys in ({"x":[{"at":1,"value":0},{"at":0,"value":100}]},
                     {"opacity":[{"at":0,"value":2}]}, {"unknown":[]}):
            with self.assertRaises(video.VideoError):
                video.validate_layers({"layers":[{"kind":"solid","color":"#ffffff","keyframes":keys}]},320,180,24)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_animation_and_post_effects(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scene = {"frames":24,"layers":[
                {"kind":"solid","color":"#112233"},
                {"kind":"pattern","pattern":"testsrc2","width":160,"height":90,
                 "fade_in":0.15,"fade_out":0.2,"rotation":8,
                 "keyframes":{"x":[{"at":0,"value":0},{"at":0.8,"value":120,"ease":"smooth"}],
                              "opacity":[{"at":0,"value":0.3},{"at":0.8,"value":0.9}]}}
                ],"post_effects":["sharpen"]}
            video.composite_layers(scene,{"width":320,"height":180,"fps":24},root,root/"work")
            self.assertTrue(Path(scene["media"]["src"]).stat().st_size)
