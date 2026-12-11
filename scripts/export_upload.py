"""완성된 상세페이지와 대표이미지를 업로드용 폴더로 묶어 저장한다."""

from __future__ import annotations

import argparse
import base64
import io
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any
from urllib.parse import unquote


THUMB_SIZE = 1000
MB = 1024 * 1024
THUMB_QUALITIES = (92, 87, 82, 77, 72, 67, 62, 60)
JPG_QUALITIES = (90, 85, 80, 75, 70)
MAX_BLOCK_HEIGHT = 8500
WEBP_SOFT_BYTES = 5 * MB
WEBP_HARD_BYTES = 10 * MB
WEBP_QUALITIES = (80, 70, 60, 50)
MIN_ANIM_FRAMES = 8
MAX_ANIM_FRAMES = 72
DEFAULT_FRAME_MS = 67
THUMB_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}

JS_SET_IMGS = """async (sec, pairs) => {
  const imgs = sec.querySelectorAll('img');
  await Promise.all(pairs.map(([i, s]) => {
    const img = imgs[i];
    if (!img) return Promise.resolve();
    img.setAttribute('src', s);
    return img.decode().catch(() => {});
  }));
}"""

JS_CHECK_FONT = """() => {
  const raw = getComputedStyle(document.documentElement).getPropertyValue('--font-head').trim();
  if (!raw) return null;
  const first = raw.split(',')[0].trim().replace(/^["']|["']$/g, '');
  if (!first || ['sans-serif','serif','monospace','cursive','fantasy','system-ui'].includes(first.toLowerCase())) return null;
  const target = first.toLowerCase();
  const loaded = Array.from(document.fonts || []).some(f =>
    f.status === 'loaded' && (f.family || '').trim().replace(/^["']|["']$/g, '').toLowerCase() === target
  );
  return { name: first, loaded };
}"""


class ValidationProblem(ValueError):
    pass


class FileProblem(OSError):
    pass


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "사용법 오류: 결과 폴더 하나를 지정해 주세요.\n")


def _import_pillow() -> tuple[Any, Any]:
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise FileProblem("Pillow가 없습니다. python -m pip install -r requirements.txt 를 실행해 주세요.") from exc
    return Image, ImageOps


def _import_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise FileProblem("Playwright가 없습니다. python -m pip install -r requirements.txt 를 실행해 주세요.") from exc
    return sync_playwright


def _to_rgb(im: Any, Image: Any, ImageOps: Any) -> Any:
    fixed = ImageOps.exif_transpose(im)
    if fixed.mode in ("RGBA", "LA") or (fixed.mode == "P" and "transparency" in fixed.info):
        rgba = fixed.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return fixed.convert("RGB")


def _cover_resize(im: Any, target_w: int, target_h: int, Image: Any) -> Any:
    sw, sh = im.size
    if (sw, sh) == (target_w, target_h):
        return im.copy()
    dst_ratio = target_w / target_h
    cw, ch = (sh * dst_ratio, sh) if sw / sh > dst_ratio else (sw, sw / dst_ratio)
    left, top = (sw - cw) / 2.0, (sh - ch) / 2.0
    return im.resize((target_w, target_h), Image.Resampling.LANCZOS, box=(left, top, left + cw, top + ch))


def _encode_jpg(im: Any, qualities: tuple[int, ...], *, progressive: bool) -> bytes:
    data = b""
    for q in qualities:
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=q, optimize=True, progressive=progressive)
        data = buf.getvalue()
        if len(data) <= MB:
            return data
    return data


def _encode_webp(frames: list[Any], durations: list[int], quality: int) -> bytes:
    buf = io.BytesIO()
    frames[0].save(
        buf, format="WEBP", save_all=True, append_images=frames[1:],
        duration=durations, loop=0, quality=quality, method=4,
    )
    return buf.getvalue()


def _compress_anim_webp(frames: list[Any], durations: list[int]) -> tuple[bytes, int, int]:
    cur_frames, cur_durations, data = frames, durations, b""
    for q in WEBP_QUALITIES:
        data = _encode_webp(cur_frames, cur_durations, q)
        if len(data) <= WEBP_SOFT_BYTES:
            return data, len(cur_frames), sum(cur_durations)
    while len(data) > WEBP_SOFT_BYTES:
        next_frames = cur_frames[::2]
        if len(next_frames) < MIN_ANIM_FRAMES:
            break
        cur_durations = [
            cur_durations[i] + cur_durations[i + 1] if i + 1 < len(cur_durations) else cur_durations[i] * 2
            for i in range(0, len(cur_durations), 2)
        ]
        cur_frames = next_frames
        data = _encode_webp(cur_frames, cur_durations, WEBP_QUALITIES[-1])
    if len(data) > WEBP_HARD_BYTES:
        raise ValidationProblem(f"움직이는 섹션 용량이 10MB를 넘습니다: {len(data) / MB:.1f}MB")
    return data, len(cur_frames), sum(cur_durations)


