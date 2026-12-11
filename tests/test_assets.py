from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIRST_FRAGMENTS = [
    "hook_3step/center-bleed.html", "hook_3step/overlay-bottom-left.html", "hook_3step/dark-band.html",
    "main_cut/bottom-center.html", "main_cut/tile-angles.html", "main_cut/bleed-rows.html",
    "point_div/scene-band.html", "point_div/side-card.html", "point_div/split-photo.html", "point_div/principle.html",
]
SECTION_COUNTS = {
    "hook_3step": 3, "main_cut": 3, "point_div": 4,
    "problem_raise": 2, "problem_empathy": 2, "solution_guide": 2, "key_message": 2,
    "perf_metric": 2, "review": 2, "certification": 2, "sub_div": 2, "compare": 2,
    "point_list_div": 2, "concept_desc": 2, "option_gallery": 2, "direction_suggest": 2,
    "convert_div": 2, "how_to": 2, "product_exposure": 2, "faq": 2, "cta": 2,
    "spec_table": 2, "sub2_div_page": 1, "petit_div": 1, "ingredients": 1, "notice": 1,
}


def luminance(color):
    values = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(left, right):
    high, low = sorted((luminance(left), luminance(right)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class BalanceParser(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            raise AssertionError(f"HTML 닫기 순서 오류: {tag}")
        self.stack.pop()


class AssetTests(unittest.TestCase):
    def test_index_count_sections_and_paths(self):
        data = json.loads((ROOT / "templates" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(data["canvas"], 860)
        self.assertEqual(len(data["templates"]), 52)
        self.assertEqual(Counter(item["section"] for item in data["templates"]), Counter(SECTION_COUNTS))
        for item in data["templates"]:
            self.assertRegex(item["file"], r"^[a-z0-9_]+/[a-z0-9-]+\.html$")
            self.assertEqual(item["id"].replace(".", "/", 1) + ".html", item["file"])

    def test_concepts_and_palette_contrast(self):
        data = json.loads((ROOT / "templates" / "concepts.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["concepts"]), 44)
        for concept in data["concepts"]:
            self.assertEqual(len(concept["palettes"]), 3)
            for palette in concept["palettes"]:
                self.assertGreaterEqual(contrast(palette["ink"], palette["bg"]), 4.5)
                self.assertGreaterEqual(contrast(palette["sub"], palette["bg"]), 4.5)
                self.assertGreaterEqual(contrast(palette["onAccent"], palette["accent"]), 4.5)
                self.assertGreaterEqual(contrast(palette["onDeep"], palette["deep"]), 3.0)

    def test_every_declared_slot_is_shown(self):
        data = json.loads((ROOT / "templates" / "index.json").read_text(encoding="utf-8"))
        for item in data["templates"]:
            source = (ROOT / "templates" / item["file"]).read_text(encoding="utf-8")
            shown = set(re.findall(r"{{\s*[#^/]?\s*([A-Za-z0-9_]+)", source))
            for name in item["slots"]:
                with self.subTest(template=item["id"], slot=name):
                    self.assertIn(name, shown)

    def test_point_chip_rows_have_measured_row_width(self):
        # POINT 옆 칩 줄은 한 줄 폭(rowChars)과 칩 여백(itemPad)을 재 둬야 문구 검사가 줄 넘김을 막는다.
        data = json.loads((ROOT / "templates" / "index.json").read_text(encoding="utf-8"))
        rows = 0
        for item in data["templates"]:
            source = (ROOT / "templates" / item["file"]).read_text(encoding="utf-8")
            for name in re.findall(r'class="point-kicker[^"]*">.*?{{#([A-Za-z0-9_]+)}}', source):
                with self.subTest(template=item["id"], slot=name):
                    slot = item["slots"][name]
                    self.assertGreater(slot["rowChars"], slot["itemPad"] * slot["max"])
                    self.assertGreater(slot["itemPad"], 0)
                    rows += 1
        self.assertEqual(rows, 4)

    def test_every_concept_font_is_in_free_font_catalog(self):
        catalog = {row["family"]: row for row in json.loads((ROOT / "templates" / "fonts.json").read_text(encoding="utf-8"))["fonts"]}
        data = json.loads((ROOT / "templates" / "concepts.json").read_text(encoding="utf-8"))
        bodies, points = set(), set()
        for concept in data["concepts"]:
            fonts = concept["fonts"]
            with self.subTest(concept=concept["id"]):
                head = [name.strip() for name in fonts["head"].split(",")]
                self.assertIn("Pretendard", head)
                self.assertIn("head", catalog[head[0]]["roles"])
                self.assertIn("body", catalog[fonts["body"]]["roles"])
                self.assertIn("point", catalog[fonts["point"]]["roles"])
                self.assertNotIn("css", fonts)
            bodies.add(fonts["body"])
            points.add(fonts["point"])
        # 본문·포인트 글꼴도 컨셉마다 달라야 한다(상업 이용 무료 글꼴을 다양하게 쓴다).
        self.assertGreaterEqual(len(bodies), 5)
        self.assertGreaterEqual(len(points), 10)

    def test_font_catalog_lists_only_free_commercial_fonts(self):
        data = json.loads((ROOT / "templates" / "fonts.json").read_text(encoding="utf-8"))
        for row in data["fonts"]:
            with self.subTest(font=row["family"]):
                self.assertEqual(row["license"], "SIL OFL 1.1")
                self.assertTrue(row["source"].startswith("https://"))
                links = row.get("css", []) + [face["url"] for face in row.get("faces", [])]
                self.assertTrue(links)
                self.assertTrue(all(url.startswith("https://") for url in links))

    def test_base_css_tokens_and_floors(self):
        css = (ROOT / "templates" / "base.css").read_text(encoding="utf-8")
        expected = {"hook": 112, "display": 96, "h1": 92, "h2": 74, "h3": 62, "body": 52, "body-b": 52, "table": 45, "spec-key": 42, "spec": 40, "label": 36, "caption": 36}
        for token, size in expected.items():
            match = re.search(rf"\.t-{re.escape(token)}\s*\{{[^}}]*font-size:\s*([0-9]+)px", css)
            self.assertIsNotNone(match, token)
            self.assertGreaterEqual(int(match.group(1)), size)
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
            for raw in re.findall(r"font-size:\s*([0-9]+)px", body):
                self.assertGreaterEqual(int(raw), 24 if ".legal" in selector else 28)

    def test_first_fragments_have_balanced_syntax(self):
        token = re.compile(r"{{\s*([#^/]?)\s*([A-Za-z0-9_.-]+)\s*}}")
        for relative in FIRST_FRAGMENTS:
            source = (ROOT / "templates" / relative).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"<\s*(style|script)\b")
            self.assertTrue(source.splitlines()[0].startswith("<!-- "))
            stack = []
            for marker, name in token.findall(source):
                if marker in {"#", "^"}:
                    stack.append(name)
                elif marker == "/":
                    self.assertTrue(stack and stack.pop() == name, relative)
            self.assertFalse(stack, relative)
            parser = BalanceParser()
            parser.feed(source)
            self.assertFalse(parser.stack, relative)


if __name__ == "__main__":
    unittest.main()
