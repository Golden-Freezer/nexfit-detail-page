"""정지 이미지로 움직이는 WebP를 만든다."""

from __future__ import annotations

import argparse
import io
import math
from pathlib import Path, PurePosixPath
import sys
from typing import Any


FRAME_MS = 67
MAX_SIDE = 1000
SOFT_LIMIT_BYTES = 5 * 1024 * 1024
HARD_LIMIT_BYTES = 6 * 1024 * 1024
QUALITY_STEPS = (80, 70, 60, 50)
EFFECTS = ("zoom", "pan", "fade")


class ValidationProblem(ValueError):
    pass


class FileProblem(OSError):
    pass


class KoreanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "사용법 오류: 명령과 인자를 확인해 주세요.\n")


def _import_pillow() -> tuple[Any, Any]:
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise FileProblem(
            "Pillow가 없습니다. python -m pip install -r requirements.txt 를 실행해 주세요."
        ) from exc
    return Image, ImageOps


def _validate_rel_image_path(value: str, *, require_webp: bool = False) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValidationProblem(f"경로 형식이 올바르지 않습니다: {value}")
    raw_parts = value.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        raise ValidationProblem(f"허용되지 않은 경로입니다: {value}")
    posix = PurePosixPath(value)
    if posix.is_absolute() or ":" in posix.parts[0] or len(posix.parts) < 2:
        raise ValidationProblem(f"허용되지 않은 경로입니다: {value}")
    if posix.parts[0] != "images":
        raise ValidationProblem(f"images 폴더 아래 경로만 사용할 수 있습니다: {value}")
    if require_webp and posix.suffix.lower() != ".webp":
        raise ValidationProblem(f"결과 파일은 .webp로 끝나야 합니다: {value}")
    return posix


def _resolve_inside(output_dir: Path, rel: PurePosixPath) -> Path:
    resolved_root = output_dir.resolve()
    target = (resolved_root / Path(*rel.parts)).resolve()
    if not target.is_relative_to(resolved_root):
        raise ValidationProblem(f"결과 폴더 밖의 경로입니다: {rel.as_posix()}")
    return target


def _to_rgb(im: Any, Image: Any, ImageOps: Any) -> Any:
    fixed = ImageOps.exif_transpose(im)
    if fixed.mode in ("RGBA", "LA") or (fixed.mode == "P" and "transparency" in fixed.info):
        rgba = fixed.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return fixed.convert("RGB")


def _target_size(width: int, height: int) -> tuple[int, int]:
    longest = max(width, height)
    if longest <= MAX_SIDE:
        return width, height
    scale = MAX_SIDE / longest
    tw = max(1, min(MAX_SIDE, int(round(width * scale))))
    th = max(1, min(MAX_SIDE, int(round(height * scale))))
    return tw, th


def _cover_crop(im: Any, target_w: int, target_h: int, Image: Any) -> Any:
    src_w, src_h = im.size
    if (src_w, src_h) == (target_w, target_h):
        return im.copy()
    src_ratio = src_w / src_h
    dst_ratio = target_w / target_h
    if src_ratio > dst_ratio:
        crop_h = src_h
        crop_w = src_h * dst_ratio
    else:
        crop_w = src_w
        crop_h = src_w / dst_ratio
    left = (src_w - crop_w) / 2.0
    top = (src_h - crop_h) / 2.0
    box = (left, top, left + crop_w, top + crop_h)
    return im.resize((target_w, target_h), Image.Resampling.LANCZOS, box=box)


def _ease_roundtrip(index: int, total: int) -> float:
    """0 → 1 → 0으로 부드럽게 왕복하는 비율(끊김 없는 반복)."""
    return 0.5 * (1.0 - math.cos(2.0 * math.pi * index / total))


def _frames_zoom(src: Any, size: tuple[int, int], Image: Any) -> list[Any]:
    tw, th = size
    sw, sh = src.size
    total = round(3600 / FRAME_MS)
    frames: list[Any] = []
    for idx in range(total):
        scale = 1.0 + 0.10 * _ease_roundtrip(idx, total)
        win_w = sw / scale
        win_h = sh / scale
        left = (sw - win_w) / 2.0
        top = (sh - win_h) / 2.0
        frame = src.resize((tw, th), Image.Resampling.LANCZOS, box=(left, top, left + win_w, top + win_h))
        frames.append(frame)
    return frames


def _frames_pan(src: Any, size: tuple[int, int], Image: Any) -> list[Any]:
    tw, th = size
    sw, sh = src.size
    total = round(4000 / FRAME_MS)
    win_w = sw / 1.12
    win_h = sh / 1.12
    horizontal = sw > sh
    frames: list[Any] = []
    for idx in range(total):
        progress = _ease_roundtrip(idx, total)
        if horizontal:
            left = progress * (sw - win_w)
            top = (sh - win_h) / 2.0
        else:
            left = (sw - win_w) / 2.0
            top = progress * (sh - win_h)
        frame = src.resize((tw, th), Image.Resampling.LANCZOS, box=(left, top, left + win_w, top + win_h))
        frames.append(frame)
    return frames


