from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "ip"))

import report


def _png_bytes(color=(90, 130, 190)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(buf, format="PNG")
    return buf.getvalue()


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workdir = self.root / "output" / "ip" / "2026-12-18-hoop"
        (self.workdir / "drawings").mkdir(parents=True)
        (self.workdir / "photo.png").write_bytes(_png_bytes((220, 120, 80)))
        (self.workdir / "drawings" / "3020230012345.png").write_bytes(_png_bytes((80, 120, 220)))

        (self.workdir / "design.json").write_text(json.dumps({
            "kind": "design",
            "queries": [{
                "query": "훌라후프", "ok": True, "reason": "", "total": 610, "truncated": True,
                "items": [{
                    "applicationNumber": "3020230012345",
                    "registrationNumber": "3012345670000",
                    "articleName": "운동용 후프",
                    "applicationStatus": "등록",
                    "status": "registered",
                    "applicantName": "테스트권리자",
                    "applicationDate": "20230102",
                    "registrationDate": "20230701",
                }],
            }],
        }, ensure_ascii=False), encoding="utf-8")

        (self.workdir / "patent.json").write_text(json.dumps({
            "kind": "patent",
            "queries": [{
                "query": "훌라후프", "ok": True, "reason": "", "total": 1, "truncated": False,
                "items": [{
                    "applicationNumber": "1020220054321",
                    "registerNumber": "1024000000000",
                    "inventionTitle": "조립식 후프",
                    "registerStatus": "등록",
                    "status": "registered",
                    "applicantName": "특허권자",
                    "applicationDate": "20220303",
                    "registerDate": "20230303",
                }],
            }],
        }, ensure_ascii=False), encoding="utf-8")

        (self.workdir / "trademark.json").write_text(json.dumps({
            "kind": "trademark",
            "queries": [{
                "query": "스핀후프", "ok": True, "reason": "", "total": 1, "truncated": False,
                "items": [{
                    "applicationNumber": "4020230098765",
                    "registrationNumber": "4019999990000",
                    "title": "스핀후프",
                    "applicationStatus": "등록",
                    "status": "registered",
                    "classificationCode": "28",
                    "applicantName": "상표권자",
                    "regPrivilegeName": "상표권자",
                    "applicationDate": "20230404",
                }],
            }],
        }, ensure_ascii=False), encoding="utf-8")

        self.findings = {
            "product": "스마트 후프",
            "photo": "photo.png",
            "date": "2026-12-18",
            "verdict": "주의",
            "summary": "전체 윤곽이 비슷한 디자인 1건이 확인됩니다. 세부 돌기는 다릅니다.",
            "closest": [{
                "kind": "design",
                "applicationNumber": "3020230012345",
                "why": "원형 분리 마디 형태가 비슷합니다.",
                "same": ["분리형 사각 마디"],
                "different": ["안쪽 돌기 간격"],
            }],
            "patents": [{"applicationNumber": "1020220054321", "note": "청구항 확인 필요"}],
            "trademarks": [{"applicationNumber": "4020230098765", "note": "28류 유사 명칭"}],
            "invalidity": None,
            "next_steps": ["변리사에게 6면도 확인을 맡깁니다."],
            "limits": ["공개된 한국 출원만 확인했습니다."],
        }
        self._write_findings()

    def tearDown(self):
        self.temp.cleanup()

    def _write_findings(self):
        (self.workdir / "findings.json").write_text(
            json.dumps(self.findings, ensure_ascii=False), encoding="utf-8"
        )

    def _run_report(self, pdf_renderer):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = report.main([str(self.workdir)], root=self.root, pdf_renderer=pdf_renderer)
        return code, buf.getvalue()

    def test_valid_findings_builds_html_and_pdf(self):
        called = []

        def fake_pdf(html_path: Path, pdf_path: Path):
            called.append((html_path, pdf_path))
            pdf_path.write_bytes(b"%PDF-1.4\n")

        code, out = self._run_report(fake_pdf)
        self.assertEqual(code, 0)
        self.assertEqual(len(called), 1)
        self.assertTrue((self.workdir / "report.html").is_file())
        self.assertTrue((self.workdir / "스마트 후프_권리조사보고서_2026-12-18.pdf").is_file())
        self.assertIn("보고서 생성 완료", out)

        html_text = (self.workdir / "report.html").read_text(encoding="utf-8")
        self.assertIn(report.FOOTER_NOTICE, html_text)
        self.assertIn("data:image/png;base64,", html_text)
        self.assertIn("잘림 (500건 초과)", html_text)
        self.assertNotIn("안전", html_text)
        self.assertNotIn("무효 여지", html_text)

    def test_html_escapes_user_strings_and_includes_invalidity_when_present(self):
        self.findings["product"] = "<script>alert(1)</script>후프"
        self.findings["invalidity"] = "소멸 디자인 <b>참고</b>"
        self._write_findings()

        code, _ = self._run_report(lambda h, p: p.write_bytes(b"%PDF"))
        self.assertEqual(code, 0)
        html_text = (self.workdir / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>alert(1)</script>", html_text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_text)
        self.assertIn("무효 여지", html_text)
        self.assertIn("&lt;b&gt;참고&lt;/b&gt;", html_text)

    def test_number_and_date_formatting(self):
        self.assertEqual(report.fmt_app_no("3020130010001"), "30-2013-0010001")
        self.assertEqual(report.fmt_app_no("R-12"), "R-12")
        self.assertEqual(report.fmt_date("20130226"), "2013-02-26")
        self.assertEqual(report.fmt_date(""), "-")
        self.assertEqual(report.fmt_date("2013.02.26"), "2013.02.26")

    def test_rejects_hallucinated_application_numbers(self):
        self.findings["closest"][0]["applicationNumber"] = "3099999999999"
        self._write_findings()
        code, out = self._run_report(lambda h, p: None)
        self.assertEqual(code, 1)
        self.assertIn("3099999999999", out)

        self.findings["closest"][0]["applicationNumber"] = "3020230012345"
        self.findings["patents"][0]["applicationNumber"] = "1099999999999"
        self._write_findings()
        code2, out2 = self._run_report(lambda h, p: None)
        self.assertEqual(code2, 1)
        self.assertIn("1099999999999", out2)

    def test_rejects_missing_photo_and_missing_drawing(self):
        self.findings["photo"] = "no-such-photo.jpg"
        self._write_findings()
        code, out = self._run_report(lambda h, p: None)
        self.assertEqual(code, 1)
        self.assertIn("photo", out)

        self.findings["photo"] = "photo.png"
        (self.workdir / "drawings" / "3020230012345.png").unlink()
        self._write_findings()
        code2, out2 = self._run_report(lambda h, p: None)
        self.assertEqual(code2, 1)
        self.assertIn("도면 파일", out2)

    def test_playwright_failure_keeps_html_and_exits_zero(self):
        def broken_pdf(html_path: Path, pdf_path: Path):
            raise ImportError("No module named 'playwright'")

        code, out = self._run_report(broken_pdf)
        self.assertEqual(code, 0)
        self.assertTrue((self.workdir / "report.html").is_file())
        self.assertIn("HTML만 저장했습니다", out)
        self.assertIn("인쇄", out)


if __name__ == "__main__":
    unittest.main()