def _reset_export_dir(output_dir: Path) -> Path:
    resolved_out = output_dir.resolve()
    export_dir = resolved_out / "업로드용"
    if export_dir.resolve().parent != resolved_out or export_dir.name != "업로드용":
        raise FileProblem("업로드용 폴더 경로가 올바르지 않습니다.")
    if export_dir.exists():
        shutil.rmtree(export_dir)
    (export_dir / "대표이미지").mkdir(parents=True, exist_ok=True)
    (export_dir / "상세페이지").mkdir(parents=True, exist_ok=True)
    return export_dir


def _export_thumbnails(thumb_files: list[Path], thumb_dir: Path, Image: Any, ImageOps: Any) -> int:
    for idx, src in enumerate(thumb_files, 1):
        try:
            with Image.open(src) as raw:
                rgb = _to_rgb(raw, Image, ImageOps)
        except OSError as exc:
            raise FileProblem(f"대표이미지를 열 수 없습니다: {src}") from exc
        square = _cover_resize(rgb, THUMB_SIZE, THUMB_SIZE, Image)
        data = _encode_jpg(square, THUMB_QUALITIES, progressive=False)
        name = "01_대표이미지.jpg" if idx == 1 else f"{idx:02d}_추가이미지.jpg"
        (thumb_dir / name).write_bytes(data)
    return len(thumb_files)


def _launch_browser(playwright: Any) -> Any:
    for kwargs in ({"channel": "msedge", "headless": True}, {"channel": "chrome", "headless": True}, {"headless": True}):
        try:
            return playwright.chromium.launch(**kwargs)
        except Exception:
            continue
    raise FileProblem("브라우저를 열 수 없습니다. python -m playwright install chromium 을 실행해 주세요.")


def _check_head_font(page: Any) -> None:
    info = page.evaluate(JS_CHECK_FONT)
    if info and not info["loaded"]:
        print(
            f"주의: 제목 글꼴 '{info['name']}'을 받지 못해 기본 글꼴로 저장했습니다. "
            "인터넷 연결을 허락하고 다시 실행해 주세요.",
            file=sys.stderr,
        )


def _resolve_anim_src(raw_src: str, output_dir: Path, Image: Any) -> Path | None:
    clean = unquote(raw_src.split("?", 1)[0].split("#", 1)[0]).strip()
    if not clean or clean.startswith(("http://", "https://", "data:", "blob:", "file:")):
        return None
    resolved_root = output_dir.resolve()
    try:
        candidate = (resolved_root / clean).resolve()
    except OSError:
        return None
    if not candidate.is_relative_to(resolved_root) or not candidate.is_file():
        return None
    try:
        with Image.open(candidate) as im:
            return candidate if im.format == "WEBP" and getattr(im, "n_frames", 1) > 1 else None
    except OSError:
        return None


def _extract_webp_data_urls(path: Path, Image: Any, ImageOps: Any) -> tuple[list[str], list[int]]:
    urls, durations = [], []
    last = None
    with Image.open(path) as im:
        for idx in range(getattr(im, "n_frames", 1)):
            im.seek(idx)
            dur = int(im.info.get("duration") or 0)
            dur = dur if dur > 0 else DEFAULT_FRAME_MS
            frame = _to_rgb(im, Image, ImageOps)
            raw = frame.tobytes()
            if raw == last:
                # 멈춰 있는 구간(같은 그림)은 한 장으로 합쳐 찍는 횟수와 메모리를 줄인다.
                durations[-1] += dur
                continue
            last = raw
            buf = io.BytesIO()
            frame.save(buf, format="JPEG", quality=90)
            urls.append("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"))
            durations.append(dur)
    while len(urls) > MAX_ANIM_FRAMES:
        # 너무 많으면 하나 걸러 빼고 시간은 합친다(전체 길이는 그대로).
        durations = [sum(durations[i:i + 2]) for i in range(0, len(durations), 2)]
        urls = urls[::2]
    return urls, durations


def _frame_at_time(durations: list[int], elapsed_ms: int) -> int:
    total = sum(durations)
    pos = elapsed_ms % total if total > 0 else 0
    acc = 0
    for idx, dur in enumerate(durations):
        acc += dur
        if pos < acc:
            return idx
    return len(durations) - 1


