"""findings.json을 검사하고 권리 조사 보고서(report.html·PDF)를 만든다."""

from __future__ import annotations

import argparse
import base64
from datetime import datetime
import html
import json
import mimetypes
from pathlib import Path
import re
import sys
from typing import Any

try:
    from . import kipris
    from .drawings import safe_app_filename
except ImportError:
    import kipris
    from drawings import safe_app_filename


VERDICT_STYLES = {
    "보류 권고": ("#b71c1c", "#fdecea", "#f5c2c0"),
    "주의": ("#b25000", "#fff4e5", "#f8d3a8"),
    "큰 문제 못 찾음": ("#37474f", "#eceff1", "#cfd8dc"),
}
KIND_LABELS = {"design": "디자인", "patent": "특허·실용신안", "trademark": "상표"}
FOOTER_NOTICE = (
    "이 보고서는 공개 자료로 한 1차 확인이며 법률 판단이 아닙니다. "
    "사진과 도면 비교는 AI가 눈으로 견준 의견입니다. 최종 판단은 변리사에게 확인하세요."
)
BAD_FILENAME_RE = re.compile(r'[\\/:*?"<>|\r\n]+')
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RECORD_SPEC = {
    "design": ("registrationNumber", "articleName", "applicationDate", "registrationDate", "applicationStatus", ("applicantName",)),
    "patent": ("registerNumber", "inventionTitle", "applicationDate", "registerDate", "registerStatus", ("applicantName",)),
    "trademark": ("registrationNumber", "title", "applicationDate", "", "applicationStatus", ("regPrivilegeName", "applicantName")),
}

CSS = (
    "@page{size:A4;margin:14mm 14mm 16mm 14mm}*{box-sizing:border-box}"
    "body{margin:0;color:#1f2933;background:#fff;font:13px/1.6 'Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif}"
    ".wrap{max-width:780px;margin:0 auto;padding:20px 18px 28px}header{border-bottom:2px solid #1f2933;padding-bottom:10px;margin-bottom:16px}"
    "h1{margin:0 0 4px;font-size:22px}.sub{margin:0;color:#52606d;font-size:12px}"
    ".verdict{border:1.5px solid var(--vb);background:var(--vbg);border-radius:8px;padding:14px 16px;margin-bottom:18px}"
    ".badge{display:inline-block;padding:3px 10px;border-radius:999px;background:var(--vc);color:#fff;font-weight:700;font-size:13px;margin-bottom:6px}"
    ".verdict p{margin:0}section{margin:18px 0;page-break-inside:avoid}"
    "h2{font-size:15px;margin:0 0 8px;padding-bottom:4px;border-bottom:1px solid #d9e2ec;color:#102a43}"
    ".compare,.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px}.cols{gap:10px;margin:6px 0 0}"
    ".card{border:1px solid #d9e2ec;border-radius:6px;padding:10px;text-align:center;background:#fafbfc}"
    ".card img{max-width:100%;max-height:220px;object-fit:contain;display:block;margin:0 auto 6px}"
    ".cap,.muted{font-size:12px;color:#52606d}table{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:8px}"
    "th,td{border:1px solid #d9e2ec;padding:6px 8px;text-align:left;vertical-align:top}th{background:#f0f4f8;font-weight:700;white-space:nowrap}"
    ".box{border:1px solid #d9e2ec;border-radius:6px;padding:10px 12px;margin-bottom:10px}.box h3{margin:0 0 6px;font-size:13px}"
    "ul,ol{margin:4px 0 0;padding-left:18px}.tag-warn{color:#b25000;font-weight:700}"
    "footer{margin-top:22px;padding:12px 14px;background:#f4f6f8;border-top:2px solid #9fb3c8;font-size:12px;color:#334e68}"
)


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, f"사용법 오류: {message}\n")


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _data_uri(path: Path) -> str:
    mime, _ = mimetypes.guess_type(path.name)
    mime = mime if mime and mime.startswith("image/") else "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _table(headers: tuple[str, ...], rows: list[list[str]], *, raw_last: bool = False) -> str:
    ths = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    trs = [
        "<tr>" + "".join(f"<td>{v if (raw_last and i == len(r) - 1) else _esc(v)}</td>" for i, v in enumerate(r)) + "</tr>"
        for r in rows
    ]
    return f"<table><thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table>"


