"""글꼴 목록(templates/fonts.json)으로 페이지의 제목·본문·포인트 글꼴을 정하고 불러오는 태그를 만든다."""

from __future__ import annotations

from html import escape
import json
from pathlib import Path
from typing import Any

ROLES = ("head", "body", "point")
ROLE_NAMES = {"head": "제목", "body": "본문", "point": "포인트"}
GENERIC = {"sans-serif", "serif", "monospace", "cursive", "fantasy"}


def load_catalog(root: Path) -> dict[str, dict[str, Any]]:
    data = json.loads((root / "templates" / "fonts.json").read_text(encoding="utf-8"))
    return {row["family"]: row for row in data["fonts"]}


def families(value: str) -> list[str]:
    return [part.strip().strip("\"'") for part in value.split(",") if part.strip()]


def stack(value: str) -> str:
    """CSS font-family 값. 이름마다 따옴표를 붙이고 끝에 기본 글꼴을 둔다."""
    names = [name for name in families(value) if name.lower() not in GENERIC]
    return ", ".join(['"' + name.replace('"', "") + '"' for name in names] + ["sans-serif"])


def choose(concept_fonts: dict[str, Any], override: Any, catalog: dict[str, dict[str, Any]]) -> tuple[dict[str, str], list[str]]:
    """컨셉 글꼴에 plan.json의 fonts(사용자가 고른 글꼴)를 덮어 쓴다. (쓸 글꼴, 문제 목록)을 돌려준다."""
    problems: list[str] = []
    chosen = {role: str(concept_fonts.get(role) or "") for role in ROLES}
    if override is not None:
        if not isinstance(override, dict) or not override or set(override) - set(ROLES):
            problems.append("plan.json의 fonts에는 head·body·point만 적어 주세요.")
            override = {}
        for role, name in override.items():
            row = catalog.get(name) if isinstance(name, str) else None
            if row is None:
                problems.append(f"글꼴 목록(templates/fonts.json)에 없는 글꼴입니다: {name}")
            elif role not in row.get("roles", []):
                problems.append(f"'{name}'은 {ROLE_NAMES[role]} 글꼴로 쓰지 않습니다. templates/fonts.json의 roles를 확인해 주세요.")
            else:
                chosen[role] = name if role == "point" else f"{name}, Pretendard"
    if not chosen["body"]:
        chosen["body"] = "Pretendard"
    if not chosen["head"]:
        chosen["head"] = "Pretendard"
    for role in ROLES:
        for name in families(chosen[role]):
            if name.lower() not in GENERIC and name not in catalog:
                problems.append(f"글꼴 목록(templates/fonts.json)에 없는 글꼴입니다: {name}")
    return chosen, problems


def css_variables(chosen: dict[str, str]) -> dict[str, str]:
    head = stack(chosen["head"])
    # 포인트 글꼴에는 한글이 없을 수 있어 제목 글꼴로 이어 준다.
    point = ", ".join(['"' + name + '"' for name in families(chosen["point"])] + [head]) if chosen["point"] else head
    return {"font-head": head, "font-body": stack(chosen["body"]), "font-point": point}


def tags(chosen: dict[str, str], catalog: dict[str, dict[str, Any]]) -> tuple[str, str]:
    """(<link> 태그들, @font-face 규칙들)을 돌려준다."""
    urls: list[str] = []
    faces: list[str] = []
    for role in ROLES:
        for name in families(chosen[role]):
            row = catalog.get(name)
            if row is None:
                continue
            urls.extend(row.get("css", []))
            for face in row.get("faces", []):
                kind = "woff2" if face["url"].endswith(".woff2") else "woff"
                faces.append(
                    f'@font-face{{font-family:"{name}";src:url("{face["url"]}") format("{kind}");'
                    f'font-weight:{int(face["weight"])};font-display:swap}}'
                )
    links = "\n".join(f'<link rel="stylesheet" href="{escape(url, quote=True)}">' for url in dict.fromkeys(urls))
    return links, "".join(dict.fromkeys(faces))
