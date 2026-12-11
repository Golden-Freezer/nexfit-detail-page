from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "scripts"))

import motion


def _make_sample_png(path: Path, size: tuple[int, int], bg: tuple[int, int, int], accent: tuple[int, int, int]) -> None:
    im = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(im)
    w, h = size
    draw.rectangle([w // 4, h // 4, (w * 3) // 4, (h * 3) // 4], fill=accent)
    im.save(path, format="PNG")


@unittest.skipUnless(HAS_PIL, "Pillow가 없어 건너뜁니다.")
class MotionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name) / "output" / "상품"
        self.images = self.output / "images"
        self.images.mkdir(parents=True)
        _make_sample_png(self.images / "a.png", (1200, 900), (220, 80, 60), (255, 220, 180))
        _make_sample_png(self.images / "b.png", (1200, 900), (50, 120, 210), (190, 230, 255))

    def tearDown(self):
        self.temp.cleanup()

    def run_motion(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = motion.main(argv)
        return code, buf.getvalue()

    def assert_valid_webp(self, rel_path: str, expected_ratio: float) -> None:
        out_path = self.output / rel_path
        self.assertTrue(out_path.is_file(), f"결과 파일이 없습니다: {out_path}")
        self.assertLessEqual(out_path.stat().st_size, 5 * 1024 * 1024)
        with Image.open(out_path) as im:
            self.assertEqual(im.format, "WEBP")
            self.assertGreater(getattr(im, "n_frames", 1), 1)
            w, h = im.size
            self.assertLessEqual(max(w, h), 1000)
            self.assertAlmostEqual(w / h, expected_ratio, places=2)

    def test_zoom_pan_fade_succeed(self):
        cases = [
            ("zoom", "images/out-zoom.webp", ["images/a.png"]),
            ("pan", "images/out-pan.webp", ["images/a.png"]),
            ("fade", "images/out-fade.webp", ["images/a.png", "images/b.png"]),
        ]
        for effect, target, sources in cases:
            with self.subTest(effect=effect):
                argv = ["make", str(self.output), target, "--effect", effect, *sources]
                code, out = self.run_motion(argv)
                self.assertEqual(code, 0, out)
                self.assertIn(f"완료: {target}", out)
                self.assert_valid_webp(target, 1200 / 900)

    def test_invalid_inputs_return_one(self):
        cases = [
            ("photos_source", ["make", str(self.output), "images/out.webp", "--effect", "zoom", "photos/a.png"]),
            ("png_target", ["make", str(self.output), "images/out.png", "--effect", "zoom", "images/a.png"]),
            ("dotdot_path", ["make", str(self.output), "images/../out.webp", "--effect", "zoom", "images/a.png"]),
            ("backslash_path", ["make", str(self.output), "images\\out.webp", "--effect", "zoom", "images/a.png"]),
            ("zoom_two_sources", ["make", str(self.output), "images/out.webp", "--effect", "zoom", "images/a.png", "images/b.png"]),
            ("fade_one_source", ["make", str(self.output), "images/out.webp", "--effect", "fade", "images/a.png"]),
        ]
        for label, argv in cases:
            with self.subTest(case=label):
                code, out = self.run_motion(argv)
                self.assertEqual(code, 1, out)
                self.assertIn("검사 실패:", out)

    def test_missing_source_returns_two(self):
        code, out = self.run_motion(
            ["make", str(self.output), "images/out.webp", "--effect", "zoom", "images/missing.png"]
        )
        self.assertEqual(code, 2, out)
        self.assertIn("파일 오류:", out)


if __name__ == "__main__":
    unittest.main()
