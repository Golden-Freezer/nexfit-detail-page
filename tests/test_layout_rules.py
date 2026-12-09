import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIXED = {"chapter", "stars", "rating"}  # 정해진 값(번호·별점)이라 폭을 재지 않는 칸


class LayoutRuleTests(unittest.TestCase):
    def test_every_text_slot_has_line_chars(self):
        index = json.loads((ROOT / "templates" / "index.json").read_text(encoding="utf-8"))
        for meta in index["templates"]:
            for name, slot in meta["slots"].items():
                fields = slot.get("fields") or ({name: slot} if slot.get("type") in ("text", "list") else {})
                for field, definition in fields.items():
                    if definition.get("type") not in ("text", "list") or field in FIXED or name in FIXED:
                        continue
                    with self.subTest(template=meta["id"], slot=f"{name}.{field}"):
                        self.assertIsInstance(definition.get("lineChars"), (int, float))
                        self.assertGreater(definition["lineChars"], 1)

    def test_nested_text_has_no_browser_margin(self):
        css = (ROOT / "templates" / "base.css").read_text(encoding="utf-8")
        self.assertIn(":where(h1, h2, h3, h4, p, ol, ul, dl, dd, figure, blockquote) { margin: 0; }", css)

    def test_number_and_title_share_a_baseline(self):
        css = (ROOT / "templates" / "base.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.point-head \{[^}]*align-items: baseline")
        self.assertRegex(css, r"\.step-row \{[^}]*align-items: baseline")

    def test_number_cards_have_no_connector(self):
        css = (ROOT / "templates" / "base.css").read_text(encoding="utf-8")
        html = (ROOT / "templates" / "point_list_div" / "number-cards.html").read_text(encoding="utf-8")
        self.assertIn('class="step-list cards', html)
        self.assertIn(".step-list.cards > .step-row::after { content: none; }", css)


if __name__ == "__main__":
    unittest.main()
