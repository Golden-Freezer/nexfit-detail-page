import base64
from collections import defaultdict
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from tpl import render


TOKEN = re.compile(r"{{\s*([#^/]?)\s*([A-Za-z0-9_.-]+)\s*}}")
FORBIDDEN_TAG = re.compile(r"<\s*(?:style|script)\b", re.I)
CERT_NAME = re.compile(r"\b(?:KC|HACCP|ISO|GMP|CE|FDA)\b", re.I)
PNG = "data:image/png;base64," + base64.b64encode(
    base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
).decode("ascii")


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


class FragmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((ROOT / "templates" / "index.json").read_text(encoding="utf-8"))
        cls.templates = data["templates"]

    def source_for(self, meta):
        return (ROOT / "templates" / meta["file"]).read_text(encoding="utf-8")

    def scan(self, meta, source):
        slots = meta["slots"]
        stack = []
        used_slots = set()
        used_fields = defaultdict(set)
        used_surface = False
        for marker, name in TOKEN.findall(source):
            if marker == "/":
                self.assertTrue(stack, f'{meta["id"]}: 닫는 블록 {name}')
                opened, _ = stack.pop()
                self.assertEqual(opened, name, f'{meta["id"]}: 블록 {opened}/{name}')
                continue

            current_list = stack[-1][1] if stack else None
            field_defs = slots[current_list].get("fields", {}) if current_list else {}
            if name == "surface":
                kind = "surface"
                used_surface = True
            elif current_list:
                if name not in field_defs and not (name == "." and not field_defs):
                    self.fail(f'{meta["id"]}: {current_list} 항목에 없는 자리 {name}')
                kind = "field"
                if name != ".":
                    used_fields[current_list].add(name)
            elif name in slots:
                kind = "slot"
                used_slots.add(name)
            else:
                self.fail(f'{meta["id"]}: index.json에 없는 자리 {name}')

            if marker in {"#", "^"}:
                nested_list = current_list
                if kind == "slot" and slots[name]["type"] == "list":
                    nested_list = name
                stack.append((name, nested_list))

        self.assertFalse(stack, f'{meta["id"]}: 닫히지 않은 블록')
        self.assertTrue(used_surface, f'{meta["id"]}: surface 자리 없음')
        return used_slots, used_fields

    def sample(self, definition):
        kind = definition["type"]
        if kind == "text":
            return "가" * max(1, int(definition.get("maxChars", 1)))
        if kind == "image":
            return PNG
        fields = definition.get("fields", {})
        count = int(definition.get("min", 0))
        if not fields:
            return ["가" for _ in range(count)]
        row = {name: self.sample(field) for name, field in fields.items()}
        return [dict(row) for _ in range(count)]

    def test_files_and_balanced_fill_syntax(self):
        self.assertEqual(len(self.templates), 52)
        for meta in self.templates:
            path = ROOT / "templates" / meta["file"]
            self.assertTrue(path.is_file(), meta["file"])
            source = path.read_text(encoding="utf-8")
            self.assertIsNone(FORBIDDEN_TAG.search(source), meta["id"])
            self.assertNotIn("{{{", source, meta["id"])
            self.assertEqual(source.splitlines()[0], f'<!-- {meta["id"]} · {meta["name"]} -->')
            self.scan(meta, source)

    def test_names_and_required_slots_match_index(self):
        for meta in self.templates:
            used_slots, used_fields = self.scan(meta, self.source_for(meta))
            for name, definition in meta["slots"].items():
                if definition.get("required"):
                    self.assertIn(name, used_slots, f'{meta["id"]}: 필수 자리 {name}')
                if definition["type"] == "list":
                    for field, field_definition in definition.get("fields", {}).items():
                        if field_definition.get("required"):
                            self.assertIn(field, used_fields[name], f'{meta["id"]}: 필수 항목 {name}.{field}')

    def test_schema_samples_render_html(self):
        for meta in self.templates:
            values = {name: self.sample(definition) for name, definition in meta["slots"].items()}
            values["surface"] = meta["surfaces"][0]
            rendered = render(self.source_for(meta), values)
            self.assertIn("<section", rendered, meta["id"])
            self.assertNotIn("{{", rendered, meta["id"])
            parser = BalanceParser()
            parser.feed(rendered)
            parser.close()
            self.assertFalse(parser.stack, meta["id"])

    def test_certification_has_no_fixed_mark_names(self):
        for meta in self.templates:
            if meta["section"] == "certification":
                self.assertIsNone(CERT_NAME.search(self.source_for(meta)), meta["id"])


if __name__ == "__main__":
    unittest.main()
