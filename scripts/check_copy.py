"""선택 계획에 맞춰 작성한 문구와 이미지 경로를 검사한다."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any
import unicodedata

try:
    from .motion_rules import motion_issues
except ImportError:
    from motion_rules import motion_issues


ROOT = Path(__file__).resolve().parents[1]
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".svg", ".avif"}
KIND_NAMES = {
    "number": "수치", "efficacy": "효능", "safety": "안전",
    "eco": "친환경", "medical": "의학", "certification": "인증",
}


class FileProblem(OSError):
    pass


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "사용법 오류: 결과 폴더 하나를 지정해 주세요.\n")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise FileProblem(f"파일을 읽을 수 없습니다: {path}") from exc
    except json.JSONDecodeError as exc:
        raise FileProblem(f"JSON 형식을 확인해 주세요: {path}") from exc


def _required(value: Any) -> bool:
    return value is not None and value is not False and value != [] and (
        not isinstance(value, str) or bool(value.strip())
    )


def _chars(value: str) -> int:
    return len(value.replace("\r", "").replace("\n", ""))


def _lines(value: str) -> int:
    return value.replace("\r\n", "\n").replace("\r", "\n").count("\n") + 1


# 끝 줄이 이 글자 수 이하(공백 제외)면 조사·서술어 한 어절만 남은 외톨이 줄이다.
ORPHAN_MAX_CHARS = 3


def _line_width(line: str) -> float:
    """한 줄 폭 어림(한글 글자 = 1). lineChars와 같은 단위다."""
    width = 0.0
    for char in line:
        if char.isspace():
            width += 0.3
        elif unicodedata.east_asian_width(char) in ("W", "F"):
            width += 1.0
        elif char.isascii() and char.isalnum():
            width += 0.6
        else:
            width += 0.5
    return width


def _normalize(value: str) -> str:
    return re.sub(r"[\W_]+", "", value.lower(), flags=re.UNICODE)


def _image_path_ok(value: Any) -> bool:
    if not isinstance(value, str) or "\\" in value:
        return False
    path = PurePosixPath(value)
    return (
        not path.is_absolute() and ".." not in path.parts and len(path.parts) >= 2
        and path.parts[0] in {"photos", "certs", "images"}
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _image_rule_issues(
    images: list[tuple[str, str]], user_photos: set[str], output_dir: Path, product_dir: Path,
) -> list[str]:
    """컷은 모두 새로 만든다: 판매자 사진 그대로 쓰기, 같은 이미지 두 번 쓰기, 판매자 사진 복사본을 잡는다."""
    issues: list[str] = []
    first_use: dict[str, str] = {}
    for where, value in images:
        if value.startswith("photos/") and value not in user_photos:
            issues.append(f"{where}: 판매자 사진 '{value}'을 그대로 쓰지 않습니다. images/ 경로로 적고 4단계에서 새로 만들어 주세요(사용자가 그대로 넣어 달라고 한 사진만 userPhotos에 적고 씁니다)")
        if value.startswith("certs/"):
            continue
        if value in first_use:
            issues.append(f"{where}: 이미지 '{value}'를 {first_use[value]}에서 이미 썼습니다. 칸마다 다른 컷을 써 주세요")
        else:
            first_use[value] = where
    photos_dir = product_dir / "photos"
    seller = {}
    if photos_dir.is_dir():
        for path in photos_dir.iterdir():
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES and f"photos/{path.name}" not in user_photos:
                seller[_digest(path)] = path.name
    if seller:
        made = [output_dir / value for _, value in images if value.startswith("images/")]
        thumbs = output_dir / "thumbnails"
        if thumbs.is_dir():
            made += [path for path in sorted(thumbs.iterdir()) if path.suffix.lower() in IMAGE_SUFFIXES]
        for path in dict.fromkeys(made):
            if path.is_file() and _digest(path) in seller:
                name = path.relative_to(output_dir).as_posix()
                issues.append(f"이미지·{name}: 판매자 사진 '{seller[_digest(path)]}'을 복사한 파일입니다. 새로 만들어 주세요")
    return issues


def _cert_images(product_dir: Path) -> bool:
    folder = product_dir / "certs"
    return folder.is_dir() and any(
        path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES for path in folder.iterdir()
    )


def _rules(root: Path) -> tuple[list[dict[str, str]], list[tuple[str, re.Pattern[str]]], list[re.Pattern[str]], list[re.Pattern[str]], re.Pattern[str]]:
    banned = _read_json(root / "scripts" / "rules" / "banned.json")
    claims = _read_json(root / "scripts" / "rules" / "claims.json")
    try:
        patterns = [(row["kind"], re.compile(row["pattern"], re.I)) for row in claims["patterns"]]
        negatives = [re.compile(value, re.I) for value in claims.get("negativePatterns", [])]
        disclaimers = [re.compile(value, re.I) for value in claims.get("disclaimerPatterns", [])]
        names = sorted((str(value) for value in claims.get("certificationNames", [])), key=len, reverse=True)
        cert_names = re.compile(r"(?<![A-Za-z])(?:" + "|".join(re.escape(value) for value in names) + r")(?![A-Za-z])", re.I)
    except (KeyError, TypeError, re.error) as exc:
        raise FileProblem("주장 규칙 형식을 확인해 주세요.") from exc
    if not isinstance(banned, list):
        raise FileProblem("금지 표현 규칙 형식을 확인해 주세요.")
    return banned, patterns, negatives, disclaimers, cert_names


def _near(patterns: list[re.Pattern[str]], text: str, start: int, end: int) -> bool:
    window = text[max(0, start - 20):min(len(text), end + 20)]
    return any(pattern.search(window) for pattern in patterns)


def _supported(term: str, facts: list[str]) -> bool:
    key = _normalize(term)
    return bool(key) and any(key in fact for fact in facts)


def _text_issues(
    value: str, definition: dict[str, Any], banned: list[dict[str, str]],
    patterns: list[tuple[str, re.Pattern[str]]], negatives: list[re.Pattern[str]],
    disclaimers: list[re.Pattern[str]], cert_names: re.Pattern[str],
    facts: list[str], has_certs: bool,
) -> list[str]:
    issues: list[str] = []
    maximum = definition.get("maxChars")
    if isinstance(maximum, int) and _chars(value) > maximum:
        issues.append(f"글자 수 {_chars(value)}자가 상한 {maximum}자를 넘습니다")
    max_lines = definition.get("maxLines")
    if isinstance(max_lines, int) and _lines(value) > max_lines:
        issues.append(f"줄 수 {_lines(value)}줄이 상한 {max_lines}줄을 넘습니다")
    rows = [row.strip() for row in value.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    line_chars = definition.get("lineChars")
    if isinstance(line_chars, (int, float)):
        for number, row in enumerate(rows, 1):
            if _line_width(row) > line_chars:
                issues.append(f"{number}번째 줄 '{row}'이 한 줄 폭(한글 약 {int(line_chars)}자)을 넘어 화면에서 다시 끊깁니다. 의미 단위에서 \\n으로 나눠 주세요")
    if len(rows) >= 2 and 0 < len(rows[-1].replace(" ", "")) <= ORPHAN_MAX_CHARS:
        issues.append(f"끝 줄 '{rows[-1]}'이 너무 짧습니다. 앞 줄과 나누는 곳을 바꿔 주세요")
    lowered = value.lower()
    for row in banned:
        text = row.get("text") if isinstance(row, dict) else None
        if isinstance(text, str) and text.lower() in lowered:
            issues.append(f"금지 표현 '{text}': {row.get('why', '사용할 수 없음')}")
    for kind, pattern in patterns:
        for match in pattern.finditer(value):
            term = match.group(0).strip()
            if kind != "certification" and _near(disclaimers, value, match.start(), match.end()):
                continue
            if kind == "certification" and _near(negatives, value, match.start(), match.end()):
                issues.append(f"부정 문맥의 인증 표현 '{term}'")
            elif not _supported(term, facts):
                issues.append(f"근거 없는 {KIND_NAMES.get(kind, kind)} 주장 '{term}'")
    for match in cert_names.finditer(value):
        term = match.group(0)
        if _near(negatives, value, match.start(), match.end()):
            issues.append(f"부정 문맥의 인증 이름 '{term}'")
        elif not has_certs:
            issues.append(f"인증 이미지가 없는 인증 이름 '{term}'")
        elif not _supported(term, facts):
            issues.append(f"근거 없는 인증 이름 '{term}'")
    return list(dict.fromkeys(issues))


def _slot_issues(
    value: Any, definition: dict[str, Any], path: str,
    text_args: tuple[Any, ...], images: list[tuple[str, str]] | None = None,
) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    required = bool(definition.get("required"))
    if not _required(value):
        if required:
            issues.append((path, "필수 슬롯이 비었습니다"))
        return issues
    kind = definition.get("type")
    if kind == "text":
        if not isinstance(value, str):
            return [(path, "글 슬롯 형식이 올바르지 않습니다")]
        return [(path, reason) for reason in _text_issues(value, definition, *text_args)]
    if kind == "image":
        if not _image_path_ok(value):
            return [(path, "이미지 경로가 허용 범위를 벗어났습니다")]
        if images is not None:
            images.append((path, value))
        return []
    if kind != "list" or not isinstance(value, list):
        return [(path, "목록 슬롯 형식이 올바르지 않습니다")]
    minimum, maximum = int(definition.get("min", 0)), int(definition.get("max", definition.get("min", 0)))
    if not minimum <= len(value) <= maximum:
        issues.append((path, f"목록 개수 {len(value)}개가 {minimum}~{maximum}개 범위를 벗어났습니다"))
    fields = definition.get("fields", {})
    for index, item in enumerate(value, 1):
        if not fields:
            if not isinstance(item, str) or not item.strip():
                issues.append((f"{path}[{index}]", "목록 값이 비었거나 문자열이 아닙니다"))
            else:
                issues.extend((f"{path}[{index}]", reason) for reason in _text_issues(item, definition, *text_args))
            continue
        if not isinstance(item, dict):
            issues.append((f"{path}[{index}]", "목록 항목 형식이 올바르지 않습니다"))
            continue
        for field, field_def in fields.items():
            issues.extend(_slot_issues(item.get(field), field_def, f"{path}[{index}].{field}", text_args, images))
    issues.extend(_row_issues(value, definition, path))
    return issues


def _row_issues(value: list[Any], definition: dict[str, Any], path: str) -> list[tuple[str, str]]:
    """rowChars가 있는 목록은 한 줄에 나란히 놓이는 칩이다. 이름 폭과 칩마다의 여백(itemPad)을 합쳐 본다."""
    row_chars = definition.get("rowChars")
    if not isinstance(row_chars, (int, float)):
        return []
    chips = [item for item in value if isinstance(item, dict)]
    texts = [name for name, field in definition.get("fields", {}).items() if field.get("type") == "text"]
    names = [item[name].strip() for item in chips for name in texts if isinstance(item.get(name), str)]
    used = round(sum(_line_width(name) for name in names), 1)
    room = row_chars - float(definition.get("itemPad", 0)) * len(chips)
    if used <= room:
        return []
    return [(path, f"칩 {len(chips)}개 이름을 합친 폭(한글 약 {used:g}자)이 한 줄(한글 약 {int(room)}자)을 넘어 "
                   "마지막 칩이 다음 줄로 떨어집니다. 이름을 두세 글자로 줄여 주세요")]


def validate_copy(output_dir: Path, root: Path = ROOT) -> list[str]:
    output_dir = output_dir.resolve()
    if not output_dir.is_dir():
        raise FileProblem(f"결과 폴더가 없습니다: {output_dir}")
    product_dir = output_dir.parent.parent / "products" / output_dir.name
    if not product_dir.is_dir():
        raise FileProblem(f"상품 폴더가 없습니다: {product_dir}")
    plan = _read_json(output_dir / "plan.json")
    copy = _read_json(output_dir / "copy.json")
    research = _read_json(output_dir / "research.json")
    index = _read_json(root / "templates" / "index.json")
    if not all(isinstance(value, dict) for value in (plan, copy, research, index)):
        raise FileProblem("입력 JSON 형식을 확인해 주세요.")
    planned, copied = plan.get("sections"), copy.get("sections")
    if not isinstance(planned, list) or not isinstance(copied, list):
        raise FileProblem("계획과 문구의 sections 목록을 확인해 주세요.")
    templates = {row["id"]: row for row in index.get("templates", [])}
    fact_rows = research.get("facts", [])
    facts = [_normalize(row.get("text", "")) for row in fact_rows if isinstance(row, dict) and isinstance(row.get("text"), str)] if isinstance(fact_rows, list) else []
    banned, patterns, negatives, disclaimers, cert_names = _rules(root)
    text_args = (banned, patterns, negatives, disclaimers, cert_names, facts, _cert_images(product_dir))
    issues: list[str] = []
    images: list[tuple[str, str]] = []
    user_photos = copy.get("userPhotos", [])
    if not isinstance(user_photos, list) or not all(isinstance(value, str) for value in user_photos):
        issues.append("전체·userPhotos: 사용자가 고른 사진 경로 목록 형식을 확인해 주세요")
        user_photos = []
    if len(planned) != len(copied):
        issues.append("전체·sections: 계획과 문구의 섹션 수가 다릅니다")
    for number, plan_row in enumerate(planned, 1):
        if not isinstance(plan_row, dict):
            issues.append(f"{number}·template: 계획 형식이 올바르지 않습니다")
            continue
        if number > len(copied) or not isinstance(copied[number - 1], dict):
            issues.append(f"{number}·sections: 문구 섹션이 없습니다")
            continue
        copy_row = copied[number - 1]
        template_id = plan_row.get("template")
        if copy_row.get("template") != template_id:
            issues.append(f"{number}·template: 계획과 순서 또는 템플릿이 다릅니다")
            continue
        meta = templates.get(template_id)
        if meta is None:
            issues.append(f"{number}·template: 템플릿을 찾을 수 없습니다")
            continue
        values = copy_row.get("slots")
        if not isinstance(values, dict):
            issues.append(f"{number}·slots: 슬롯 형식이 올바르지 않습니다")
            continue
        for name, definition in meta.get("slots", {}).items():
            found: list[tuple[str, str]] = []
            for path, reason in _slot_issues(values.get(name), definition, name, text_args, found):
                issues.append(f"{number}·{path}: {reason}")
            images.extend((f"{number}·{path}", value) for path, value in found)
    issues.extend(_image_rule_issues(images, set(user_photos), output_dir, product_dir))
    no_motion = copy.get("noMotion", False)
    if not isinstance(no_motion, bool):
        issues.append("전체·noMotion: true 또는 false로 적어 주세요")
        no_motion = False
    issues.extend(motion_issues(images, output_dir, no_motion))
    return list(dict.fromkeys(issues))


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = KoreanParser(
        usage="python scripts/check_copy.py output/<상품>",
        description="계획에 맞는 문구와 이미지 경로인지 검사합니다.",
    )
    parser.add_argument("output", help="output/<상품> 폴더")
    try:
        args = parser.parse_args(argv)
        issues = validate_copy(Path(args.output), root)
    except SystemExit as exc:
        return int(exc.code)
    except (FileProblem, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"파일 오류: {exc}", file=sys.stderr)
        return 2
    if issues:
        print("\n".join(issues), file=sys.stderr)
        return 1
    print("검사 통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
