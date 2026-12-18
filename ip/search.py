"""KIPRIS Plus에서 디자인·특허·실용신안·상표를 검색해 JSON으로 저장한다."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping
import json
from pathlib import Path
import sys
from typing import Any

try:
    from . import kipris
except ImportError:
    import kipris


KIND_LABELS = {"design": "디자인", "patent": "특허·실용신안", "trademark": "상표"}
STATUS_ORDER = (("registered", "등록"), ("pending", "출원·심사"), ("dead", "소멸·거절"), ("unknown", "기타"))


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, f"사용법 오류: {message}\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = KoreanParser(
        prog="python ip/search.py",
        description="KIPRIS Plus에서 비슷한 등록 디자인·특허·실용신안·상표를 찾습니다.",
    )
    parser.add_argument("workdir", nargs="?", help="결과를 저장할 작업 폴더 (예: output/ip/2026-12-18-상품)")
    parser.add_argument("--design", action="append", default=[], metavar="말", help="디자인 물품명 검색어")
    parser.add_argument("--patent", action="append", default=[], metavar="말", help="특허·실용신안 명칭 검색어")
    parser.add_argument("--trademark", action="append", default=[], metavar="말", help="상표명 검색어")
    parser.add_argument("--include-dead", action="store_true", help="소멸·거절 디자인도 함께 검색")
    parser.add_argument("--max-calls", type=int, default=20, help="최대 요청 수 상한 (기본 20)")
    parser.add_argument("--check-key", action="store_true", help="API 키가 설정돼 있는지만 확인")
    return parser


def _dedup_queries(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        text = raw.strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _load_existing_queries(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict) and isinstance(data.get("queries"), list):
        return [row for row in data["queries"] if isinstance(row, dict) and isinstance(row.get("query"), str)]
    return []


def _merge_queries(existing: list[dict[str, Any]], fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_query = {row["query"]: row for row in fresh}
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in existing:
        q = row["query"]
        if q in by_query:
            merged.append(by_query[q])
            seen.add(q)
        else:
            merged.append(row)
    for row in fresh:
        if row["query"] not in seen:
            merged.append(row)
    return merged


def _save_kind_file(workdir: Path, kind: str, include_dead: bool, fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
    path = workdir / f"{kind}.json"
    merged = _merge_queries(_load_existing_queries(path), fresh)
    payload = {"kind": kind, "include_dead": include_dead, "queries": merged}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return merged


def _status_summary(items: list[dict[str, Any]]) -> str:
    counts = Counter(item.get("status", "unknown") for item in items)
    parts = [f"{label} {counts[key]}" for key, label in STATUS_ORDER if counts.get(key)]
    return ", ".join(parts) if parts else "항목 없음"


def _top_live_articles(design_entries: list[dict[str, Any]], limit: int = 8) -> list[tuple[str, int]]:
    seen_apps: set[str] = set()
    articles: Counter[str] = Counter()
    for entry in design_entries:
        if not entry.get("ok"):
            continue
        for item in entry.get("items", []):
            app_no = item.get("applicationNumber", "")
            if not app_no or app_no in seen_apps:
                continue
            if item.get("status") not in ("registered", "pending"):
                continue
            seen_apps.add(app_no)
            name = (item.get("articleName") or "").strip()
            if name:
                articles[name] += 1
    return articles.most_common(limit)


def _key_missing_message() -> str:
    return (
        "KIPRIS API 키가 설정되어 있지 않습니다.\n"
        "guide/ip-check.md 의 '키 받는 법' 절을 보고 무료 인증키를 받아 .env 파일에 넣어 주세요."
    )


def main(
    argv: list[str] | None = None,
    *,
    root: Path | None = None,
    env: Mapping[str, str] | None = None,
    opener: Any = None,
    usage_path: Path | None = None,
    month: str | None = None,
) -> int:
    repo_root = root if root is not None else kipris.ROOT
    kipris.safe_console()
    args = _build_parser().parse_args(argv)

    api_key = kipris.load_api_key(repo_root, env)
    if args.check_key:
        if not api_key:
            print(_key_missing_message(), file=sys.stderr)
            return 2
        print("키 확인 완료: KIPRIS API 키가 설정되어 있습니다.")
        return 0

    if not args.workdir:
        print("사용법 오류: 결과를 저장할 작업 폴더를 지정해 주세요.", file=sys.stderr)
        return 2

    plan = {
        "design": _dedup_queries(args.design),
        "patent": _dedup_queries(args.patent),
        "trademark": _dedup_queries(args.trademark),
    }
    planned_calls = sum(len(qs) for qs in plan.values())
    if planned_calls == 0:
        print("사용법 오류: --design, --patent, --trademark 중 하나 이상을 입력해 주세요.", file=sys.stderr)
        return 2
    if args.max_calls < 1:
        print("사용법 오류: --max-calls 는 1 이상이어야 합니다.", file=sys.stderr)
        return 2
    if planned_calls > args.max_calls:
        print(
            f"요청 수({planned_calls}건)가 상한(--max-calls {args.max_calls})을 넘어 실행하지 않았습니다.\n"
            "검색어를 줄이거나 사용자 확인 뒤 --max-calls 값을 올려 주세요.",
            file=sys.stderr,
        )
        return 1
    if not api_key:
        print(_key_missing_message(), file=sys.stderr)
        return 2

    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    u_path = usage_path if usage_path is not None else kipris.default_usage_path(repo_root)
    client = kipris.KiprisClient(api_key, opener=opener, usage_path=u_path, month=month)

    any_failed = False
    merged_design: list[dict[str, Any]] = []
    for kind in ("design", "patent", "trademark"):
        queries = plan[kind]
        if not queries:
            continue
        fresh: list[dict[str, Any]] = []
        for q in queries:
            try:
                total, items = client.search(kind, q, include_dead=args.include_dead)
                truncated = total > kipris.NUM_OF_ROWS
                entry = {
                    "query": q, "ok": True, "reason": "",
                    "total": total, "truncated": truncated, "items": items,
                }
                trunc_mark = " [잘림]" if truncated else ""
                print(
                    f"[{KIND_LABELS[kind]}] '{q}' - 전체 {total}건 / 받음 {len(items)}건"
                    f"{trunc_mark} ({_status_summary(items)})"
                )
            except kipris.KiprisError as exc:
                any_failed = True
                entry = {
                    "query": q, "ok": False, "reason": str(exc),
                    "total": 0, "truncated": False, "items": [],
                }
                print(f"[{KIND_LABELS[kind]}] '{q}' - 실패: {exc}", file=sys.stderr)
            fresh.append(entry)
        saved = _save_kind_file(workdir, kind, args.include_dead, fresh)
        if kind == "design":
            merged_design = saved

    top_articles = _top_live_articles(merged_design)
    if top_articles:
        ranked = ", ".join(f"{name}({cnt})" for name, cnt in top_articles)
        print(f"살아 있는 디자인 물품명 상위: {ranked}")

    month_key = month or kipris._month_key()
    month_total = kipris.read_usage(u_path).get(month_key, 0)
    remaining = max(0, kipris.MONTHLY_FREE_LIMIT - month_total)
    print(
        f"이번 실행 호출: {client.calls_made}건 | "
        f"{month_key} 누적: {month_total}건 (무료 월 {kipris.MONTHLY_FREE_LIMIT:,}건 기준 남은 수: {remaining:,}건)"
    )
    return 1 if any_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
