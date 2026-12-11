"""계획과 문구를 한 개의 상세페이지 HTML로 조립한다."""

from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any

try:
    from . import fonts as font_catalog
    from .tpl import TemplateError, render, render_page
except ImportError:
    import fonts as font_catalog
    from tpl import TemplateError, render, render_page


ROOT = Path(__file__).resolve().parents[1]
MIN_SECTIONS = 18
MAX_SECTIONS = 22


class ValidationProblem(ValueError):
    pass


class FileProblem(OSError):
    pass


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "사용법 오류: 결과 폴더 하나를 지정해 주세요.\n")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FileProblem(f"파일을 읽을 수 없습니다: {path}") from exc


def _read_json(path: Path) -> Any:
    try:
        return json.loads(_read_text(path))
    except json.JSONDecodeError as exc:
        raise FileProblem(f"JSON 형식을 확인해 주세요: {path}") from exc


def _required(value: Any) -> bool:
    return value is not None and value is not False and (not isinstance(value, str) or bool(value.strip())) and value != []


def _image_path(value: Any, output_dir: Path, product_dir: Path) -> tuple[str, Path]:
    if not isinstance(value, str) or "\\" in value:
        raise ValidationProblem("이미지 경로 형식이 올바르지 않습니다.")
    posix = PurePosixPath(value)
    if posix.is_absolute() or ".." in posix.parts or len(posix.parts) < 2:
        raise ValidationProblem(f"허용되지 않은 이미지 경로입니다: {value}")
    head = posix.parts[0]
    if head in {"photos", "certs"}:
        source = product_dir.joinpath(*posix.parts)
    elif head == "images":
        source = output_dir.joinpath(*posix.parts)
    else:
        raise ValidationProblem(f"허용되지 않은 이미지 경로입니다: {value}")
    if not source.is_file():
        raise ValidationProblem(f"이미지 파일이 없습니다: {value}")
    relative = os.path.relpath(source, output_dir).replace(os.sep, "/")
    return relative, source


def _slot_value(
    name: str,
    definition: dict[str, Any],
    value: Any,
    output_dir: Path,
    product_dir: Path,
) -> Any:
    kind = definition.get("type")
    required = bool(definition.get("required"))
    if not _required(value):
        if required:
            raise ValidationProblem(f"필수 슬롯이 비었습니다: {name}")
        return value
    if kind == "text":
        if not isinstance(value, str):
            raise ValidationProblem(f"글 슬롯 형식을 확인해 주세요: {name}")
        return value
    if kind == "image":
        return _image_path(value, output_dir, product_dir)[0]
    if kind != "list" or not isinstance(value, list):
        raise ValidationProblem(f"목록 슬롯 형식을 확인해 주세요: {name}")
    minimum = int(definition.get("min", 0))
    maximum = int(definition.get("max", minimum))
    if not minimum <= len(value) <= maximum:
        raise ValidationProblem(f"목록 개수가 범위를 벗어났습니다: {name}")
    fields = definition.get("fields", {})
    if not fields:
        if not all(isinstance(item, str) and item.strip() for item in value):
            raise ValidationProblem(f"목록 값을 확인해 주세요: {name}")
        return value
    converted: list[dict[str, Any]] = []
    for number, item in enumerate(value, 1):
        if not isinstance(item, dict):
            raise ValidationProblem(f"목록 항목 형식을 확인해 주세요: {name} {number}")
        row = dict(item)
        for field, field_def in fields.items():
            row[field] = _slot_value(f"{name}.{field}", field_def, item.get(field), output_dir, product_dir)
        converted.append(row)
    return converted


def _font_floor(selector: str) -> float:
    if ".legal" in selector:
        return 24
    if any(token in selector for token in (".t-hook", ".t-display", ".t-h1")):
        return 72
    if ".t-h2" in selector:
        return 60
    if any(token in selector for token in (".t-h3", ".t-body", ".t-body-b", ".t-table")):
        return 45
    if ".t-spec" in selector:  # 스펙 표 항목·값은 하한 40px
        return 40
    if any(token in selector for token in (".capsule", ".tag", ".mark")):
        return 32
    return 28