def _load_search_data(workdir: Path) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    records: dict[str, dict[str, dict[str, Any]]] = {"design": {}, "patent": {}, "trademark": {}}
    queries: dict[str, list[dict[str, Any]]] = {"design": [], "patent": [], "trademark": []}
    for kind in ("design", "patent", "trademark"):
        path = workdir / f"{kind}.json"
        if not path.is_file():
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        for entry in (raw.get("queries", []) if isinstance(raw, dict) else []):
            if isinstance(entry, dict):
                queries[kind].append(entry)
                for item in entry.get("items", []):
                    if isinstance(item, dict) and item.get("applicationNumber"):
                        records[kind].setdefault(str(item["applicationNumber"]), item)
    return records, queries


def _resolve_photo(raw_path: Any, workdir: Path, repo_root: Path) -> Path | None:
    if not isinstance(raw_path, str) or not raw_path.strip() or Path(raw_path.strip()).is_absolute():
        return None
    rel = Path(raw_path.strip())
    for base in (workdir.resolve(), repo_root.resolve()):
        try:
            resolved = (base / rel).resolve()
            if resolved.is_relative_to(base) and resolved.is_file():
                return resolved
        except OSError:
            continue
    return None


def _is_str_list(val: Any, *, min_len: int = 0, max_len: int | None = None, non_empty: bool = False) -> bool:
    if not isinstance(val, list) or len(val) < min_len or (max_len is not None and len(val) > max_len):
        return False
    return all(isinstance(x, str) and (not non_empty or bool(x.strip())) for x in val)


def validate_findings(
    findings: Any, workdir: Path, repo_root: Path, records: dict[str, dict[str, dict[str, Any]]],
) -> tuple[list[str], Path | None]:
    if not isinstance(findings, dict):
        return ["findings.json 최상위는 JSON 객체여야 합니다."], None
    errors: list[str] = []
    if not isinstance(findings.get("product"), str) or not findings["product"].strip():
        errors.append("product(상품 이름)를 비어 있지 않은 글로 적어 주세요.")
    photo_path = _resolve_photo(findings.get("photo"), workdir, repo_root)
    if photo_path is None:
        errors.append("photo 경로의 사진 파일을 찾을 수 없습니다(작업 폴더 또는 도구 폴더 기준 상대 경로).")
    date_val = findings.get("date")
    try:
        if not isinstance(date_val, str) or not DATE_RE.match(date_val):
            raise ValueError()
        datetime.strptime(date_val, "%Y-%m-%d")
    except ValueError:
        errors.append("date는 올바른 YYYY-MM-DD 형식이어야 합니다.")
    if findings.get("verdict") not in VERDICT_STYLES:
        errors.append("verdict는 '보류 권고', '주의', '큰 문제 못 찾음' 중 하나여야 합니다.")
    if not isinstance(findings.get("summary"), str) or not findings["summary"].strip():
        errors.append("summary(결론 설명)를 적어 주세요.")

    closest = findings.get("closest")
    if not isinstance(closest, list) or len(closest) > 3:
        errors.append("closest는 0~3개 항목의 목록이어야 합니다.")
    else:
        for idx, row in enumerate(closest, 1):
            if not isinstance(row, dict):
                errors.append(f"closest[{idx}]는 객체여야 합니다.")
                continue
            kind, app_no = row.get("kind"), row.get("applicationNumber")
            if kind not in KIND_LABELS:
                errors.append(f"closest[{idx}].kind는 design, patent, trademark 중 하나여야 합니다.")
            elif not isinstance(app_no, str) or app_no not in records[kind]:
                errors.append(f"closest[{idx}] 출원번호 '{app_no}'를 {kind}.json에서 찾을 수 없습니다.")
            elif kind == "design" and not (workdir / "drawings" / f"{safe_app_filename(app_no)}.png").is_file():
                errors.append(f"closest[{idx}] 디자인 도면 파일이 없습니다: drawings/{safe_app_filename(app_no)}.png")
            if not isinstance(row.get("why"), str) or not row["why"].strip():
                errors.append(f"closest[{idx}].why(고른 까닭)를 적어 주세요.")
            if not _is_str_list(row.get("same")) or not _is_str_list(row.get("different")):
                errors.append(f"closest[{idx}].same/different는 문자열 목록이어야 합니다.")

    for field, kind in (("patents", "patent"), ("trademarks", "trademark")):
        entries = findings.get(field)
        if not isinstance(entries, list):
            errors.append(f"{field}는 목록이어야 합니다.")
            continue
        for idx, row in enumerate(entries, 1):
            if not isinstance(row, dict):
                errors.append(f"{field}[{idx}]는 객체여야 합니다.")
                continue
            app_no = row.get("applicationNumber")
            if not isinstance(app_no, str) or app_no not in records[kind]:
                errors.append(f"{field}[{idx}] 출원번호 '{app_no}'를 {kind}.json에서 찾을 수 없습니다.")
            if not isinstance(row.get("note"), str) or not row["note"].strip():
                errors.append(f"{field}[{idx}].note를 적어 주세요.")

    if findings.get("invalidity") is not None and not isinstance(findings.get("invalidity"), str):
        errors.append("invalidity는 문자열 또는 null이어야 합니다.")
    if not _is_str_list(findings.get("next_steps"), min_len=1, max_len=5, non_empty=True):
        errors.append("next_steps는 1~5개의 비어 있지 않은 문장 목록이어야 합니다.")
    if not _is_str_list(findings.get("limits"), min_len=1, non_empty=True):
        errors.append("limits는 1개 이상의 비어 있지 않은 문장 목록이어야 합니다.")
    return errors, photo_path