def _capture_animated_section(
    el: Any, anim_imgs: list[dict[str, Any]], Image: Any, ImageOps: Any
) -> tuple[list[Any], list[int]]:
    master = max(anim_imgs, key=lambda item: len(item["urls"]))
    master_durations: list[int] = master["durations"]
    originals = [[item["dom_idx"], item["orig_src"]] for item in anim_imgs]
    frames: list[Any] = []
    base_size: tuple[int, int] | None = None
    elapsed = 0
    try:
        for step, dur in enumerate(master_durations):
            updates = [
                [item["dom_idx"], item["urls"][step if item is master else _frame_at_time(item["durations"], elapsed)]]
                for item in anim_imgs
            ]
            el.evaluate(JS_SET_IMGS, updates)
            with Image.open(io.BytesIO(el.screenshot(type="png"))) as raw:
                frame = _to_rgb(raw, Image, ImageOps)
            if base_size is None:
                base_size = frame.size
            elif frame.size != base_size:
                frame = _cover_resize(frame, base_size[0], base_size[1], Image)
            frames.append(frame)
            elapsed += dur
    finally:
        # 다음 섹션 촬영에 영향이 없도록 원래 src로 되돌린다.
        el.evaluate(JS_SET_IMGS, originals)
    return frames, master_durations


def _write_jpg_record(
    detail_dir: Path, name: str, size: tuple[int, int], data: bytes, records: list[tuple[str, int, int, int]]
) -> None:
    if len(data) > MB:
        print(f"주의: {name} 용량이 1MB를 넘지만 단일 섹션이라 그대로 저장했습니다 ({len(data) / MB:.1f}MB).", file=sys.stderr)
    (detail_dir / name).write_bytes(data)
    w, h = size
    records.append((name, w, h, len(data)))
    print(f"[{len(records):02d}] {name} {w}×{h} {len(data) / MB:.1f}MB")


def _save_static_group(
    group: list[dict[str, Any]], detail_dir: Path, records: list[tuple[str, int, int, int]], Image: Any
) -> None:
    imgs = []
    for item in group:
        with Image.open(item["png"]) as raw:
            imgs.append(raw.convert("RGB"))
    canvas = Image.new("RGB", (max(im.width for im in imgs), sum(im.height for im in imgs)), (255, 255, 255))
    y = 0
    for im in imgs:
        canvas.paste(im, (0, y))
        y += im.height
    data = _encode_jpg(canvas, JPG_QUALITIES, progressive=True)
    if len(data) > MB and len(group) > 1:
        mid = len(group) // 2
        _save_static_group(group[:mid], detail_dir, records, Image)
        _save_static_group(group[mid:], detail_dir, records, Image)
        return
    file_no = len(records) + 1
    a, b = group[0]["num"], group[-1]["num"]
    name = f"{file_no:02d}_섹션{a:02d}.jpg" if a == b else f"{file_no:02d}_섹션{a:02d}-{b:02d}.jpg"
    _write_jpg_record(detail_dir, name, canvas.size, data, records)


def _save_sliced_section(
    item: dict[str, Any], detail_dir: Path, records: list[tuple[str, int, int, int]], Image: Any
) -> None:
    with Image.open(item["png"]) as raw:
        im = raw.convert("RGB")
    w, h = im.size
    for part, top in enumerate(range(0, h, MAX_BLOCK_HEIGHT), 1):
        bottom = min(top + MAX_BLOCK_HEIGHT, h)
        piece = im.crop((0, top, w, bottom))
        data = _encode_jpg(piece, JPG_QUALITIES, progressive=True)
        name = f"{len(records) + 1:02d}_섹션{item['num']:02d}-{part}.jpg"
        _write_jpg_record(detail_dir, name, (w, bottom - top), data, records)