def _check_font_sizes(label: str, source: str) -> None:
    clean = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    rules = list(re.finditer(r"([^{}]+)\{([^{}]*)\}", clean))
    covered: list[tuple[int, int]] = []
    for rule in rules:
        covered.append(rule.span())
        selector, body = rule.groups()
        for match in re.finditer(r"font-size\s*:\s*([^;}]+)", body, flags=re.I):
            raw = match.group(1).strip()
            size_match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)px", raw)
            if not size_match:
                raise ValidationProblem(f"글자 크기는 px로 적어 주세요: {label}")
            size = float(size_match.group(1))
            if any(size < _font_floor(part) for part in selector.split(",")):
                raise ValidationProblem(f"글자 크기 하한보다 작습니다: {label} {raw}")
    outside = clean
    for start, end in reversed(covered):
        outside = outside[:start] + (" " * (end - start)) + outside[end:]
    for match in re.finditer(r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)px", outside, flags=re.I):
        if float(match.group(1)) < 28:
            raise ValidationProblem(f"글자 크기 하한보다 작습니다: {label}")


def _fragment(root: Path, file_name: str) -> tuple[Path, str]:
    relative = PurePosixPath(file_name)
    if relative.is_absolute() or ".." in relative.parts:
        raise FileProblem("조각 파일 경로가 올바르지 않습니다.")
    custom = root / "my" / "templates" / Path(*relative.parts)
    path = custom if custom.is_file() else root / "templates" / Path(*relative.parts)
    return path, _read_text(path)


