from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "scripts"))

import export_upload


def _browser_skip_reason() -> str | None:
    if not HAS_PIL:
        return "Pillow가 없어 건너뜁니다."
    if not HAS_PLAYWRIGHT:
        return "Playwright가 없어 건너뜁니다."
    try:
        with sync_playwright() as p:
            browser = export_upload._launch_browser(p)
            browser.close()
    except Exception as exc:
        return f"브라우저를 열 수 없어 건너뜁니다: {exc}"
    return None


def _write_animated_webp(path: Path, size: tuple[int, int] = (400, 300)) -> None:
    colors = [
        (230, 70, 70),
        (230, 160, 50),
        (80, 190, 90),
        (60, 140, 220),
        (140, 90, 210),
        (210, 90, 170),
    ]
    frames = [Image.new("RGB", size, color) for color in colors]
    frames[0].save(
        path,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=80,
        loop=0,
        quality=80,
        method=4,
    )


PAGE_HTML = """<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>테스트 상세페이지</title>
  <style>
    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; }
    #page { width: 860px; }
    section { width: 860px; margin: 0; padding: 0; overflow: hidden; }
    .s1 { height: 1000px; background: #f8f4ee; padding: 60px; font-size: 48px; }
    .s2 { height: 1200px; background: #e8eef5; padding: 60px; font-size: 48px; }
    .s3 { height: 800px; background: #1c2430; color: #fff; padding: 40px; }
    .s3 img { display: block; width: 600px; height: 450px; object-fit: cover; }
    .s4 { height: 900px; background: #eef5ec; padding: 60px; font-size: 48px; }
  </style>
</head>
<body>
  <main id="page" class="page">
    <section class="s1"><h1>첫 번째 정지 섹션</h1></section>
    <section class="s2"><p>두 번째 정지 섹션</p></section>
    <section class="s3">
      <p>세 번째 움직임 섹션</p>
      <img src="images/anim.webp" alt="움직임">
    </section>
    <section class="s4"><p>네 번째 정지 섹션</p></section>
  </main>
</body>
</html>
"""


class ExportUploadTests(unittest.TestCase):
    browser_skip_reason: str | None = None

    @classmethod
    def setUpClass(cls):
        cls.browser_skip_reason = _browser_skip_reason()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name) / "output" / "상품"
        self.output.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def _prepare_sample(self) -> None:
        (self.output / "images").mkdir(parents=True, exist_ok=True)
        (self.output / "thumbnails").mkdir(parents=True, exist_ok=True)
        _write_animated_webp(self.output / "images" / "anim.webp")
        Image.new("RGB", (1200, 1200), (240, 120, 80)).save(self.output / "thumbnails" / "01.png")
        Image.new("RGB", (800, 600), (80, 140, 230)).save(self.output / "thumbnails" / "02.png")
        (self.output / "page.html").write_text(PAGE_HTML, encoding="utf-8")

    def run_export(self) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = export_upload.main([str(self.output)])
        return code, buf.getvalue()

    def test_missing_page_html_returns_two(self):
        code, out = self.run_export()
        self.assertEqual(code, 2, out)
        self.assertIn("파일 오류:", out)

    def test_export_creates_expected_files_and_cleans_on_rerun(self):
        if self.browser_skip_reason:
            self.skipTest(self.browser_skip_reason)
        self._prepare_sample()

        code, out = self.run_export()
        self.assertEqual(code, 0, out)
        self.assertIn("완료:", out)

        export_dir = self.output / "업로드용"
        thumb_dir = export_dir / "대표이미지"
        detail_dir = export_dir / "상세페이지"

        thumb_names = sorted(p.name for p in thumb_dir.iterdir())
        self.assertEqual(thumb_names, ["01_대표이미지.jpg", "02_추가이미지.jpg"])
        for name in thumb_names:
            with Image.open(thumb_dir / name) as im:
                self.assertEqual(im.format, "JPEG")
                self.assertEqual(im.size, (1000, 1000))

        expected_details = ["01_섹션01-02.jpg", "02_섹션03_움직임.webp", "03_섹션04.jpg"]
        detail_names = sorted(p.name for p in detail_dir.iterdir())
        self.assertEqual(detail_names, expected_details)

        total_height = 0
        with Image.open(detail_dir / "01_섹션01-02.jpg") as im:
            self.assertEqual(im.width, 860)
            total_height += im.height
        with Image.open(detail_dir / "02_섹션03_움직임.webp") as im:
            self.assertEqual(im.format, "WEBP")
            self.assertGreater(getattr(im, "n_frames", 1), 1)
            self.assertEqual(im.width, 860)
            total_height += im.height
        with Image.open(detail_dir / "03_섹션04.jpg") as im:
            self.assertEqual(im.width, 860)
            total_height += im.height
        self.assertEqual(total_height, 1000 + 1200 + 800 + 900)

        order_file = export_dir / "순서.txt"
        self.assertTrue(order_file.is_file())
        order_text = order_file.read_text(encoding="utf-8")
        for name in expected_details:
            self.assertIn(name, order_text)

        # 옛 파일이 남지 않고 같은 결과로 다시 만들어지는지 확인한다.
        (export_dir / "old.txt").write_text("stale", encoding="utf-8")
        (detail_dir / "99_old.jpg").write_bytes(b"stale")
        code2, out2 = self.run_export()
        self.assertEqual(code2, 0, out2)
        self.assertFalse((export_dir / "old.txt").exists())
        self.assertEqual(sorted(p.name for p in detail_dir.iterdir()), expected_details)
        self.assertEqual(sorted(p.name for p in thumb_dir.iterdir()), thumb_names)


if __name__ == "__main__":
    unittest.main()