def fmt_app_no(raw: Any) -> str:
    """출원번호 13자리(3020130010001)를 공보 꼴(30-2013-0010001)로 보인다. 다른 꼴은 그대로."""
    text = str(raw or "").strip()
    return f"{text[:2]}-{text[2:6]}-{text[6:]}" if re.fullmatch(r"\d{13}", text) else text


def fmt_date(raw: Any) -> str:
    """날짜 8자리(20130226)를 2013-02-26 꼴로 보인다. 다른 꼴은 그대로."""
    text = str(raw or "").strip()
    return f"{text[:4]}-{text[4:6]}-{text[6:]}" if re.fullmatch(r"\d{8}", text) else (text or "-")


def _record_fields(kind: str, item: dict[str, Any]) -> tuple[str, str, str, str, str, str]:
    reg_k, name_k, app_d_k, reg_d_k, st_k, owner_ks = RECORD_SPEC[kind]
    app_no = fmt_app_no(item.get("applicationNumber", ""))
    reg = str(item.get(reg_k) or "-")
    owner = next((str(item.get(k)) for k in owner_ks if item.get(k)), "-")
    num = f"{app_no} / {reg}" if reg != "-" else app_no
    return (
        num, str(item.get(name_k) or "-"), fmt_date(item.get(app_d_k)),
        fmt_date(item.get(reg_d_k)) if reg_d_k else "-", str(item.get(st_k) or "-"), owner,
    )


