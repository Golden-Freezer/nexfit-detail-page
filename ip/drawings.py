"""검색된 디자인 도면을 내려받고 한눈에 보는 시트 그림(sheet-1.png …)을 만든다."""

from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

try:
    from . import kipris
except ImportError:
    import kipris


PER_SHEET = 30
COLS = 5
ROWS = 6
CELL_W = 240
CELL_H = 260
IMG_H = 175
PAD = 12
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_-]+")
STATUS_LABELS = {"registered": "등록", "pending": "출원·심사", "dead": "소멸·거절", "unknown": "기타"}


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, f"사용법 오류: {message}\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = KoreanParser(
        prog="python ip/drawings.py",
        description="디자인 도면을 내려받고 30개씩 묶은 시트 이미지를 만듭니다.",
    )
    parser.add_argument("workdir", help="design.json이 있는 작업 폴더")
    parser.add_argument("--dead", type=int, default=0, metavar="N", help="소멸·거절 디자인 추가 수집 수 (기본 0)")
    parser.add_argument("--max", type=int, default=60, dest="max_items", help="최대 수집 건수 (기본 60)")
    return parser


def safe_app_filename(app_no: str) -> str:
    cleaned = SAFE_NAME_RE.sub("_", app_no.strip()).strip("_")
    return cleaned or "unknown"


