import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "scripts"))

import render_page


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
SAMPLE_IDS = [
    "hook_3step.center-bleed", "hook_3step.overlay-bottom-left", "hook_3step.dark-band",
    "main_cut.bottom-center", "main_cut.tile-angles", "main_cut.bleed-rows",
    "point_div.scene-band", "point_div.side-card", "point_div.split-photo", "point_div.principle",
]


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "tool"
        shutil.copytree(SOURCE_ROOT / "templates", self.root / "templates")
        (self.root / "my" / "templates").mkdir(parents=True)
        self.product = self.root / "products" / "sample"
        (self.product / "photos").mkdir(parents=True)
        (self.product / "photos" / "one.png").write_bytes(PNG)
        self.output = self.root / "output" / "sample"
        self.output.mkdir(parents=True)
        index = json.loads((self.root / "templates" / "index.json").read_text(encoding="utf-8"))
        self.meta = {item["id"]: item for item in index["templates"]}
        concepts = json.loads((self.root / "templates" / "concepts.json").read_text(encoding="utf-8"))
        self.concept = concepts["concepts"][0]
        self.write_inputs()

    def tearDown(self):
        self.temp.cleanup()

    def value_for(self, definition):
        kind = definition["type"]
        if kind == "text":
            return "문구"
        if kind == "image":
            return "photos/one.png"
        fields = definition.get("fields", {})
        if not fields:
            return ["항목"] * definition["min"]
        row = {name: self.value_for(field) for name, field in fields.items() if field.get("required")}
        return [dict(row) for _ in range(definition["min"])]

    def section_copy(self, template_id):
        slots = {
            name: self.value_for(definition)
            for name, definition in self.meta[template_id]["slots"].items()
            if definition.get("required")
        }
        return {"template": template_id, "slots": slots}

    def write_inputs(self, count=18, run=1):
        ids = [SAMPLE_IDS[number % len(SAMPLE_IDS)] for number in range(count)]
        plan = {
            "product": "sample", "run": run, "seed": "test", "variant": "base",
            "concept": self.concept["id"], "palette": self.concept["palettes"][0]["id"],
            "sections": [{"template": ident, "surface": self.meta[ident]["surfaces"][0]} for ident in ids],
        }
        copy = {"sections": [self.section_copy(ident) for ident in ids]}
        (self.output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        (self.output / "copy.json").write_text(json.dumps(copy, ensure_ascii=False), encoding="utf-8")

    def run_main(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = render_page.main([str(self.output)], self.root)
        return code, out.getvalue()

    def read_copy(self):
        return json.loads((self.output / "copy.json").read_text(encoding="utf-8"))

    def write_copy(self, data):
        (self.output / "copy.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_builds_eighteen_sections_and_appends_history(self):
        code, message = self.run_main()
        self.assertEqual(code, 0, message)
        page = (self.output / "page.html").read_text(encoding="utf-8")
        self.assertEqual(page.count("data-template="), 18)
        history_path = self.product / "history.json"
        self.assertEqual(len(json.loads(history_path.read_text(encoding="utf-8"))["runs"]), 1)
        self.write_inputs(run=2)
        code, message = self.run_main()
        self.assertEqual(code, 0, message)
        self.assertEqual(len(json.loads(history_path.read_text(encoding="utf-8"))["runs"]), 2)

    def test_writes_side_by_side_preview(self):
        code, message = self.run_main()
        self.assertEqual(code, 0, message)
        preview = (self.output / "preview.html").read_text(encoding="utf-8")
        self.assertEqual(preview.count('src="page.html"'), 2)
        self.assertIn("nexfitHeight", (self.output / "page.html").read_text(encoding="utf-8"))
        self.assertIn("preview.html", message)

    def test_concept_fonts_and_user_font_choice_are_loaded(self):
        code, message = self.run_main()
        self.assertEqual(code, 0, message)
        page = (self.output / "page.html").read_text(encoding="utf-8")
        self.assertIn("pretendard", page)
        self.assertIn("--font-point:", page)
        plan = json.loads((self.output / "plan.json").read_text(encoding="utf-8"))
        plan["fonts"] = {"head": "LINE Seed Sans KR", "body": "Noto Sans KR", "point": "Oswald"}
        (self.output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        code, message = self.run_main()
        self.assertEqual(code, 0, message)
        page = (self.output / "page.html").read_text(encoding="utf-8")
        self.assertIn('@font-face{font-family:"LINE Seed Sans KR"', page)
        self.assertIn("family=Noto+Sans+KR", page)
        self.assertIn("family=Oswald", page)
        self.assertIn('--font-head:"LINE Seed Sans KR", "Pretendard", sans-serif', page)
        plan["fonts"] = {"head": "Comic Sans MS"}
        (self.output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.run_main()[0], 1)

    def test_missing_required_slot_fails(self):
        data = self.read_copy()
        data["sections"][0]["slots"].pop("headline")
        self.write_copy(data)
        self.assertEqual(self.run_main()[0], 1)

    def test_missing_image_fails(self):
        data = self.read_copy()
        data["sections"][0]["slots"]["photo"] = "photos/missing.png"
        self.write_copy(data)
        self.assertEqual(self.run_main()[0], 1)

    def test_custom_style_comes_after_concept_colors(self):
        (self.root / "my" / "style.css").write_text(":root { --c-accent: #123456; }", encoding="utf-8")
        code, message = self.run_main()
        self.assertEqual(code, 0, message)
        page = (self.output / "page.html").read_text(encoding="utf-8")
        concept_accent = "--c-accent:" + self.concept["palettes"][0]["accent"]
        self.assertLess(page.index(concept_accent), page.index("--c-accent: #123456"))

    def test_rebuild_same_run_replaces_history(self):
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(self.run_main()[0], 0)
        history = json.loads((self.product / "history.json").read_text(encoding="utf-8"))
        self.assertEqual([row["run"] for row in history["runs"]], [1])

    def test_custom_font_below_floor_fails(self):
        (self.root / "my" / "style.css").write_text(".bad { font-size: 20px; }", encoding="utf-8")
        self.assertEqual(self.run_main()[0], 1)

    def test_seventeen_sections_fail(self):
        self.write_inputs(count=17)
        self.assertEqual(self.run_main()[0], 1)


if __name__ == "__main__":
    unittest.main()