def export_upload(output_dir: Path) -> tuple[Path, int, int]:
    if not output_dir.is_dir():
        raise FileProblem(f"결과 폴더가 없습니다: {output_dir}")
    page_path = output_dir / "page.html"
    if not page_path.is_file():
        raise FileProblem(f"page.html 파일이 없습니다: {page_path}")
    thumbs_src = output_dir / "thumbnails"
    if not thumbs_src.is_dir():
        raise FileProblem(f"thumbnails 폴더가 없습니다: {thumbs_src}")
    thumb_files = sorted(
        (p for p in thumbs_src.iterdir() if p.is_file() and p.suffix.lower() in THUMB_SUFFIXES),
        key=lambda p: p.name,
    )
    if not thumb_files:
        raise FileProblem(f"thumbnails 폴더에 그림 파일이 없습니다: {thumbs_src}")

    Image, ImageOps = _import_pillow()
    sync_playwright = _import_playwright()
    records: list[tuple[str, int, int, int]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        with sync_playwright() as p:
            browser = _launch_browser(p)
            try:
                page = browser.new_page(viewport={"width": 860, "height": 1400}, device_scale_factor=1)
                page.goto(page_path.resolve().as_uri(), wait_until="load", timeout=30000)
                page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
                page.evaluate("() => Promise.all(Array.from(document.images).map(i => i.decode().catch(() => {})))")
                page.wait_for_timeout(300)
                _check_head_font(page)

                sections = page.locator("main#page > section")
                count = sections.count()
                if count == 0:
                    raise ValidationProblem("page.html에 섹션이 없습니다.")

                export_dir = _reset_export_dir(output_dir)
                thumb_count = _export_thumbnails(thumb_files, export_dir / "대표이미지", Image, ImageOps)
                detail_dir = export_dir / "상세페이지"
                static_buf: list[dict[str, Any]] = []
                buf_h = 0

                def flush() -> None:
                    nonlocal static_buf, buf_h
                    if static_buf:
                        _save_static_group(static_buf, detail_dir, records, Image)
                        static_buf, buf_h = [], 0

                for idx in range(count):
                    sec_num, el = idx + 1, sections.nth(idx)
                    srcs: list[str] = el.evaluate("s => Array.from(s.querySelectorAll('img')).map(i => i.getAttribute('src') || '')")
                    anim_imgs: list[dict[str, Any]] = []
                    for dom_idx, raw_src in enumerate(srcs):
                        anim_path = _resolve_anim_src(raw_src, output_dir, Image)
                        if anim_path is not None:
                            urls, durations = _extract_webp_data_urls(anim_path, Image, ImageOps)
                            anim_imgs.append({"dom_idx": dom_idx, "orig_src": raw_src, "urls": urls, "durations": durations})
                    if not anim_imgs:
                        png_path = tmp_dir / f"sec_{sec_num:02d}.png"
                        el.screenshot(path=str(png_path), type="png")
                        with Image.open(png_path) as im:
                            sec_h = im.height
                        item = {"num": sec_num, "png": png_path, "height": sec_h}
                        if sec_h > MAX_BLOCK_HEIGHT:
                            flush()
                            _save_sliced_section(item, detail_dir, records, Image)
                        else:
                            if static_buf and buf_h + sec_h > MAX_BLOCK_HEIGHT:
                                flush()
                            static_buf.append(item)
                            buf_h += sec_h
                    else:
                        flush()
                        frames, durations = _capture_animated_section(el, anim_imgs, Image, ImageOps)
                        data, fcount, total_ms = _compress_anim_webp(frames, durations)
                        file_no = len(records) + 1
                        name = f"{file_no:02d}_섹션{sec_num:02d}_움직임.webp"
                        (detail_dir / name).write_bytes(data)
                        w, h = frames[0].size
                        records.append((name, w, h, len(data)))
                        print(f"[{file_no:02d}] {name} {w}×{h} {fcount}장 {total_ms / 1000.0:.1f}초 {len(data) / MB:.1f}MB")
                flush()
            finally:
                browser.close()

    order_lines = ["상세페이지 이미지는 01번부터 순서대로 올립니다. 대표이미지는 대표이미지 폴더에 있습니다."]
    order_lines.extend(f"{n} ({w}×{h}, {sz / MB:.1f}MB)" for n, w, h, sz in records)
    (export_dir / "순서.txt").write_text("\n".join(order_lines) + "\n", encoding="utf-8")
    return output_dir / "업로드용", thumb_count, len(records)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = KoreanParser(
        usage="python scripts/export_upload.py output/<상품>",
        description="상세페이지와 대표이미지를 업로드용 폴더로 저장합니다.",
    )
    parser.add_argument("output", help="output/<상품> 폴더")
    try:
        args = parser.parse_args(argv)
        export_dir, thumb_count, detail_count = export_upload(Path(args.output))
    except SystemExit as exc:
        return int(exc.code)
    except ValidationProblem as exc:
        print(f"검사 실패: {exc}", file=sys.stderr)
        return 1
    except (FileProblem, OSError, ValueError) as exc:
        print(f"파일 오류: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # 브라우저(Playwright) 오류
        print(f"파일 오류: 브라우저에서 page.html을 저장하지 못했습니다. {exc}", file=sys.stderr)
        return 2
    print(f"완료: {export_dir} (대표이미지 {thumb_count}장, 상세페이지 {detail_count}개)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