def render_html(
    findings: dict[str, Any], photo_path: Path, workdir: Path,
    records: dict[str, dict[str, dict[str, Any]]], queries: dict[str, list[dict[str, Any]]],
) -> str:
    product, date_str, verdict = findings["product"].strip(), findings["date"], findings["verdict"]
    vc, vbg, vb = VERDICT_STYLES[verdict]
    photo_uri, closest = _data_uri(photo_path), findings["closest"]
    parts: list[str] = []

    def add_section(title: str, body: str) -> None:
        parts.append(f"<section><h2>{len(parts) + 1}. {_esc(title)}</h2>{body}</section>")

    if closest:
        blocks, boxes = [], []
        for row in closest:
            kind, app_no = row["kind"], row["applicationNumber"]
            _, name, _, _, st, _ = _record_fields(kind, records[kind][app_no])
            draw = workdir / "drawings" / f"{safe_app_filename(app_no)}.png"
            media = f'<img src="{_data_uri(draw)}" alt="비교 도면">' if draw.is_file() else '<p class="muted">도면 파일 없음</p>'
            cap = f'{_esc(KIND_LABELS[kind])} · {_esc(fmt_app_no(app_no))} ({_esc(st)})<br>{_esc(name)}'
            blocks.append(f'<div class="compare"><div class="card"><img src="{photo_uri}" alt="조사 상품 사진"><div class="cap">조사 상품: {_esc(product)}</div></div><div class="card">{media}<div class="cap">{cap}</div></div></div>')
            same_li = "".join(f"<li>{_esc(s)}</li>" for s in row["same"]) or "<li>기재 없음</li>"
            diff_li = "".join(f"<li>{_esc(d)}</li>" for d in row["different"]) or "<li>기재 없음</li>"
            boxes.append(f'<div class="box"><h3>{_esc(KIND_LABELS[kind])} {_esc(fmt_app_no(app_no))}</h3><p><strong>고른 까닭:</strong> {_esc(row["why"])}</p><div class="cols"><div><strong>닮은 점</strong><ul>{same_li}</ul></div><div><strong>다른 점</strong><ul>{diff_li}</ul></div></div></div>')
        add_section("나란히 비교", "".join(blocks))
        info_rows = [[KIND_LABELS[r["kind"]], *_record_fields(r["kind"], records[r["kind"]][r["applicationNumber"]])] for r in closest]
        add_section("등록 정보", _table(("종류", "출원/등록번호", "물품명·명칭", "출원일", "등록일", "상태", "권리자"), info_rows))
        add_section("닮은 점·다른 점", "".join(boxes))
    else:
        add_section(
            "나란히 비교",
            f'<div class="compare"><div class="card"><img src="{photo_uri}" alt="조사 상품 사진">'
            f'<div class="cap">조사 상품: {_esc(product)}</div></div>'
            '<div class="card"><p class="muted">검색 범위에서 겉모양이 바로 겹치는 등록 권리를 찾지 못했습니다.</p></div></div>',
        )
        add_section("등록 정보", '<p class="muted">비교 대상으로 고른 등록 권리가 없습니다.</p>')
        add_section("닮은 점·다른 점", '<p class="muted">비교 대상이 없어 생략했습니다.</p>')

    p_rows = [[num, name, st, owner, app_d, r["note"]] for r in findings["patents"]
              for num, name, app_d, _, st, owner in (_record_fields("patent", records["patent"][r["applicationNumber"]]),)]
    add_section("특허·실용신안", _table(("출원/등록번호", "명칭", "상태", "출원인", "출원일", "메모"), p_rows) if p_rows else '<p class="muted">별도로 추린 특허·실용신안 항목이 없습니다.</p>')

    t_rows = [[num, name, str(records["trademark"][r["applicationNumber"]].get("classificationCode") or "-"), st, owner, r["note"]]
              for r in findings["trademarks"]
              for num, name, _, _, st, owner in (_record_fields("trademark", records["trademark"][r["applicationNumber"]]),)]
    add_section("상표", _table(("출원/등록번호", "상표명", "상품류", "상태", "권리자", "메모"), t_rows) if t_rows else '<p class="muted">별도로 추린 상표 항목이 없습니다.</p>')

    inv = (findings.get("invalidity") or "").strip()
    if inv:
        add_section("무효 여지", f'<div class="box"><p>{_esc(inv)}</p></div>')

    add_section("다음에 할 일", "<ol>" + "".join(f"<li>{_esc(s)}</li>" for s in findings["next_steps"]) + "</ol>")

    scope_rows = [
        [
            KIND_LABELS[kind], str(e.get("query", "")), f"{int(e.get('total', 0) or 0)}건", f"{len(e.get('items', []))}건",
            '<span class="tag-warn">잘림 (500건 초과)</span>'
            if (bool(e.get("truncated")) or int(e.get("total", 0) or 0) > kipris.NUM_OF_ROWS)
            else ("정상" if e.get("ok") else f"실패: {_esc(e.get('reason', ''))}"),
        ]
        for kind in ("design", "patent", "trademark") for e in queries[kind]
    ]
    scope_html = _table(("종류", "검색어", "전체 건수", "받은 건수", "비고"), scope_rows, raw_last=True) if scope_rows else '<p class="muted">검색 기록 파일이 없습니다.</p>'
    add_section("조사 범위와 한계", scope_html + "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in findings["limits"]) + "</ul>")

    return (
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        f'<title>{_esc(product)} 권리 조사 보고서</title><style>{CSS}</style></head>'
        f'<body><div class="wrap"><header><h1>{_esc(product)} 권리 조사 보고서</h1>'
        f'<p class="sub">조사일 {_esc(date_str)} · 자료 KIPRIS Plus · NEX-IP 1차 조사</p></header>'
        f'<div class="verdict" style="--vc:{vc};--vbg:{vbg};--vb:{vb}">'
        f'<div class="badge">{_esc(verdict)}</div><p>{_esc(findings["summary"])}</p></div>'
        f'{"".join(parts)}<footer>{_esc(FOOTER_NOTICE)}</footer></div></body></html>\n'
    )


def _render_pdf(html_path: Path, pdf_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = None
        for kw in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
            try:
                browser = p.chromium.launch(headless=True, **kw)
                break
            except Exception:
                continue
        if browser is None:
            raise RuntimeError("브라우저를 열 수 없습니다.")
        try:
            page = browser.new_page()
            page.goto(html_path.resolve().as_uri(), wait_until="load")
            page.pdf(path=str(pdf_path), format="A4", print_background=True)
        finally:
            browser.close()


def _safe_product_name(name: str) -> str:
    return BAD_FILENAME_RE.sub("_", name.strip()).strip(" ._") or "상품"


def main(argv: list[str] | None = None, *, root: Path | None = None, pdf_renderer: Any = None) -> int:
    repo_root = root if root is not None else kipris.ROOT
    parser = KoreanParser(prog="python ip/report.py", description="findings.json을 검사하고 HTML·PDF 보고서를 만듭니다.")
    parser.add_argument("workdir", help="findings.json이 있는 작업 폴더")
    kipris.safe_console()
    workdir = Path(parser.parse_args(argv).workdir)
    findings_path = workdir / "findings.json"
    if not findings_path.is_file():
        print(f"파일 오류: findings.json이 없습니다 ({findings_path})", file=sys.stderr)
        return 1
    try:
        findings, (records, queries) = json.loads(findings_path.read_text(encoding="utf-8")), _load_search_data(workdir)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"파일 오류: JSON을 읽을 수 없습니다 ({exc})", file=sys.stderr)
        return 1

    errors, photo_path = validate_findings(findings, workdir, repo_root, records)
    if errors or photo_path is None:
        print("검사 실패: findings.json을 고쳐 주세요.\n" + "\n".join(f"- {e}" for e in errors), file=sys.stderr)
        return 1

    html_path = workdir / "report.html"
    html_path.write_text(render_html(findings, photo_path, workdir, records, queries), encoding="utf-8")
    pdf_path = workdir / f"{_safe_product_name(findings['product'])}_권리조사보고서_{findings['date']}.pdf"
    try:
        (_render_pdf if pdf_renderer is None else pdf_renderer)(html_path, pdf_path)
    except Exception:
        print(
            f"HTML 보고서 생성 완료: {html_path}\n"
            "안내: Playwright로 PDF를 만들지 못해 HTML만 저장했습니다. "
            "PDF로 바로 만들려면 'python -m pip install -r requirements.txt' 와 "
            "'python -m playwright install chromium' 을 실행해 주세요.\n"
            "지금은 report.html을 브라우저에서 열어 인쇄 → PDF로 저장할 수 있습니다."
        )
        return 0
    print(f"보고서 생성 완료: {pdf_path} (HTML: {html_path})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
