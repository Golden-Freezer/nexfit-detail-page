import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import quote


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "ip"))

import kipris


SAMPLE_KEY = "FAKE+KEY/WITH=CHARS_999"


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


def _make_png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (20, 20), (120, 160, 210)).save(buf, format="PNG")
    return buf.getvalue()


DESIGN_OK_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<response>
  <header><resultCode>00</resultCode><successYN>Y</successYN></header>
  <body>
    <items>
      <item>
        <applicationNumber>3020230011111</applicationNumber>
        <registrationNumber>3012345670000</registrationNumber>
        <articleName>\xed\x9b\x8c\xeb\x9d\xbc\xed\x9b\x84\xed\x94\x84</articleName>
        <applicationStatus>\xeb\x93\xb1\xeb\xa1\x9d</applicationStatus>
        <applicantName>\xed\x85\x8c\xec\x8a\xa4\xed\x8a\xb8\xec\x82\xac</applicantName>
        <applicationDate>20230101</applicationDate>
        <registrationDate>20230601</registrationDate>
        <designMainClassification>21-02</designMainClassification>
        <imagePathLarge>http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=abc</imagePathLarge>
      </item>
      <item>
        <articleName>\xeb\xb2\x88\xed\x98\xb8\xec\x97\x86\xeb\x8a\x94\xed\x96\x89</articleName>
      </item>
    </items>
  </body>
  <count><totalCount>1</totalCount></count>
