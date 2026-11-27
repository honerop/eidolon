import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from raster_frames import rasterize, worker_count


class RasterTests(unittest.TestCase):
    def test_worker_count(self):
        self.assertEqual(worker_count("1"), 1)
        self.assertEqual(worker_count("12"), 12)
        with self.assertRaises(ValueError):
            worker_count("0")
        with self.assertRaises(ValueError):
            worker_count("invalid")

    def test_parallel_deduplication_preserves_order(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            contents = [b"first", b"second", b"first", b"third", b"second"]
            for i, data in enumerate(contents):
                (folder / f"frame-{i:06d}.svg").write_bytes(data)

            def fake_converter(args, check):
                self.assertTrue(check)
                Path(args[2]).write_bytes(Path(args[3]).read_bytes())

            with patch("raster_frames.subprocess.run", side_effect=fake_converter) as run:
                stats = rasterize(folder, len(contents), "mock-rsvg", 3)
                self.assertEqual(run.call_count, 3)
            self.assertEqual(stats["unique"], 3)
            self.assertEqual(stats["workers"], 3)
            for i, data in enumerate(contents):
                self.assertEqual((folder / f"frame-{i:06d}.png").read_bytes(), data)

    def test_converter_failure_propagates(self):
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "frame-000000.svg").write_text("<svg/>")
            with patch("raster_frames.subprocess.run",
                       side_effect=subprocess.CalledProcessError(1, ["mock-rsvg"])):
                with self.assertRaises(subprocess.CalledProcessError):
                    rasterize(work, 1, "mock-rsvg", 2)

    def test_missing_frame_is_an_error(self):
        with tempfile.TemporaryDirectory() as work:
            with self.assertRaises(FileNotFoundError):
                rasterize(work, 1, "mock-rsvg", 2)


if __name__ == "__main__":
    unittest.main()
