import json
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import render_page


def load_concepts():
    return json.loads((ROOT / "templates" / "concepts.json").read_text(encoding="utf-8"))["concepts"]


class ColorTests(unittest.TestCase):
    def test_accent_text_readable_on_light_surfaces(self):
        for concept in load_concepts():
            for palette in concept["palettes"]:
                text = render_page.accent_text_color(palette)
                for surface in ("bg", "soft", "tint"):
                    with self.subTest(concept=concept["id"], palette=palette["id"], surface=surface):
                        self.assertGreaterEqual(render_page.contrast(text, palette[surface]), 3.0)

    def test_ink_readable_on_light_surfaces(self):
        for concept in load_concepts():
            for palette in concept["palettes"]:
                for surface in ("bg", "soft", "tint"):
                    with self.subTest(concept=concept["id"], palette=palette["id"], surface=surface):
                        self.assertGreaterEqual(render_page.contrast(palette["ink"], palette[surface]), 4.5)

    def test_unreadable_accent_falls_back_to_band(self):
        for concept in load_concepts():
            for palette in concept["palettes"]:
                if render_page.accent_text_color(palette) == palette["accent"]:
                    continue
                style = render_page._concept_style(concept, palette)
                with self.subTest(concept=concept["id"], palette=palette["id"]):
                    self.assertIn("linear-gradient", style)
                    self.assertNotIn(".em{color:var(--c-accent-text)}", style)

    def test_dark_surface_rules_exist(self):
        css = (ROOT / "templates" / "base.css").read_text(encoding="utf-8")
        self.assertIn(".surf-D .sub, .fill-D .sub", css)
        self.assertIn(".surf-D :is(.fill-W, .fill-N, .fill-T) .sub", css)


if __name__ == "__main__":
    unittest.main()
