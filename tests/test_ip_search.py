from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "ip"))

import drawings
import kipris
import search


SAMPLE_KEY = "FAKE_SEARCH_KEY_777"


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200) -> None:
        self._buf = io.BytesIO(body)
        self.status = status

    def read(self, amt: int = -1) -> bytes:
        return self._buf.read(amt)

    def getcode(self) -> int:
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeOpener:
    def __init__(self, outcomes) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[str] = []

    def open(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.requests.append(url)
        item = self.outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _xml_design(total: int, items: list[tuple[str, str, str, str]]) -> bytes:
    rows = []
    for app_no, article, status, url in items:
        rows.append(
            f"<item><applicationNumber>{app_no}</applicationNumber>"
            f"<articleName>{article}</articleName><applicationStatus>{status}</applicationStatus>"
            f"<imagePathLarge>{url}</imagePathLarge></item>"
        )
    return (
        f"<response><header><resultCode>00</resultCode><successYN>Y</successYN></header>"
        f"<body><items>{''.join(rows)}</items></body><count><totalCount>{total}</totalCount></count></response>"
    ).encode("utf-8")


def _png_bytes(color=(100, 140, 200)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (60, 60), color).save(buf, format="PNG")
    return buf.getvalue()


class SearchAndDrawingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workdir = self.root / "output" / "ip" / "2026-12-18-sample"
        self.usage = self.root / "output" / "ip" / "usage.json"

    def tearDown(self):
        self.temp.cleanup()

    def _run_search(self, argv, *, env=None, opener=None):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = search.main(
                argv, root=self.root, env={} if env is None else env,
                opener=opener, usage_path=self.usage, month="2026-12",
            )
        return code, buf.getvalue()

    def test_check_key_missing_and_present(self):
        opener = FakeOpener([])
        code, out = self._run_search(["--check-key"], env={}, opener=opener)
        self.assertEqual(code, 2)
        self.assertIn("guide/ip-check.md", out)
        self.assertEqual(len(opener.requests), 0)

        code2, out2 = self._run_search(["--check-key"], env={"KIPRIS_API_KEY": SAMPLE_KEY}, opener=opener)
        self.assertEqual(code2, 0)
        self.assertNotIn(SAMPLE_KEY, out2)
        self.assertEqual(len(opener.requests), 0)

    def test_max_calls_exceeded_sends_zero_requests(self):
        opener = FakeOpener([FakeResponse(_xml_design(0, []))])
        code, out = self._run_search(
            [str(self.workdir), "--design", "후프", "--design", "훌라후프", "--patent", "후프", "--max-calls", "2"],
            env={"KIPRIS_API_KEY": SAMPLE_KEY},
            opener=opener,
        )
        self.assertEqual(code, 1)
        self.assertIn("상한", out)
        self.assertEqual(len(opener.requests), 0)
        self.assertFalse(self.usage.exists())

    def test_search_merge_truncation_and_usage_accumulation(self):
        xml1 = _xml_design(520, [("3020230001", "훌라후프", "등록", "http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=1")])
        xml2 = _xml_design(1, [("3020230002", "스마트후프", "출원", "http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=2")])
        opener1 = FakeOpener([FakeResponse(xml1), FakeResponse(xml2)])
        code, out = self._run_search(
            [str(self.workdir), "--design", "훌라후프", "--design", "후프"],
            env={"KIPRIS_API_KEY": SAMPLE_KEY},
            opener=opener1,
        )
        self.assertEqual(code, 0)
        self.assertIn("잘림", out)
        self.assertIn("무료 월 1,000건", out)
        self.assertEqual(kipris.read_usage(self.usage)["2026-12"], 2)

        # Second run overwrites '후프' and keeps '훌라후프'
        xml2_updated = _xml_design(2, [("3020230009", "새후프", "등록", "http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=9")])
        opener2 = FakeOpener([FakeResponse(xml2_updated)])
        code2, _ = self._run_search(
            [str(self.workdir), "--design", "후프"],
            env={"KIPRIS_API_KEY": SAMPLE_KEY},
            opener=opener2,
        )
        self.assertEqual(code2, 0)
        self.assertEqual(kipris.read_usage(self.usage)["2026-12"], 3)

        saved = json.loads((self.workdir / "design.json").read_text(encoding="utf-8"))
        by_q = {row["query"]: row for row in saved["queries"]}
        self.assertEqual(set(by_q.keys()), {"훌라후프", "후프"})
        self.assertTrue(by_q["훌라후프"]["truncated"])
        self.assertEqual(by_q["후프"]["items"][0]["applicationNumber"], "3020230009")

    def test_drawings_downloads_dedups_skips_existing_and_hides_urls(self):
        self.workdir.mkdir(parents=True, exist_ok=True)
        design_data = {
            "kind": "design",
            "queries": [
                {
                    "query": "후프",
                    "ok": True,
                    "reason": "",
                    "total": 4,
                    "items": [
                        {"applicationNumber": "3001", "articleName": "후프A", "applicationStatus": "등록", "status": "registered", "imageUrl": "http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=1"},
                        {"applicationNumber": "3001", "articleName": "후프A", "applicationStatus": "등록", "status": "registered", "imageUrl": "http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=1"},
                        {"applicationNumber": "3002", "articleName": "후프B", "applicationStatus": "출원", "status": "pending", "imageUrl": "https://bad.example.com/secret?token=abc"},
                        {"applicationNumber": "3003", "articleName": "후프C", "applicationStatus": "거절", "status": "dead", "imageUrl": "http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=3"},
                    ],
                }
            ],
        }
        (self.workdir / "design.json").write_text(json.dumps(design_data, ensure_ascii=False), encoding="utf-8")
        # Pre-create 3001.png so it is skipped.
        (self.workdir / "drawings").mkdir()
        (self.workdir / "drawings" / "3001.png").write_bytes(_png_bytes((200, 100, 100)))

        opener = FakeOpener([FakeResponse(_png_bytes((100, 200, 100)))])
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = drawings.main(
                [str(self.workdir), "--dead", "1"],
                root=self.root, opener=opener, usage_path=self.usage, month="2026-12",
            )
        out = buf.getvalue()
        self.assertEqual(code, 0)
        # 3001 skipped, 3002 rejected before network (bad host), 3003 downloaded (1 request).
        self.assertEqual(len(opener.requests), 1)
        self.assertTrue((self.workdir / "drawings" / "3003.png").is_file())
        self.assertTrue((self.workdir / "sheet-1.png").is_file())
        self.assertIn("3002", out)
        self.assertIn("허용되지 않은 주소", out)
        self.assertNotIn("bad.example.com", out)
        self.assertNotIn("token=abc", out)


if __name__ == "__main__":
    unittest.main()
