import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from vector_frames import generate, shape, svg


class VectorTests(unittest.TestCase):
    def test_interpolation_and_visibility(self):
        self.assertIn('x="5"', shape({"kind": "rect", "x": 10, "from": {"x": 0}}, 50))
        self.assertEqual(shape({"kind": "text", "visible_start_percent": 50}, 49), "")
        self.assertIn("&lt;foo&gt;", shape({"kind": "text", "value": "<foo>"}, 0))

    def test_shape_kinds(self):
        for kind in ("rect", "circle", "text", "line", "arrow", "axes", "plot", "polyline", "latex_image"):
            with self.subTest(kind=kind):
                ET.fromstring(svg({"elements": [{"kind": kind}]}, 640, 360, 50))

    def test_timeline_cache(self):
        timeline = {"width": 640, "height": 360, "scenes": [
            {"frames": 300, "start_frame": 0, "elements": [{"kind": "rect", "x": 100, "from": {"x": 0}}]},
            {"frames": 1, "start_frame": 300, "background": "navy"},
        ]}
        with tempfile.TemporaryDirectory() as work:
            self.assertEqual(generate(timeline, work), (301, 102))
            paths = sorted(Path(work).glob("frame-*.svg"))
            self.assertEqual(len(paths), 301)
            self.assertEqual(paths[0].read_bytes(), paths[1].read_bytes())
            self.assertIn('x="100"', paths[299].read_text())
            self.assertIn("#101c34", paths[300].read_text())
            for path in paths:
                ET.parse(path)

    def test_transparent_media_background(self):
        self.assertNotIn('width="100%"', svg({"media": {}}, 640, 360, 0))


if __name__ == "__main__":
    unittest.main()
