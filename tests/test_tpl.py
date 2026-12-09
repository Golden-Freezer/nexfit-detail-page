import sys
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from tpl import TemplateError, render, render_page


class TemplateTests(unittest.TestCase):
    def test_escape_and_line_break(self):
        result = render("<p>{{text}}</p>", {"text": "<b>\n다음"})
        self.assertEqual(result, "<p>&lt;b&gt;<br>다음</p>")

    def test_repeat_prefers_item_then_outer(self):
        source = "{{#items}}[{{name}}/{{title}}]{{/items}}"
        values = {"title": "바깥", "items": [{"name": "하나"}, {"name": "둘", "title": "안쪽"}]}
        self.assertEqual(render(source, values), "[하나/바깥][둘/안쪽]")

    def test_nested_and_inverse_blocks(self):
        source = "{{#groups}}{{#items}}{{.}}{{/items}}{{^items}}없음{{/items}}{{/groups}}"
        values = {"groups": [{"items": ["가", "나"]}, {"items": []}]}
        self.assertEqual(render(source, values), "가나없음")

    def test_false_single_value_hides_block(self):
        self.assertEqual(render("A{{#show}}B{{/show}}{{^show}}C{{/show}}", {"show": ""}), "AC")

    def test_raw_slots_are_page_only(self):
        with self.assertRaises(TemplateError):
            render("{{{sections}}}", {})
        page = "{{{fonts}}}<style>{{{style}}}</style>{{{sections}}}"
        self.assertEqual(
            render_page(page, {"fonts": "<link>", "style": "a{}", "sections": "<main></main>"}),
            "<link><style>a{}</style><main></main>",
        )

    def test_unbalanced_block_fails(self):
        with self.assertRaises(TemplateError):
            render("{{#a}}x{{/b}}", {"a": True})


if __name__ == "__main__":
    unittest.main()
