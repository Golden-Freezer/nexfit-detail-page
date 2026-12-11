"""움직이는 컷(움직이는 WebP) 규칙. Pillow 없이 파일 머리만 읽어 판단한다.

3단계에서 움직일 칸의 경로를 `images/….webp`로 정하고, 4단계에서 scripts/motion.py로 그 파일을 만든다.
그래서 개수는 경로 이름으로 세고, 파일이 생긴 뒤에는 정말 움직이는지와 용량을 본다.
"""

from __future__ import annotations

from pathlib import Path

MIN_SECTIONS = 3
MAX_SECTIONS = 4
MAX_BYTES = 6 * 1024 * 1024
GUIDE = "4단계 '움직이는 컷'을 따라 scripts/motion.py로 만들어 주세요"


def is_animated_webp(path: Path) -> bool:
    """WebP 머리의 VP8X 칸에 움직임 표시가 있으면 움직이는 WebP다."""
    try:
        with path.open("rb") as handle:
            head = handle.read(21)
    except OSError:
        return False
    return len(head) == 21 and head[:4] == b"RIFF" and head[8:12] == b"WEBP" and head[12:16] == b"VP8X" and bool(head[20] & 0x02)


def motion_issues(images: list[tuple[str, str]], output_dir: Path, no_motion: bool) -> list[str]:
    """images는 (위치 '번호·칸', 경로) 목록. 1번 섹션을 포함해 3~4개 섹션에 움직이는 WebP가 있어야 한다."""
    issues: list[str] = []
    sections: set[str] = set()
    for where, value in images:
        if not value.startswith("images/"):
            continue
        lower = value.lower()
        if lower.endswith(".gif"):
            issues.append(f"{where}: 움직이는 컷은 GIF 대신 WebP(.webp)로 만듭니다. {GUIDE}")
            continue
        if not lower.endswith(".webp"):
            continue
        sections.add(where.split("·", 1)[0])
        path = output_dir / value
        if not path.is_file():
            continue  # 3단계: 아직 만들기 전이다.
        if not is_animated_webp(path):
            issues.append(f"{where}: '{value}'가 움직이지 않습니다. images/의 .webp는 움직이는 컷에만 쓰고 정지 컷은 .png나 .jpg로 둡니다. {GUIDE}")
        size = path.stat().st_size
        if size > MAX_BYTES:
            issues.append(f"{where}: 움직이는 컷 '{value}'가 6MB를 넘습니다(지금 {size / 1024 / 1024:.1f}MB). {GUIDE}")
    if no_motion:
        return issues
    if "1" not in sections:
        issues.append(f"1·사진: 첫 섹션(초반 후킹) 사진은 움직이는 컷(images/s01-….webp)으로 넣습니다. {GUIDE}")
    if not MIN_SECTIONS <= len(sections) <= MAX_SECTIONS:
        issues.append(
            f"전체·움직이는 컷: 1번을 포함해 {MIN_SECTIONS}~{MAX_SECTIONS}개 섹션의 큰 사진 칸을 images/….webp로 정합니다(지금 {len(sections)}개). "
            f"{GUIDE}. 사용자가 움직이는 이미지를 원하지 않으면 copy.json 맨 위에 \"noMotion\": true를 적습니다"
        )
    return issues
