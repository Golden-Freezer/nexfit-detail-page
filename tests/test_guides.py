import ast
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
GUIDES = [
    "01-research.md",
    "02-plan.md",
    "03-copy.md",
    "04-images.md",
    "05-assemble.md",
]
COMMAND_RE = re.compile(
    r"python\s+(scripts/[A-Za-z0-9_./-]+\.py)(?:\s+([A-Za-z0-9_-]+))?"
)
JSON_BLOCK_RE = re.compile(r"```json\s*\n(.*?)```", re.DOTALL)


def script_subcommands(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    commands = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_parser" or not node.args:
            continue
        value = node.args[0]
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            commands.add(value.value)
    return commands


class GuideTests(unittest.TestCase):
    def guide_text(self, name):
        return (ROOT / "guide" / name).read_text(encoding="utf-8")

    def test_all_five_guides_exist(self):
        for name in GUIDES:
            with self.subTest(guide=name):
                self.assertTrue((ROOT / "guide" / name).is_file())

    def test_documented_python_commands_match_scripts_and_subcommands(self):
        found = set()
        for name in GUIDES:
            for script_text, first_arg in COMMAND_RE.findall(self.guide_text(name)):
                script = ROOT / Path(script_text)
                self.assertTrue(script.is_file(), f"{name}: {script_text}")
                subcommands = script_subcommands(script)
                if subcommands:
                    self.assertIn(first_arg, subcommands, f"{name}: {script_text} {first_arg}")
                found.add((name, script_text, first_arg))

        expected = {
            ("02-plan.md", "scripts/select_sections.py", "propose"),
            ("02-plan.md", "scripts/select_sections.py", "check"),
            ("03-copy.md", "scripts/check_copy.py", "output"),
            ("05-assemble.md", "scripts/select_sections.py", "check"),
            ("05-assemble.md", "scripts/check_copy.py", "output"),
            ("05-assemble.md", "scripts/render_page.py", "output"),
            ("04-images.md", "scripts/motion.py", "make"),
            ("04-images.md", "scripts/check_copy.py", "output"),
            ("05-assemble.md", "scripts/export_upload.py", "output"),
        }
        self.assertEqual(found, expected)

    def test_json_examples_are_valid_json(self):
        count = 0
        for name in GUIDES:
            for number, block in enumerate(JSON_BLOCK_RE.findall(self.guide_text(name)), 1):
                with self.subTest(guide=name, example=number):
                    json.loads(block)
                count += 1
        self.assertGreater(count, 0)

    def test_copy_example_fits_slot_limits(self):
        index = json.loads((ROOT / "templates" / "index.json").read_text(encoding="utf-8"))
        metas = {row["id"]: row for row in index["templates"]}
        examples = [json.loads(block) for block in JSON_BLOCK_RE.findall(self.guide_text("03-copy.md"))]
        copy = next(row for row in examples if isinstance(row, dict) and "sections" in row)
        for section in copy["sections"]:
            slots = metas[section["template"]]["slots"]
            for name, value in section["slots"].items():
                definition = slots[name]
                if definition["type"] != "text":
                    continue
                with self.subTest(template=section["template"], slot=name):
                    self.assertLessEqual(len(value.replace("\n", "")), definition["maxChars"])
                    self.assertLessEqual(value.count("\n") + 1, definition["maxLines"])

    def test_agents_points_to_every_guide(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for name in GUIDES:
            self.assertIn(f"guide/{name}", agents)

    def test_ip_check_guide_commands_and_json_examples(self):
        path = ROOT / "guide" / "ip-check.md"
        self.assertTrue(path.is_file())
        text = path.read_text(encoding="utf-8")
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("guide/ip-check.md", agents)
        ip_cmds = re.findall(r"python\s+(ip/[A-Za-z0-9_./-]+\.py)", text)
        self.assertGreater(len(ip_cmds), 0)
        for script_rel in ip_cmds:
            self.assertTrue((ROOT / Path(script_rel)).is_file(), script_rel)
        blocks = JSON_BLOCK_RE.findall(text)
        self.assertGreater(len(blocks), 0)
        for idx, block in enumerate(blocks, 1):
            with self.subTest(example=idx):
                json.loads(block)


if __name__ == "__main__":
    unittest.main()