def _concept_style(concept: dict[str, Any], palette: dict[str, Any], chosen: dict[str, str] | None = None) -> str:
    fonts = chosen or {role: str(concept["fonts"].get(role) or "") for role in font_catalog.ROLES}
    variables = {
        "c-bg": palette["bg"], "c-soft": palette["soft"], "c-tint": palette["tint"],
        "c-deep": palette["deep"], "c-ink": palette["ink"], "c-sub": palette["sub"],
        "c-accent": palette["accent"], "c-on-accent": palette["onAccent"],
        "c-on-deep": palette["onDeep"], "radius": f'{concept["radius"]}px',
        **font_catalog.css_variables(fonts),
    }
    accent_text = accent_text_color(palette)
    variables["c-accent-text"] = accent_text
    body = ";".join(f"--{key}:{value}" for key, value in variables.items())
    light = ".surf-D :is(.fill-W,.fill-N,.fill-T)"
    # 강조색 글자가 밝은 면에서 읽히지 않으면 형광 띠로 강조한다.
    if concept["emphasis"] == "band" or accent_text != palette["accent"]:
        emphasis = (".em{color:inherit;background:linear-gradient(transparent 58%,"
                    "color-mix(in srgb,var(--c-accent) 45%,transparent) 58%);box-decoration-break:clone}"
                    f"{light} .em{{color:inherit}}")
    else:
        emphasis = f".em{{color:var(--c-accent-text)}}{light} .em{{color:var(--c-accent-text)}}"
    return f":root{{{body}}}{emphasis}"


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(left: str, right: str) -> float:
    high, low = sorted((_luminance(left), _luminance(right)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def accent_text_color(palette: dict[str, Any]) -> str:
    """밝은 면(흰·회색·연한 면) 모두에서 큰 글자 대비 3 이상이면 강조색, 아니면 본문색."""
    surfaces = (palette["bg"], palette["soft"], palette["tint"])
    if min(contrast(palette["accent"], surface) for surface in surfaces) >= 3:
        return palette["accent"]
    return palette["ink"]


def _history(product_dir: Path, plan: dict[str, Any], planned: list[dict[str, Any]]) -> None:
    path = product_dir / "history.json"
    data = _read_json(path) if path.exists() else {"runs": []}
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise FileProblem("history.json 형식을 확인해 주세요.")
    entry = {
        "run": plan.get("run"), "date": date.today().isoformat(), "variant": plan.get("variant"),
        "concept": plan.get("concept"), "palette": plan.get("palette"),
        "sections": [item["template"].split(".", 1)[0] for item in planned],
        "templates": [item["template"] for item in planned],
    }
    runs = [old for old in data["runs"] if not isinstance(old, dict) or old.get("run") != entry["run"]]
    runs.append(entry)
    path.write_text(json.dumps({"runs": runs}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build(output_dir: Path, root: Path = ROOT) -> Path:
    output_dir = output_dir.resolve()
    if not output_dir.is_dir():
        raise FileProblem(f"결과 폴더가 없습니다: {output_dir}")
    product_dir = output_dir.parent.parent / "products" / output_dir.name
    if not product_dir.is_dir():
        raise FileProblem(f"상품 폴더가 없습니다: {product_dir}")
    plan = _read_json(output_dir / "plan.json")
    copy = _read_json(output_dir / "copy.json")
    index = _read_json(root / "templates" / "index.json")
    concepts_data = _read_json(root / "templates" / "concepts.json")
    planned = plan.get("sections") if isinstance(plan, dict) else None
    copied = copy.get("sections") if isinstance(copy, dict) else None
    if not isinstance(planned, list) or not MIN_SECTIONS <= len(planned) <= MAX_SECTIONS:
        raise ValidationProblem("섹션 수는 18~22개여야 합니다.")
    if not isinstance(copied, list) or len(copied) != len(planned):
        raise ValidationProblem("계획과 문구의 섹션 수가 다릅니다.")
    templates = {item["id"]: item for item in index.get("templates", [])}
    concepts = {item["id"]: item for item in concepts_data.get("concepts", [])}
    concept = concepts.get(plan.get("concept"))
    if concept is None:
        raise ValidationProblem("컨셉을 찾을 수 없습니다.")
    palette = next((item for item in concept.get("palettes", []) if item.get("id") == plan.get("palette")), None)
    if palette is None:
        raise ValidationProblem("색 조합을 찾을 수 없습니다.")
    chosen, font_problems = font_catalog.choose(concept["fonts"], plan.get("fonts"), font_catalog.load_catalog(root))
    if font_problems:
        raise ValidationProblem(font_problems[0])
    base_css = _read_text(root / "templates" / "base.css")
    custom_css_path = root / "my" / "style.css"
    custom_css = _read_text(custom_css_path) if custom_css_path.is_file() else ""
    _check_font_sizes("base.css", base_css)
    if custom_css:
        _check_font_sizes("my/style.css", custom_css)
    sections: list[str] = []
    for number, (plan_section, copy_section) in enumerate(zip(planned, copied), 1):
        if not isinstance(plan_section, dict) or not isinstance(copy_section, dict):
            raise ValidationProblem(f"섹션 형식을 확인해 주세요: {number}")
        template_id = plan_section.get("template")
        if template_id != copy_section.get("template"):
            raise ValidationProblem(f"계획과 문구의 순서가 다릅니다: {number}")
        meta = templates.get(template_id)
        if meta is None:
            raise ValidationProblem(f"템플릿을 찾을 수 없습니다: {template_id}")
        surface = plan_section.get("surface")
        if surface not in meta.get("surfaces", []):
            raise ValidationProblem(f"바탕 종류를 확인해 주세요: {template_id}")
        values = copy_section.get("slots")
        if not isinstance(values, dict):
            raise ValidationProblem(f"슬롯 형식을 확인해 주세요: {template_id}")
        converted = dict(values)
        for name, definition in meta.get("slots", {}).items():
            converted[name] = _slot_value(name, definition, values.get(name), output_dir, product_dir)
        converted["surface"] = surface
        path, source = _fragment(root, meta["file"])
        _check_font_sizes(str(path), source)
        sections.append(render(source, converted))
    fonts, faces = font_catalog.tags(chosen, font_catalog.load_catalog(root))
    # my/style.css는 컨셉 색보다 뒤에 둔다. 그래야 사용자가 정한 색 변수가 이긴다.
    style = "\n".join(part for part in (faces, base_css, _concept_style(concept, palette, chosen), custom_css) if part)
    page = render_page(_read_text(root / "templates" / "page.html"), {"fonts": fonts, "style": style, "sections": "\n".join(sections)})
    destination = output_dir / "page.html"
    destination.write_text(page, encoding="utf-8")
    # PC와 휴대폰 화면을 나란히 보는 미리보기. page.html을 그대로 불러온다.
    (output_dir / "preview.html").write_text(_read_text(root / "templates" / "preview.html"), encoding="utf-8")
    _history(product_dir, plan, planned)
    return destination


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = KoreanParser(
        usage="python scripts/render_page.py output/<상품>",
        description="계획과 문구를 상세페이지 HTML로 조립합니다.",
    )
    parser.add_argument("output", help="output/<상품> 폴더")
    try:
        args = parser.parse_args(argv)
        destination = build(Path(args.output), root)
    except SystemExit as exc:
        return int(exc.code)
    except ValidationProblem as exc:
        print(f"검사 실패: {exc}", file=sys.stderr)
        return 1
    except (FileProblem, OSError, KeyError, TypeError, TemplateError) as exc:
        print(f"파일 오류: {exc}", file=sys.stderr)
        return 2
    print(f"미리보기(PC·휴대폰 나란히): {destination.with_name('preview.html')}")
    print(f"완료: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
