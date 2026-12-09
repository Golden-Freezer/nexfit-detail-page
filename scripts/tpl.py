"""작은 HTML 채움 엔진."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
import re
from typing import Any


class TemplateError(ValueError):
    """채움 문법이 올바르지 않을 때 발생한다."""


_TOKEN = re.compile(r"{{\s*([#^/]?)\s*([A-Za-z0-9_.-]+)\s*}}")
_RAW = re.compile(r"{{{\s*([A-Za-z0-9_.-]+)\s*}}}")
_RAW_KEYS = frozenset({"fonts", "style", "sections"})


def _parse(source: str) -> list[tuple[Any, ...]]:
    root: list[tuple[Any, ...]] = []
    stack: list[tuple[str | None, list[tuple[Any, ...]]]] = [(None, root)]
    cursor = 0
    for match in _TOKEN.finditer(source):
        if match.start() > cursor:
            stack[-1][1].append(("text", source[cursor : match.start()]))
        marker, name = match.groups()
        if marker in {"#", "^"}:
            children: list[tuple[Any, ...]] = []
            stack[-1][1].append(("block", marker, name, children))
            stack.append((name, children))
        elif marker == "/":
            if len(stack) == 1 or stack[-1][0] != name:
                raise TemplateError(f"닫는 블록이 맞지 않습니다: {name}")
            stack.pop()
        else:
            stack[-1][1].append(("value", name))
        cursor = match.end()
    if cursor < len(source):
        stack[-1][1].append(("text", source[cursor:]))
    if len(stack) != 1:
        raise TemplateError(f"닫히지 않은 블록이 있습니다: {stack[-1][0]}")
    return root


def _lookup(contexts: list[Any], name: str) -> Any:
    if name == ".":
        current = contexts[-1]
        return current.get(".") if isinstance(current, Mapping) and "." in current else current
    parts = name.split(".")
    for context in reversed(contexts):
        if not isinstance(context, Mapping) or parts[0] not in context:
            continue
        value: Any = context[parts[0]]
        for part in parts[1:]:
            if not isinstance(value, Mapping) or part not in value:
                value = None
                break
            value = value[part]
        return value
    return None


def _present(value: Any) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) > 0
    return True


def _escaped(value: Any) -> str:
    if value is None:
        return ""
    text = escape(str(value), quote=True).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "<br>")


def _draw(nodes: list[tuple[Any, ...]], contexts: list[Any]) -> str:
    output: list[str] = []
    for node in nodes:
        if node[0] == "text":
            output.append(node[1])
            continue
        if node[0] == "value":
            output.append(_escaped(_lookup(contexts, node[1])))
            continue
        _, marker, name, children = node
        value = _lookup(contexts, name)
        if marker == "^":
            if not _present(value):
                output.append(_draw(children, contexts))
            continue
        if not _present(value):
            continue
        if isinstance(value, (list, tuple)):
            for item in value:
                local = item if isinstance(item, Mapping) else {".": item}
                output.append(_draw(children, [*contexts, local]))
        elif isinstance(value, Mapping):
            output.append(_draw(children, [*contexts, value]))
        else:
            output.append(_draw(children, contexts))
    return "".join(output)


def render(source: str, values: Mapping[str, Any]) -> str:
    """일반 조각을 이스케이프하며 채운다."""

    if "{{{" in source or "}}}" in source:
        raise TemplateError("일반 조각에는 날 HTML 자리를 쓸 수 없습니다.")
    return _draw(_parse(source), [values])


def render_page(source: str, values: Mapping[str, str]) -> str:
    """페이지 틀의 세 날 HTML 자리만 채운다."""

    found = set(_RAW.findall(source))
    unknown = found - _RAW_KEYS
    missing = _RAW_KEYS - found
    if unknown or missing:
        detail = ", ".join(sorted(unknown or missing))
        raise TemplateError(f"페이지 자리를 확인해 주세요: {detail}")
    rendered = _RAW.sub(lambda match: str(values[match.group(1)]), source)
    if _TOKEN.search(rendered) or "{{{" in rendered:
        raise TemplateError("페이지 틀에 처리하지 못한 자리가 있습니다.")
    return rendered
