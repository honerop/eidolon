import importlib.util
import pathlib
import tempfile
import shutil
import subprocess
import unittest
from unittest.mock import patch

path = pathlib.Path(__file__).resolve().parents[1] / "tools" / "video_assets.py"
spec = importlib.util.spec_from_file_location("video_assets", path)
video = importlib.util.module_from_spec(spec)
spec.loader.exec_module(video)


class VideoTests(unittest.TestCase):
    def test_allowed_urls(self):
        for url in ("https://youtu.be/abc", "https://www.youtube.com/watch?v=abc", "https://x.com/u/status/1"):
            self.assertTrue(video.allowed_url(url))
        for url in ("http://x.com/a", "https://x.com.evil.example/a", "https://evil.example/x.com"):
            self.assertFalse(video.allowed_url(url))

    def test_invalid_edits(self):
        for opts in ({"trim":[3,2]}, {"speed":0}, {"effects":["unknown"]}, {"speed":True}):
            with self.assertRaises(video.VideoError):
                video.validate({"src":"a.mp4", **opts})

    def test_local_no_edit(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "a.mp4").touch()
            media = {"kind":"video", "src":"a.mp4"}
            self.assertIsNone(video.prepare_video(media, root, root/"work"))
            self.assertEqual(media["src"], str(root/"a.mp4"))

    def test_search_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            media = {"kind":"video", "search":"robot", "result":0}
            url = "https://youtu.be/abc"
            with patch.object(video,"search",return_value=[{"url":url}]), patch.object(video,"download",return_value=(root/"cached.mp4",{"source_url":url})):
                meta = video.prepare_video(media, root, root/"work")
            self.assertEqual(meta["query"],"robot")
            self.assertNotIn("search",media)


    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_real_trim_speed_and_grade(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            source = root / "source.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
                            "testsrc2=size=128x72:rate=30:duration=4",
                            "-c:v","libx264",str(source)], check=True)
            media = {"kind":"video","src":str(source),"trim":[1,3],
                     "speed":2,"effects":["monochrome","grain"]}
            video.prepare_video(media,root,root/"work")
            info = video.probe(media["src"])
            self.assertAlmostEqual(float(info["format"]["duration"]),1.0,delta=0.15)
            self.assertEqual(info["streams"][0]["codec_name"],"h264")
            self.assertNotIn("trim",media)


    def test_remote_trim_downloads_only_requested_range(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            source = root / "segment.mp4"
            source.touch()
            url = "https://youtu.be/abc"
            media = {"kind":"video", "src":url, "trim":[5,8]}
            def fake_run(args, **kwargs):
                pathlib.Path(args[-1]).touch()
                pathlib.Path(args[-1]).write_bytes(b"fake")
                self.assertEqual(args[args.index("-ss")+1], "0")
                self.assertIn("trim=duration=3", args[args.index("-vf")+1])
            with patch.object(video,"download",return_value=(source,{"source_url":url})) as dl, patch.object(video,"run",side_effect=fake_run):
                video.prepare_video(media,root,root/"work")
            dl.assert_called_once_with(url,section=[5,8])
