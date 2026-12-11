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

import select_sections
from skeleton import section_order_distance


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "tool"
        shutil.copytree(SOURCE_ROOT / "templates", self.root / "templates")
        self.product = self.root / "products" / "sample"
        (self.product / "photos").mkdir(parents=True)
        self.output = self.root / "output" / "sample"
        self.output.mkdir(parents=True)
        self.index = json.loads((self.root / "templates" / "index.json").read_text(encoding="utf-8"))
        self.metas = {row["id"]: row for row in self.index["templates"]}
        self.write_research()

    def tearDown(self):
        self.temp.cleanup()

    def write_research(self, evidence=None, facts=None, color="#D24A38"):
        data = {
            "product": {"name": "샘플", "category": "household"},
            "personas": ["실용 비교형"],
            "facts": facts or [],
            "evidence": evidence or [],
            "photos": [{"file": "photos/one.png", "shows": "front", "note": ""}],
            "color": color,
        }
        (self.output / "research.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def read_candidates(self):
        return json.loads((self.output / "candidates.json").read_text(encoding="utf-8"))

    def propose(self):
        return select_sections.propose(self.product, self.output, self.root)

    def run_check(self):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            code = select_sections.main(["check", str(self.output)], self.root)
        return code, stream.getvalue()

    def write_plan(self, plan):
        (self.output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    def history_row(self, draft):
        return {
            "run": draft["run"], "variant": draft["variant"],
            "concept": draft["concept"], "palette": draft["palette"],
            "sections": [self.metas[row["template"]]["section"] for row in draft["sections"]],
            "templates": [row["template"] for row in draft["sections"]],
        }

    def test_propose_is_deterministic(self):
        self.propose()
        first = (self.output / "candidates.json").read_bytes()
        self.propose()
        self.assertEqual((self.output / "candidates.json").read_bytes(), first)

    def test_next_run_changes_variant_concept_and_order(self):
        self.propose()
        first = self.read_candidates()["draft"]
        history = {"runs": [self.history_row(first)]}
        (self.product / "history.json").write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
        self.propose()
        second = self.read_candidates()["draft"]
        first_sections = history["runs"][0]["sections"]
        second_sections = [self.metas[row["template"]]["section"] for row in second["sections"]]
        self.assertNotEqual(first["variant"], second["variant"])
        self.assertNotEqual(first["concept"], second["concept"])
        self.assertGreaterEqual(section_order_distance(first_sections, second_sections), 0.3)

    def test_recent_history_excludes_previous_concept(self):
        concept_ids = [row["id"] for row in json.loads(
            (self.root / "templates" / "concepts.json").read_text(encoding="utf-8")
        )["concepts"][:3]]
        history = {"runs": [
            {"run": number, "variant": "base", "concept": concept, "sections": [], "templates": []}
            for number, concept in enumerate(concept_ids, 1)
        ]}
        (self.product / "history.json").write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
        self.propose()
        candidates = self.read_candidates()
        self.assertNotIn(concept_ids[-1], [row["id"] for row in candidates["concepts"]])
        self.assertEqual(candidates["avoid"]["concepts"], concept_ids)

    def test_locked_sections_and_certification_are_absent_without_evidence(self):
        self.propose()
        sections = [row["section"] for row in self.read_candidates()["sections"]]
        for section in ("certification", "perf_metric", "review", "faq", "ingredients", "notice"):
            self.assertNotIn(section, sections)
        self.write_research(evidence=["certification"], facts=[{"id": "f1", "text": "KC 인증", "kind": "cert", "source": "user"}])
        self.propose()
        self.assertNotIn("certification", [row["section"] for row in self.read_candidates()["sections"]])

    def test_draft_passes_check(self):
        self.propose()
        self.write_plan(self.read_candidates()["draft"])
        code, message = self.run_check()
        self.assertEqual(code, 0, message)

    def test_user_font_choice_must_come_from_free_font_catalog(self):
        self.propose()
        draft = self.read_candidates()["draft"]
        for fonts, expected in (
            ({"head": "Black Han Sans", "body": "Noto Sans KR", "point": "Oswald"}, 0),
            ({"head": "Comic Sans MS"}, 1),
            ({"body": "Jua"}, 1),
            ({"title": "Jua"}, 1),
        ):
            with self.subTest(fonts=fonts):
                plan = json.loads(json.dumps(draft))
                plan["fonts"] = fonts
                self.write_plan(plan)
                code, message = self.run_check()
                self.assertEqual(code, expected, message)

    def test_plan_rule_violations_return_one(self):
        self.propose()
        draft = self.read_candidates()["draft"]

        def short(plan):
            plan["sections"] = plan["sections"][:17]

        def wrong_start(plan):
            plan["sections"][0], plan["sections"][1] = plan["sections"][1], plan["sections"][0]

        def wrong_end(plan):
            plan["sections"][-1], plan["sections"][-2] = plan["sections"][-2], plan["sections"][-1]

        def same_template(plan):
            plan["sections"][3] = dict(plan["sections"][2])

        def bad_surface(plan):
            plan["sections"][0]["surface"] = "D"

        def bad_concept(plan):
            plan["concept"] = "missing-concept"

        def locked(plan):
            review = next(row for row in self.index["templates"] if row["section"] == "review")
            plan["sections"][5] = {"template": review["id"], "surface": review["surfaces"][0]}

        for name, mutate in {
            "length": short, "start": wrong_start, "end": wrong_end,
            "repeat": same_template, "surface": bad_surface,
            "concept": bad_concept, "evidence": locked,
        }.items():
            with self.subTest(rule=name):
                plan = json.loads(json.dumps(draft))
                mutate(plan)
                self.write_plan(plan)
                self.assertEqual(self.run_check()[0], 1)

    def test_flow_palette_and_surface_rules_return_one(self):
        self.propose()
        draft = self.read_candidates()["draft"]

        flow = json.loads(json.dumps(draft))
        flow["sections"][2:-2] = reversed(flow["sections"][2:-2])
        self.write_plan(flow)
        self.assertEqual(self.run_check()[0], 1)

        palette = json.loads(json.dumps(draft))
        palette["palette"] = "missing-palette"
        self.write_plan(palette)
        self.assertEqual(self.run_check()[0], 1)

        background = json.loads(json.dumps(draft))
        changed = False
        for index in range(len(background["sections"]) - 2):
            metas = [self.metas[row["template"]] for row in background["sections"][index:index + 3]]
            shared = set(metas[0]["surfaces"]) & set(metas[1]["surfaces"]) & set(metas[2]["surfaces"])
            if not shared:
                continue
            value = sorted(shared)[0]
            for row in background["sections"][index:index + 3]:
                row["surface"] = value
            changed = True
            break
        self.assertTrue(changed)
        self.write_plan(background)
        self.assertEqual(self.run_check()[0], 1)

    def test_previous_concept_and_order_distance_return_one(self):
        self.propose()
        draft = self.read_candidates()["draft"]
        history = {"runs": [self.history_row(draft)]}
        (self.product / "history.json").write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
        self.write_plan(dict(draft, run=draft["run"] + 1))
        code, message = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("직전 실행", message)

    def test_recheck_after_assembly_ignores_same_run(self):
        self.propose()
        draft = self.read_candidates()["draft"]
        history = {"runs": [self.history_row(draft)]}
        (self.product / "history.json").write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
        self.write_plan(draft)
        code, message = self.run_check()
        self.assertEqual(code, 0, message)

    def test_certification_and_category_block_return_one(self):
        self.propose()
        draft = self.read_candidates()["draft"]
        certification = next(row for row in self.index["templates"] if row["section"] == "certification")
        cert_plan = json.loads(json.dumps(draft))
        cert_plan["sections"][5] = {"template": certification["id"], "surface": certification["surfaces"][0]}
        self.write_plan(cert_plan)
        self.assertEqual(self.run_check()[0], 1)

        blocked = json.loads(json.dumps(draft))
        direction = next(row for row in self.index["templates"] if row["section"] == "direction_suggest" and "beauty" in row.get("categoryBlock", []))
        target = next(index for index, row in enumerate(blocked["sections"]) if self.metas[row["template"]]["section"] == "direction_suggest")
        blocked["sections"][target] = {"template": direction["id"], "surface": direction["surfaces"][0]}
        self.write_research()
        research = json.loads((self.output / "research.json").read_text(encoding="utf-8"))
        research["product"]["category"] = "beauty"
        (self.output / "research.json").write_text(json.dumps(research, ensure_ascii=False), encoding="utf-8")
        self.write_plan(blocked)
        self.assertEqual(self.run_check()[0], 1)


if __name__ == "__main__":
    unittest.main()
