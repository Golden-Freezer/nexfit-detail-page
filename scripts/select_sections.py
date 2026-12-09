"""상품 자료에 맞는 섹션 후보를 만들고 선택 계획을 검사한다."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import sys
from typing import Any

try:
    from .skeleton import (
        choose_variant, evidence_allows, mixed_seed, order_sections, ranks_for,
        section_order_distance, seed_for, seeded_order, surface_issues,
    )
except ImportError:
    from skeleton import (
        choose_variant, evidence_allows, mixed_seed, order_sections, ranks_for,
        section_order_distance, seed_for, seeded_order, surface_issues,
    )


ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ("hook_3step", "main_cut", "cta", "spec_table")
FILLERS = ("sub2_div_page", "petit_div", "product_exposure")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".svg", ".avif"}


class ValidationProblem(ValueError):
    pass


class FileProblem(OSError):
    pass


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "사용법 오류: 명령과 폴더를 확인해 주세요.\n")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise FileProblem(f"파일을 읽을 수 없습니다: {path}") from exc
    except json.JSONDecodeError as exc:
        raise FileProblem(f"JSON 형식을 확인해 주세요: {path}") from exc


def _history(product_dir: Path) -> list[dict[str, Any]]:
    path = product_dir / "history.json"
    if not path.exists():
        return []
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise FileProblem("history.json 형식을 확인해 주세요.")
    return [row for row in data["runs"] if isinstance(row, dict)]


def _cert_images(product_dir: Path) -> list[Path]:
    folder = product_dir / "certs"
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)


def _research_values(research: Any) -> tuple[str, list[str], set[str], int, str | None]:
    if not isinstance(research, dict) or not isinstance(research.get("product"), dict):
        raise FileProblem("research.json 형식을 확인해 주세요.")
    category = research["product"].get("category")
    if not isinstance(category, str) or not category:
        raise FileProblem("research.json의 상품 카테고리를 확인해 주세요.")
    personas = [item for item in research.get("personas", []) if isinstance(item, str)]
    evidence = {item for item in research.get("evidence", []) if isinstance(item, str)}
    photos = research.get("photos", [])
    photo_count = len(photos) if isinstance(photos, list) else 0
    color = research.get("color")
    return category, personas, evidence, photo_count, color if isinstance(color, str) else None


def _usable(meta: dict[str, Any], category: str, evidence: set[str], certs: bool) -> bool:
    return (
        category not in meta.get("categoryBlock", [])
        and all(item in evidence for item in meta.get("evidence", []))
        and evidence_allows(str(meta.get("section", "")), evidence, certs)
    )


def _rgb_lch(color: str | None) -> tuple[float, float] | None:
    if not isinstance(color, str) or re.fullmatch(r"#[0-9A-Fa-f]{6}", color) is None:
        return None
    rgb = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in rgb]
    x = (0.4124564 * linear[0] + 0.3575761 * linear[1] + 0.1804375 * linear[2]) / 0.95047
    y = 0.2126729 * linear[0] + 0.7151522 * linear[1] + 0.072175 * linear[2]
    z = (0.0193339 * linear[0] + 0.119192 * linear[1] + 0.9503041 * linear[2]) / 1.08883
    pivot = lambda value: value ** (1 / 3) if value > 0.008856 else 7.787 * value + 16 / 116
    fx, fy, fz = pivot(x), pivot(y), pivot(z)
    a, b = 500 * (fx - fy), 200 * (fy - fz)
    return math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def _palette_ids(concept: dict[str, Any], color: str | None) -> list[str]:
    palettes = list(concept.get("palettes", []))
    product = _rgb_lch(color)
    if product is None or product[0] < 15:
        return [str(row["id"]) for row in palettes[:3]]
    hue = product[1]
    distance = lambda row: min(abs(float(row.get("accentHue", 0)) - hue), 360 - abs(float(row.get("accentHue", 0)) - hue))
    scored = [(row, 0.0 if float(row.get("accentChroma", 0)) < 30 else distance(row)) for row in palettes]
    open_rows = [row for row in scored if not (float(row[0].get("accentChroma", 0)) >= 30 and row[1] > 120)]
    pool = open_rows or scored
    return [str(row[0]["id"]) for row in sorted(pool, key=lambda row: (row[1], palettes.index(row[0])))[:3]]


def _concept_candidates(
    concepts: list[dict[str, Any]], category: str, seed: str,
    recent: list[str], previous: str | None, color: str | None,
) -> list[dict[str, Any]]:
    open_rows = [row for row in concepts if category not in row.get("categoryBlock", []) and row.get("id") != previous]
    ranked = sorted(open_rows, key=lambda row: (
        category not in row.get("categories", []), mixed_seed(seed, "concept", row.get("id")),
    ))
    recent_set = set(recent)
    ranked = [row for row in ranked if row.get("id") not in recent_set] + [row for row in ranked if row.get("id") in recent_set]
    return [{
        "id": row["id"], "palettes": _palette_ids(row, color),
        "why": "카테고리 적합" if category in row.get("categories", []) else "범용 컨셉",
    } for row in ranked[:5]]


def _composition(open_sections: set[str], target: int, seed: str, turn: int) -> list[str]:
    if not all(section in open_sections for section in REQUIRED):
        raise ValidationProblem("필수 섹션 후보가 부족합니다.")
    point_count = 2 + mixed_seed(seed, "point-count", turn) % 2 if "point_div" in open_sections else 0
    sub_count = 1 + mixed_seed(seed, "sub-count", turn) % 2 if "sub_div" in open_sections else 0
    chosen = [*REQUIRED, *(["point_div"] * point_count), *(["sub_div"] * sub_count)]
    reserved = set(REQUIRED) | {"point_div", "sub_div"} | set(FILLERS)
    core = seeded_order(sorted(open_sections - reserved), seed, "sections", turn)
    chosen.extend(core[:max(0, target - len(chosen))])
    if len(chosen) < target:
        fillers = seeded_order([item for item in FILLERS if item in open_sections], seed, "fillers", turn)
        chosen.extend(fillers[:target - len(chosen)])
    if len(chosen) < 18:
        raise ValidationProblem("사용 가능한 섹션이 18개보다 적습니다.")
    return chosen[:22]


def _section_candidates(
    section: str, metas: list[dict[str, Any]], concept: str, personas: list[str],
    previous: set[str], photo_count: int, seed: str, nth: int,
) -> tuple[list[dict[str, Any]], list[Any]]:
    persona_set = set(personas)
    ranked = sorted(metas, key=lambda row: (
        concept not in row.get("concepts", []), not bool(persona_set & set(row.get("personas", []))),
        row.get("id") in previous, mixed_seed(seed, "template", section, nth, row.get("id")),
    ))[:3]
    shown: list[Any] = []
    for row in ranked:
        missing = max(0, int(row.get("photos", 0)) - photo_count)
        shown.append({"id": row["id"], "needs_images": missing} if missing else row["id"])
    return ranked, shown


def _pick_templates(rows: list[tuple[str, list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    picked: list[dict[str, Any]] = []
    for section, candidates in rows:
        previous = picked[-1] if picked else None
        safe = [row for row in candidates if previous is None or (
            row["id"] != previous["id"]
            and row["id"] not in previous.get("notNextTo", [])
            and previous["id"] not in row.get("notNextTo", [])
        )]
        if not safe:
            raise ValidationProblem(f"이웃 규칙을 만족하는 템플릿이 없습니다: {section}")
        picked.append(safe[0])
    return picked


def _surfaces(metas: list[dict[str, Any]], seed: str) -> list[str]:
    surfaces: list[str] = []
    counts: dict[str, int] = {}
    dark_max = math.floor(len(metas) * 0.3)
    for index, meta in enumerate(metas):
        allowed = list(meta.get("surfaces", []))
        open_rows = [value for value in allowed if not (
            (value == "D" and counts.get("D", 0) >= dark_max)
            or (len(surfaces) >= 2 and surfaces[-1] == surfaces[-2] == value)
        )]
        if not open_rows:
            raise ValidationProblem(f"바탕 규칙을 만족할 수 없습니다: {meta.get('id')}")
        value = min(open_rows, key=lambda item: (
            bool(surfaces and item == surfaces[-1]), counts.get(item, 0), mixed_seed(seed, "surface", index, item),
        ))
        surfaces.append(value)
        counts[value] = counts.get(value, 0) + 1
    return surfaces


def propose(product_dir: Path, output_dir: Path, root: Path = ROOT) -> Path:
    product_dir, output_dir = product_dir.resolve(), output_dir.resolve()
    if not product_dir.is_dir() or not output_dir.is_dir():
        raise FileProblem("상품 폴더와 결과 폴더를 확인해 주세요.")
    if product_dir.name != output_dir.name:
        raise FileProblem("상품 폴더와 결과 폴더 이름이 다릅니다.")
    research = _read_json(output_dir / "research.json")
    index = _read_json(root / "templates" / "index.json")
    concept_data = _read_json(root / "templates" / "concepts.json")
    metas = index.get("templates", []) if isinstance(index, dict) else []
    concepts = concept_data.get("concepts", []) if isinstance(concept_data, dict) else []
    if not isinstance(metas, list) or not isinstance(concepts, list):
        raise FileProblem("템플릿 목록 형식을 확인해 주세요.")
    category, personas, evidence, photo_count, color = _research_values(research)
    history = _history(product_dir)
    previous = history[-1] if history else {}
    run, seed = len(history) + 1, seed_for(product_dir.name, len(history) + 1)
    variant = choose_variant(seed, previous.get("variant") if isinstance(previous.get("variant"), str) else None)
    recent = [row.get("concept") for row in history[-3:] if isinstance(row.get("concept"), str)]
    concept_rows = _concept_candidates(concepts, category, seed, recent, previous.get("concept"), color)
    if not concept_rows or not concept_rows[0]["palettes"]:
        raise ValidationProblem("사용 가능한 컨셉이나 색 조합이 없습니다.")
    certs = bool(_cert_images(product_dir))
    usable = [row for row in metas if isinstance(row, dict) and _usable(row, category, evidence, certs)]
    by_section: dict[str, list[dict[str, Any]]] = {}
    for row in usable:
        by_section.setdefault(str(row.get("section")), []).append(row)
    target = 20 + mixed_seed(seed, "length") % 3
    previous_sections = previous.get("sections") if isinstance(previous.get("sections"), list) else []
    best: tuple[float, list[str]] | None = None
    for turn in range(64):
        sections = order_sections(_composition(set(by_section), target, seed, turn), variant, seed, turn)
        distance = section_order_distance(sections, previous_sections) if previous_sections else 1.0
        if best is None or distance > best[0]:
            best = (distance, sections)
        if distance >= 0.3:
            break
    assert best is not None
    sections = best[1]
    previous_templates = set(previous.get("templates", [])) if isinstance(previous.get("templates"), list) else set()
    occurrences: dict[str, int] = {}
    candidate_rows: list[dict[str, Any]] = []
    draft_rows: list[tuple[str, list[dict[str, Any]]]] = []
    for section in sections:
        nth = occurrences.get(section, 0)
        occurrences[section] = nth + 1
        ranked, shown = _section_candidates(
            section, by_section[section], concept_rows[0]["id"], personas,
            previous_templates, photo_count, seed, nth,
        )
        visible_surfaces = [value for value in ("W", "N", "T", "D") if any(value in row.get("surfaces", []) for row in ranked)]
        candidate_rows.append({"section": section, "candidates": shown, "surfaces": visible_surfaces})
        draft_rows.append((section, ranked))
    picked = _pick_templates(draft_rows)
    surfaces = _surfaces(picked, seed)
    draft = {
        "product": product_dir.name, "run": run, "seed": seed, "variant": variant,
        "concept": concept_rows[0]["id"], "palette": concept_rows[0]["palettes"][0],
        "sections": [{"template": row["id"], "surface": surface} for row, surface in zip(picked, surfaces)],
    }
    result = {
        "product": product_dir.name, "run": run, "seed": seed, "variant": variant,
        "length": len(sections), "concepts": concept_rows, "sections": candidate_rows,
        "avoid": {
            "concepts": recent, "variant": previous.get("variant"),
            "templates": sorted(previous_templates),
        },
        "draft": draft,
    }
    destination = output_dir / "candidates.json"
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destination


def validate_plan(output_dir: Path, root: Path = ROOT) -> list[str]:
    output_dir = output_dir.resolve()
    if not output_dir.is_dir():
        raise FileProblem(f"결과 폴더가 없습니다: {output_dir}")
    product_dir = output_dir.parent.parent / "products" / output_dir.name
    if not product_dir.is_dir():
        raise FileProblem(f"상품 폴더가 없습니다: {product_dir}")
    plan = _read_json(output_dir / "plan.json")
    research = _read_json(output_dir / "research.json")
    index = _read_json(root / "templates" / "index.json")
    concept_data = _read_json(root / "templates" / "concepts.json")
    if not isinstance(plan, dict):
        raise FileProblem("plan.json 형식을 확인해 주세요.")
    category, _, evidence, _, _ = _research_values(research)
    metas = {row["id"]: row for row in index.get("templates", [])}
    concepts = {row["id"]: row for row in concept_data.get("concepts", [])}
    rows = plan.get("sections")
    issues: list[str] = []
    if not isinstance(rows, list):
        return ["sections 목록이 없습니다."]
    if not 18 <= len(rows) <= 22:
        issues.append("섹션 수는 18~22개여야 합니다.")
    parsed: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.get("template") not in metas:
            issues.append(f"{number}번 템플릿을 찾을 수 없습니다.")
            continue
        parsed.append((row, metas[row["template"]]))
    sections = [meta["section"] for _, meta in parsed]
    if len(sections) >= 2 and sections[:2] != ["hook_3step", "main_cut"]:
        issues.append("처음은 hook_3step 다음 main_cut이어야 합니다.")
    if len(sections) >= 2 and sections[-2:] != ["cta", "spec_table"]:
        issues.append("끝은 cta 다음 spec_table이어야 합니다.")
    variant = plan.get("variant")
    try:
        ranks = ranks_for(str(variant))
    except ValueError:
        issues.append("변형 값을 확인해 주세요.")
        ranks = ranks_for("base")
    if any(ranks.get(left, 11) > ranks.get(right, 11) for left, right in zip(sections, sections[1:])):
        issues.append("섹션 순서 띠가 맞지 않습니다.")
    certs = bool(_cert_images(product_dir))
    for number, (row, meta) in enumerate(parsed, 1):
        if not _usable(meta, category, evidence, certs):
            issues.append(f"{number}번 섹션에 필요한 근거가 없습니다.")
        if row.get("surface") not in meta.get("surfaces", []):
            issues.append(f"{number}번 바탕을 템플릿에서 쓸 수 없습니다.")
        if number > 1:
            previous_meta = parsed[number - 2][1]
            if meta["id"] == previous_meta["id"]:
                issues.append(f"{number}번에 같은 템플릿이 이어집니다.")
            if meta["id"] in previous_meta.get("notNextTo", []) or previous_meta["id"] in meta.get("notNextTo", []):
                issues.append(f"{number - 1}번과 {number}번 템플릿을 붙일 수 없습니다.")
    issues.extend(surface_issues([row.get("surface") for row, _ in parsed]))
    concept = concepts.get(plan.get("concept"))
    if concept is None:
        issues.append("컨셉을 찾을 수 없습니다.")
    elif plan.get("palette") not in {row.get("id") for row in concept.get("palettes", [])}:
        issues.append("색 조합을 찾을 수 없습니다.")
    # 조립하면 같은 회차가 기록에 남는다. 다 만든 뒤 고칠 때는 그 기록을 직전 실행으로 보지 않는다.
    history = [row for row in _history(product_dir) if row.get("run") != plan.get("run")]
    if history:
        previous = history[-1]
        if plan.get("concept") == previous.get("concept"):
            issues.append("직전 실행과 다른 컨셉을 골라 주세요.")
        old_sections = previous.get("sections") if isinstance(previous.get("sections"), list) else []
        if old_sections and section_order_distance(sections, old_sections) < 0.3:
            issues.append("직전 실행과 섹션 순서 거리가 0.3보다 작습니다.")
    return issues


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = KoreanParser(description="섹션 후보를 만들고 선택 계획을 검사합니다.")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("propose", help="candidates.json 만들기")
    make.add_argument("product", help="products/<상품> 폴더")
    make.add_argument("output", help="output/<상품> 폴더")
    check = commands.add_parser("check", help="plan.json 검사")
    check.add_argument("output", help="output/<상품> 폴더")
    try:
        args = parser.parse_args(argv)
        if args.command == "propose":
            destination = propose(Path(args.product), Path(args.output), root)
            print(f"완료: {destination}")
            return 0
        issues = validate_plan(Path(args.output), root)
    except SystemExit as exc:
        return int(exc.code)
    except ValidationProblem as exc:
        print(f"검사 실패: {exc}", file=sys.stderr)
        return 1
    except (FileProblem, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"파일 오류: {exc}", file=sys.stderr)
        return 2
    if issues:
        print("검사 실패: " + " / ".join(issues), file=sys.stderr)
        return 1
    print("검사 통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
