from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "scripts"))

import check_copy


class CopyCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "tool"
        self.product = self.root / "products" / "sample"
        (self.product / "photos").mkdir(parents=True)
        self.output = self.root / "output" / "sample"
        self.output.mkdir(parents=True)
        index = json.loads((SOURCE_ROOT / "templates" / "index.json").read_text(encoding="utf-8"))
        self.metas = {row["id"]: row for row in index["templates"]}
        self.template = self.metas["hook_3step.center-bleed"]
        self.plan = {"sections": [{"template": self.template["id"], "surface": "W"}]}
        self.copy = {"sections": [{
            "template": self.template["id"],
            "slots": {"headline": "매일 쓰는 도구", "photo": "images/s01-hero.png"},
        }]}
        self.write_inputs([])

    def tearDown(self):
        self.temp.cleanup()

    def write_inputs(self, facts):
        (self.output / "plan.json").write_text(json.dumps(self.plan, ensure_ascii=False), encoding="utf-8")
        (self.output / "copy.json").write_text(json.dumps(self.copy, ensure_ascii=False), encoding="utf-8")
        research = {"product": {"name": "샘플", "category": "household"}, "facts": facts}
        (self.output / "research.json").write_text(json.dumps(research, ensure_ascii=False), encoding="utf-8")

    def run_main(self):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            code = check_copy.main([str(self.output)], SOURCE_ROOT)
        return code, stream.getvalue()

    def test_valid_copy_passes(self):
        self.assertEqual(self.run_main()[0], 0)

    def test_character_limit_fails(self):
        self.copy["sections"][0]["slots"]["headline"] = "가" * 13
        self.write_inputs([])
        self.assertEqual(self.run_main()[0], 1)

    def test_line_wider_than_slot_fails(self):
        self.copy["sections"][0]["slots"]["headline"] = "매일 쓰는 좋은 도구"
        self.write_inputs([])
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("한 줄 폭", output)

    def test_orphan_last_line_fails(self):
        self.copy["sections"][0]["slots"]["headline"] = "매일 쓰는\n도구"
        self.write_inputs([])
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("끝 줄", output)

    def test_banned_expression_fails(self):
        self.copy["sections"][0]["slots"]["headline"] = "혁신적인 도구"
        self.write_inputs([])
        code, message = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("금지 표현", message)

    def test_unsupported_number_fails(self):
        self.copy["sections"][0]["slots"]["headline"] = "길이 10cm"
        self.write_inputs([])
        self.assertEqual(self.run_main()[0], 1)

    def test_supported_number_passes(self):
        self.copy["sections"][0]["slots"]["headline"] = "길이 10cm"
        self.write_inputs([{"id": "f1", "text": "제품 길이 10cm", "kind": "spec", "source": "product.md"}])
        self.assertEqual(self.run_main()[0], 0)

    def test_negated_certification_fails_even_with_image_and_fact(self):
        (self.product / "certs").mkdir()
        (self.product / "certs" / "mark.png").write_bytes(b"image")
        self.copy["sections"][0]["slots"]["headline"] = "KC 인증 없음"
        self.write_inputs([{"id": "f1", "text": "KC 인증", "kind": "cert", "source": "certs/mark.png"}])
        code, message = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("부정 문맥", message)

    def test_invalid_image_path_fails(self):
        self.copy["sections"][0]["slots"]["photo"] = "../one.png"
        self.write_inputs([])
        self.assertEqual(self.run_main()[0], 1)

    def test_template_order_mismatch_fails(self):
        self.copy["sections"][0]["template"] = "main_cut.bottom-center"
        self.write_inputs([])
        self.assertEqual(self.run_main()[0], 1)

    def test_list_count_and_field_limit_fail(self):
        meta = self.metas["point_list_div.circle-trio"]
        list_name, definition = next((name, value) for name, value in meta["slots"].items() if value["type"] == "list")
        fields = definition.get("fields", {})
        row = {}
        for name, field in fields.items():
            if field["type"] == "text":
                row[name] = "가" * (int(field.get("maxChars", 1)) + 1)
            elif field["type"] == "image":
                row[name] = "images/s01-item.png"
        self.plan = {"sections": [{"template": meta["id"], "surface": meta["surfaces"][0]}]}
        self.copy = {"sections": [{"template": meta["id"], "slots": {list_name: [row]}}]}
        self.write_inputs([])
        self.assertEqual(self.run_main()[0], 1)

    def test_seller_photo_used_directly_fails(self):
        self.copy["sections"][0]["slots"]["photo"] = "photos/one.png"
        self.write_inputs([])
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("그대로 쓰지 않습니다", output)

    def test_user_chosen_photo_passes(self):
        self.copy["sections"][0]["slots"]["photo"] = "photos/one.png"
        self.copy["userPhotos"] = ["photos/one.png"]
        self.write_inputs([])
        self.assertEqual(self.run_main()[0], 0)

    def test_same_image_in_two_slots_fails(self):
        row = self.plan["sections"][0]
        self.plan = {"sections": [row, dict(row)]}
        self.copy = {"sections": [self.copy["sections"][0], json.loads(json.dumps(self.copy["sections"][0]))]}
        self.write_inputs([])
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("이미 썼습니다", output)

    def test_copied_seller_photo_fails(self):
        (self.product / "photos" / "one.png").write_bytes(b"seller-photo")
        for folder, name in (("images", "s01-hero.png"), ("thumbnails", "03-usage.png")):
            (self.output / folder).mkdir()
            (self.output / folder / name).write_bytes(b"seller-photo")
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("images/s01-hero.png", output)
        self.assertIn("thumbnails/03-usage.png", output)


if __name__ == "__main__":
    unittest.main()