</response>"""

EMPTY_XML = b"""<response><header><resultCode>00</resultCode><successYN>Y</successYN></header>
<body><items/></body><count><totalCount>0</totalCount></count></response>"""


class KiprisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.usage = self.root / "output" / "ip" / "usage.json"

    def tearDown(self):
        self.temp.cleanup()

    def _client(self, outcomes, key: str = SAMPLE_KEY):
        opener = FakeOpener(outcomes)
        client = kipris.KiprisClient(key, opener=opener, usage_path=self.usage, month="2026-12")
        return client, opener

    def test_load_api_key_from_env_and_dotenv(self):
        self.assertEqual(kipris.load_api_key(self.root, {"KIPRIS_API_KEY": "ENV_KEY"}), "ENV_KEY")
        (self.root / ".env").write_text("# comment\nKIPRIS_API_KEY='QUOTED_KEY'\n", encoding="utf-8")
        self.assertEqual(kipris.load_api_key(self.root, {}), "QUOTED_KEY")
        (self.root / ".env").write_text('KIPRIS_API_KEY="DOUBLE_KEY"\n', encoding="utf-8")
        self.assertEqual(kipris.load_api_key(self.root, {}), "DOUBLE_KEY")

    def test_parse_design_and_drop_missing_app_no(self):
        client, opener = self._client([FakeResponse(DESIGN_OK_XML)])
        total, items = client.search("design", "훌라후프")
        self.assertEqual(total, 1)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["applicationNumber"], "3020230011111")
        self.assertEqual(items[0]["status"], "registered")
        self.assertIn("cancle=false", opener.requests[0])

    def test_patent_endpoint_uses_official_sevice_spelling(self):
        xml = b"""<response><header><resultCode>00</resultCode></header>
        <body><items><item><applicationNumber>1020220001</applicationNumber>
        <inventionTitle>\xed\x9b\x84\xed\x94\x84</inventionTitle><registerStatus>\xeb\x93\xb1\xeb\xa1\x9d</registerStatus>
        <drawing>http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=p</drawing></item></items></body>
        <count><totalCount>1</totalCount></count></response>"""
        client, opener = self._client([FakeResponse(xml)])
        total, items = client.search("patent", "후프")
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["inventionTitle"], "후프")
        self.assertIn("/patUtiModInfoSearchSevice/getAdvancedSearch", opener.requests[0])

    def test_trademark_params_include_all_flags(self):
        client, opener = self._client([FakeResponse(EMPTY_XML)])
        total, items = client.search("trademark", "테스트브랜드")
        self.assertEqual(total, 0)
        self.assertEqual(items, [])
        url = opener.requests[0]
        self.assertIn("trademarkServiceMark=true", url)
        self.assertIn("figureComposition=true", url)
        self.assertIn("refused=false", url)

    def test_empty_result_distinct_from_error(self):
        client, _ = self._client([FakeResponse(EMPTY_XML)])
        total, items = client.search("design", "없는물품")
        self.assertEqual(total, 0)
        self.assertEqual(items, [])

    def test_xml_error_cases(self):
        cases = [
            (b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>", "승인 전"),
            (b"<response><header><resultCode>99</resultCode></header><count><totalCount>0</totalCount></count></response>", "99"),
            (b"<response><header><resultCode>00</resultCode><successYN>N</successYN></header><count><totalCount>0</totalCount></count></response>", "API 오류"),
            (b"<response><header><resultCode>00</resultCode></header><body/></response>", "응답을 못 읽음"),
            (b"<response><header><resultCode>00</resultCode></header><count><totalCount>abc</totalCount></count></response>", "응답을 못 읽음"),
            (b"<response><header><resultCode>00</resultCode>", "응답을 못 읽음"),
            (b"<html><body>bad</body></html>", "응답을 못 읽음"),
        ]
        for body, expected in cases:
            with self.subTest(expected=expected):
                client, _ = self._client([FakeResponse(body)])
                with self.assertRaises(kipris.KiprisError) as ctx:
                    client.search("design", "후프")
                self.assertIn(expected, str(ctx.exception))

    def test_rejects_response_over_2mb(self):
        big = b"<response>" + (b"a" * (kipris.MAX_XML_BYTES + 10)) + b"</response>"
        client, _ = self._client([FakeResponse(big)])
        with self.assertRaises(kipris.KiprisError) as ctx:
            client.search("design", "후프")
        self.assertIn("2MB", str(ctx.exception))

    def test_discards_key_echo_raw_and_encoded(self):
        raw_echo = f"<response><header><resultCode>00</resultCode></header><err>{SAMPLE_KEY}</err><count><totalCount>0</totalCount></count></response>".encode()
        enc_echo = f"<response><header><resultCode>00</resultCode></header><err>{quote(SAMPLE_KEY, safe='')}</err><count><totalCount>0</totalCount></count></response>".encode()
        for body in (raw_echo, enc_echo):
            client, _ = self._client([FakeResponse(body)])
            with self.assertRaises(kipris.KiprisError) as ctx:
                client.search("design", "후프")
            self.assertNotIn(SAMPLE_KEY, str(ctx.exception))
            self.assertNotIn(quote(SAMPLE_KEY, safe=""), str(ctx.exception))

    def test_exception_never_leaks_key_or_url(self):
        bad_url = f"https://plus.kipris.or.kr/x?ServiceKey={SAMPLE_KEY}"
        err = HTTPError(bad_url, 403, "Forbidden", hdrs={}, fp=None)
        client, _ = self._client([err])
        with self.assertRaises(kipris.KiprisError) as ctx:
            client.search("design", "후프")
        self.assertNotIn(SAMPLE_KEY, str(ctx.exception))
        self.assertNotIn("plus.kipris.or.kr", str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)

    def test_retry_rules_and_usage_counting(self):
        # 500 -> retries once and succeeds; usage counts 2 actual HTTP requests.
        err500 = HTTPError("https://plus.kipris.or.kr/x", 502, "Bad Gateway", hdrs={}, fp=None)
        client, opener = self._client([err500, FakeResponse(EMPTY_XML)])
        total, _ = client.search("design", "후프")
        self.assertEqual(total, 0)
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(kipris.read_usage(self.usage)["2026-12"], 2)
        usage_text = self.usage.read_text(encoding="utf-8")
        self.assertNotIn(SAMPLE_KEY, usage_text)
        self.assertNotIn("후프", usage_text)

        # Timeout does NOT retry (saves the user's free monthly calls).
        client2, opener2 = self._client([socket.timeout("t"), socket.timeout("t")])
        with self.assertRaises(kipris.KiprisError) as ctx:
            client2.search("design", "후프")
        self.assertEqual(len(opener2.requests), 1)
        self.assertEqual(ctx.exception.category, "시간 초과")

        # URLError retries once then succeeds.
        client3, opener3 = self._client([URLError("down"), FakeResponse(EMPTY_XML)])
        client3.search("design", "후프")
        self.assertEqual(len(opener3.requests), 2)

        # 400 does NOT retry.
        err400 = HTTPError("https://plus.kipris.or.kr/x", 400, "Bad", hdrs={}, fp=None)
        client4, opener4 = self._client([err400, FakeResponse(EMPTY_XML)])
        with self.assertRaises(kipris.KiprisError):
            client4.search("design", "후프")
        self.assertEqual(len(opener4.requests), 1)

        # 302 redirect is blocked and does NOT retry.
        client5, opener5 = self._client([FakeResponse(b"", status=302), FakeResponse(EMPTY_XML)])
        with self.assertRaises(kipris.KiprisError) as ctx:
            client5.search("design", "후프")
        self.assertEqual(ctx.exception.category, "리다이렉트 차단")
        self.assertEqual(len(opener5.requests), 1)

    def test_status_kind_table(self):
        cases = [
            ("등록", "registered"),
            ("  등록 ", "registered"),
            ("등록(소멸)", "dead"),
            ("등록（무효）", "dead"),
            ("거절결정", "dead"),
            ("취하", "dead"),
            ("포기", "dead"),
            ("등록취소", "dead"),
            ("출원", "pending"),
            ("출원(심사청구)", "pending"),
            ("공개", "pending"),
            ("공고", "pending"),
            ("심사중", "pending"),
            ("등록(공고)", "unknown"),
            ("등록결정", "unknown"),
            ("미상상태", "unknown"),
            ("", "unknown"),
            (None, "unknown"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(kipris.status_kind(raw), expected)

    def test_drawing_url_validation_and_download(self):
        ok = kipris.validate_drawing_url("http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=123")
        self.assertEqual(ok, "https://plus.kipris.or.kr/openapi/fileToss.jsp?arg=123")
        bad_urls = [
            "ftp://plus.kipris.or.kr/openapi/fileToss.jsp?arg=1",
            "https://evil.example.com/openapi/fileToss.jsp?arg=1",
            "https://plus.kipris.or.kr/other/path.jsp?arg=1",
            "https://user:pass@plus.kipris.or.kr/openapi/fileToss.jsp?arg=1",
            "https://plus.kipris.or.kr:8443/openapi/fileToss.jsp?arg=1",
            "",
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                with self.assertRaises(kipris.KiprisError):
                    kipris.validate_drawing_url(url)

        png = _make_png_bytes()
        client, opener = self._client([FakeResponse(png)])
        out = client.download_drawing("http://plus.kipris.or.kr/openapi/fileToss.jsp?arg=ok")
        self.assertEqual(out, png)
        self.assertTrue(opener.requests[0].startswith("https://plus.kipris.or.kr/openapi/fileToss.jsp"))

        # Rejects non-image payload
        client2, _ = self._client([FakeResponse(b"not an image")])
        with self.assertRaises(kipris.KiprisError) as ctx:
            client2.download_drawing("https://plus.kipris.or.kr/openapi/fileToss.jsp?arg=bad")
        self.assertEqual(ctx.exception.category, "그림 형식 아님")

        # Rejects > 8MB payload
        client3, _ = self._client([FakeResponse(b"x" * (kipris.MAX_IMAGE_BYTES + 1))])
        with self.assertRaises(kipris.KiprisError) as ctx:
            client3.download_drawing("https://plus.kipris.or.kr/openapi/fileToss.jsp?arg=big")
        self.assertEqual(ctx.exception.category, "크기 초과")



class InternationalDesignTests(unittest.TestCase):
    def test_international_design_without_application_number_is_kept(self):
        raw = {"applicationNumber": "", "internationalRegisterNumber": "DM/123456", "articleName": "의자", "applicationStatus": "등록"}
        item = kipris.normalize_item("design", raw)
        self.assertEqual(item["applicationNumber"], "INT-DM/123456")
        self.assertEqual(item["idSource"], "internationalRegisterNumber")
        self.assertEqual(item["status"], "registered")

    def test_international_design_number_is_appended(self):
        raw = {"internationalRegisterNumber": "DM/224211", "designNumber": "3", "applicationStatus": "등록"}
        self.assertEqual(kipris.normalize_item("design", raw)["applicationNumber"], "INT-DM/224211-3")

    def test_item_without_any_number_is_dropped(self):
        self.assertIsNone(kipris.normalize_item("design", {"articleName": "의자"}))

if __name__ == "__main__":
    unittest.main()