def _load_design_items(workdir: Path) -> list[dict[str, Any]]:
    path = workdir / "design.json"
    if not path.is_file():
        raise FileNotFoundError(f"design.json이 없습니다: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    queries = data.get("queries", []) if isinstance(data, dict) else []
    items: list[dict[str, Any]] = []
    for entry in queries:
        if not isinstance(entry, dict) or not entry.get("ok"):
            continue
        for item in entry.get("items", []):
            if isinstance(item, dict) and item.get("applicationNumber"):
                items.append(item)
    return items


def select_designs(items: list[dict[str, Any]], *, dead_limit: int, max_items: int) -> list[dict[str, Any]]:
    seen: set[str] = set()
    live_reg: list[dict[str, Any]] = []
    live_pend: list[dict[str, Any]] = []
    dead_list: list[dict[str, Any]] = []
    for item in items:
        app_no = str(item.get("applicationNumber", "")).strip()
        if not app_no or app_no in seen:
            continue
        seen.add(app_no)
        st = item.get("status", "unknown")
        if st == "registered":
            live_reg.append(item)
        elif st == "pending":
            live_pend.append(item)
        elif st == "dead":
            dead_list.append(item)
    selected = live_reg + live_pend
    if dead_limit > 0:
        selected.extend(dead_list[:dead_limit])
    return selected[:max_items]


def _load_font(ImageFont: Any, size: int) -> Any:
    windir = Path(os.environ.get("WINDIR", "C:\\Windows"))
    candidates = [
        windir / "Fonts" / "malgun.ttf",
        Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
        Path("/Library/Fonts/AppleSDGothicNeo.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
    ]
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _trim_text(text: str, max_chars: int) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= max_chars else clean[: max_chars - 1] + "…"


def _to_rgb(im: Any, Image: Any) -> Any:
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return im.convert("RGB")


def _build_sheet(
    chunk: list[dict[str, Any]], drawings_dir: Path, sheet_path: Path, Image: Any, ImageDraw: Any, ImageFont: Any,
) -> None:
    rows = max(1, (len(chunk) + COLS - 1) // COLS)
    width = COLS * CELL_W + (COLS + 1) * PAD
    height = rows * CELL_H + (rows + 1) * PAD
    canvas = Image.new("RGB", (width, height), (248, 249, 251))
    draw = ImageDraw.Draw(canvas)
    font_bold = _load_font(ImageFont, 13)
    font_small = _load_font(ImageFont, 12)

    for idx, item in enumerate(chunk):
        col = idx % COLS
        row = idx // COLS
        x0 = PAD + col * (CELL_W + PAD)
        y0 = PAD + row * (CELL_H + PAD)
        draw.rectangle([x0, y0, x0 + CELL_W, y0 + CELL_H], fill=(255, 255, 255), outline=(215, 220, 226))

        app_no = str(item.get("applicationNumber", ""))
        img_path = drawings_dir / f"{safe_app_filename(app_no)}.png"
        box_w, box_h = CELL_W - 12, IMG_H - 10
        if img_path.is_file():
            try:
                with Image.open(img_path) as raw:
                    thumb = _to_rgb(raw, Image)
                thumb.thumbnail((box_w, box_h), Image.Resampling.LANCZOS)
                px = x0 + (CELL_W - thumb.width) // 2
                py = y0 + 6 + (box_h - thumb.height) // 2
                canvas.paste(thumb, (px, py))
            except OSError:
                draw.text((x0 + 14, y0 + 75), "도면 열기 실패", fill=(150, 155, 160), font=font_small)
        else:
            draw.rectangle([x0 + 8, y0 + 8, x0 + CELL_W - 8, y0 + IMG_H - 4], fill=(242, 244, 247))
            draw.text((x0 + 18, y0 + 78), "도면 없음", fill=(130, 136, 145), font=font_small)

        raw_status = item.get("applicationStatus") or STATUS_LABELS.get(item.get("status", "unknown"), "기타")
        article = item.get("articleName") or "-"
        ty = y0 + IMG_H + 4
        draw.text((x0 + 10, ty), _trim_text(app_no, 22), fill=(25, 31, 40), font=font_bold)
        draw.text((x0 + 10, ty + 20), _trim_text(str(raw_status), 22), fill=(65, 80, 100), font=font_small)
        draw.text((x0 + 10, ty + 39), _trim_text(str(article), 20), fill=(90, 96, 105), font=font_small)

    canvas.save(sheet_path, format="PNG")


def main(
    argv: list[str] | None = None,
    *,
    root: Path | None = None,
    opener: Any = None,
    usage_path: Path | None = None,
    month: str | None = None,
) -> int:
    repo_root = root if root is not None else kipris.ROOT
    kipris.safe_console()
    args = _build_parser().parse_args(argv)
    if args.dead < 0 or args.max_items < 1:
        print("사용법 오류: --dead 는 0 이상, --max 는 1 이상이어야 합니다.", file=sys.stderr)
        return 2

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("Pillow가 없습니다. python -m pip install -r requirements.txt 를 실행해 주세요.", file=sys.stderr)
        return 2

    workdir = Path(args.workdir)
    try:
        all_items = _load_design_items(workdir)
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(f"파일 오류: {exc}", file=sys.stderr)
        return 2

    selected = select_designs(all_items, dead_limit=args.dead, max_items=args.max_items)
    if not selected:
        print("수집할 디자인이 없습니다.")
        return 0

    drawings_dir = workdir / "drawings"
    drawings_dir.mkdir(parents=True, exist_ok=True)
    u_path = usage_path if usage_path is not None else kipris.default_usage_path(repo_root)
    client = kipris.KiprisClient(opener=opener, usage_path=u_path, month=month)

    downloaded = 0
    skipped = 0
    failed = 0
    for item in selected:
        app_no = str(item.get("applicationNumber", ""))
        dest = drawings_dir / f"{safe_app_filename(app_no)}.png"
        if dest.is_file():
            skipped += 1
            continue
        url = (item.get("imageUrl") or "").strip()
        if not url:
            failed += 1
            print(f"도면 실패: {app_no} (도면 주소 없음)", file=sys.stderr)
            continue
        try:
            raw_bytes = client.download_drawing(url)
            with Image.open(io.BytesIO(raw_bytes)) as im:
                rgb = _to_rgb(im, Image)
                rgb.save(dest, format="PNG")
            downloaded += 1
        except kipris.KiprisError as exc:
            failed += 1
            print(f"도면 실패: {app_no} ({exc.category})", file=sys.stderr)
        except OSError:
            failed += 1
            print(f"도면 실패: {app_no} (저장 오류)", file=sys.stderr)

    sheets: list[str] = []
    for sheet_idx in range(0, len(selected), PER_SHEET):
        chunk = selected[sheet_idx : sheet_idx + PER_SHEET]
        num = sheet_idx // PER_SHEET + 1
        sheet_path = workdir / f"sheet-{num}.png"
        _build_sheet(chunk, drawings_dir, sheet_path, Image, ImageDraw, ImageFont)
        sheets.append(sheet_path.name)

    print(
        f"도면 정리 완료: 대상 {len(selected)}건 "
        f"(받음 {downloaded}, 기존 건너뜀 {skipped}, 실패 {failed}) | 시트: {', '.join(sheets)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
