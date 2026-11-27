import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from raster_frames import frame_path, render_frames, worker_count


class RasterTests(unittest.TestCase):
    def test_worker_count(self):
        self.assertGreaterEqual(worker_count(), 1)
        self.assertLessEqual(worker_count(), 8)
        self.assertEqual(worker_count("1"), 1)
        for invalid in ("0", "65", "bad"):
            with self.assertRaises(ValueError):
                worker_count(invalid)

    def test_numbering_dedup_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            executable = work / "converter"
            executable.write_text(
                f"#!{sys.executable}\n"
                "import sys\nfrom pathlib import Path\n"
                "data = Path(sys.argv[3]).read_bytes()\n"
                "if data == b'fail': sys.exit(9)\n"
                "Path(sys.argv[2]).write_bytes(data)\n"
            )
            executable.chmod(0o755)
            values = [b'first', b'second', b'first', b'third', b'second']
            for i, value in enumerate(values):
                frame_path(work, i, "svg").write_bytes(value)
            self.assertEqual(render_frames(work, str(executable), len(values), 3), 3)
            for i, value in enumerate(values):
                self.assertEqual(frame_path(work, i, "png").read_bytes(), value)
            self.assertEqual(frame_path(work, 0, "png").stat().st_ino,
                             frame_path(work, 2, "png").stat().st_ino)
            with self.assertRaises(FileNotFoundError):
                render_frames(work, str(executable), len(values) + 1, 2)
            frame_path(work, 5, "svg").write_bytes(b'fail')
            with self.assertRaises(RuntimeError):
                render_frames(work, str(executable), 6, 2)


if __name__ == "__main__":
    unittest.main()