def _frames_fade(sources: list[Any], size: tuple[int, int], Image: Any) -> list[Any]:
    tw, th = size
    fitted = [_cover_crop(img, tw, th, Image) for img in sources]
    hold_frames = round(1200 / FRAME_MS)
    fade_frames = round(600 / FRAME_MS)
    frames: list[Any] = []
    count = len(fitted)
    for idx, current in enumerate(fitted):
        nxt = fitted[(idx + 1) % count]
        for _ in range(hold_frames):
            frames.append(current)
        for step in range(fade_frames):
            alpha = (step + 1) / (fade_frames + 1)
            frames.append(Image.blend(current, nxt, alpha))
    return frames


def _encode_webp(frames: list[Any], duration_ms: int, quality: int) -> bytes:
    buf = io.BytesIO()
    frames[0].save(
        buf,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
        quality=quality,
        method=4,
    )
    return buf.getvalue()


def _compress_webp(frames: list[Any]) -> tuple[bytes, int, int]:
    cur_frames = frames
    cur_duration = FRAME_MS
    data = b""
    for quality in QUALITY_STEPS:
        data = _encode_webp(cur_frames, cur_duration, quality)
        if len(data) <= SOFT_LIMIT_BYTES:
            return data, len(cur_frames), cur_duration
    if len(cur_frames) >= 4:
        cur_frames = cur_frames[::2]
        cur_duration *= 2
        data = _encode_webp(cur_frames, cur_duration, QUALITY_STEPS[-1])
    if len(data) > HARD_LIMIT_BYTES:
        size_mb = len(data) / (1024 * 1024)
        raise ValidationProblem(f"용량이 6MB를 넘어 저장할 수 없습니다: {size_mb:.1f}MB")
    return data, len(cur_frames), cur_duration


def make_motion(
    output_dir: Path,
    target_rel: str,
    effect: str,
    source_rels: list[str],
) -> tuple[str, int, float, int]:
    if effect not in EFFECTS:
        raise ValidationProblem(f"지원하지 않는 효과입니다: {effect}")
    if not 1 <= len(source_rels) <= 4:
        raise ValidationProblem("원본 이미지는 1~4장이어야 합니다.")
    if effect in ("zoom", "pan") and len(source_rels) != 1:
        raise ValidationProblem(f"{effect} 효과는 원본 이미지 1장만 사용할 수 있습니다.")
    if effect == "fade" and len(source_rels) < 2:
        raise ValidationProblem("fade 효과는 원본 이미지가 2장 이상 필요합니다.")

    dst_posix = _validate_rel_image_path(target_rel, require_webp=True)
    src_posix_list = [_validate_rel_image_path(item) for item in source_rels]

    if not output_dir.is_dir():
        raise FileProblem(f"결과 폴더가 없습니다: {output_dir}")
    Image, ImageOps = _import_pillow()

    dst_path = _resolve_inside(output_dir, dst_posix)
    src_paths = [_resolve_inside(output_dir, item) for item in src_posix_list]
    for raw, path in zip(source_rels, src_paths):
        if not path.is_file():
            raise FileProblem(f"원본 이미지가 없습니다: {raw}")

    loaded: list[Any] = []
    for path in src_paths:
        try:
            with Image.open(path) as im:
                loaded.append(_to_rgb(im, Image, ImageOps))
        except OSError as exc:
            raise FileProblem(f"이미지를 열 수 없습니다: {path}") from exc

    size = _target_size(*loaded[0].size)
    if effect == "zoom":
        frames = _frames_zoom(loaded[0], size, Image)
    elif effect == "pan":
        frames = _frames_pan(loaded[0], size, Image)
    else:
        frames = _frames_fade(loaded, size, Image)

    data, frame_count, duration_ms = _compress_webp(frames)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(data)
    seconds = (frame_count * duration_ms) / 1000.0
    return dst_posix.as_posix(), frame_count, seconds, len(data)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = KoreanParser(
        usage="python scripts/motion.py make output/<상품> images/<이름>.webp --effect {zoom,pan,fade} images/<원본>...",
        description="정지 이미지로 움직이는 WebP를 만듭니다.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    cmd_make = commands.add_parser("make", help="움직이는 WebP 만들기")
    cmd_make.add_argument("output", help="output/<상품> 폴더")
    cmd_make.add_argument("target", help="결과 경로 (images/...webp)")
    cmd_make.add_argument("--effect", choices=EFFECTS, required=True, help="움직임 효과")
    cmd_make.add_argument("sources", nargs="+", help="원본 정지 이미지 1~4개")
    try:
        args = parser.parse_args(argv)
        rel_path, frame_count, seconds, byte_size = make_motion(
            Path(args.output), args.target, args.effect, args.sources
        )
    except SystemExit as exc:
        return int(exc.code)
    except ValidationProblem as exc:
        print(f"검사 실패: {exc}", file=sys.stderr)
        return 1
    except (FileProblem, OSError, ValueError) as exc:
        print(f"파일 오류: {exc}", file=sys.stderr)
        return 2
    size_mb = byte_size / (1024 * 1024)
    print(f"완료: {rel_path} ({frame_count}장, {seconds:.1f}초, {size_mb:.1f}MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
