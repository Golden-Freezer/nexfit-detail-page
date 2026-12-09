"""섹션 순서와 페이지 다양성에 함께 쓰는 결정론 규칙."""

from __future__ import annotations

import hashlib
from typing import Iterable, Sequence, TypeVar


FLOW_RANK: dict[str, float] = {
    "hook_3step": 1, "main_cut": 2,
    "problem_raise": 3, "problem_empathy": 3, "solution_guide": 4,
    "point_div": 5, "perf_metric": 8, "review": 8, "key_message": 8,
    "certification": 9, "sub_div": 10, "compare": 11,
    "point_list_div": 11, "concept_desc": 11,
    "sub2_div_page": 12, "petit_div": 12, "option_gallery": 13,
    "direction_suggest": 14, "convert_div": 14, "how_to": 15,
    "ingredients": 15.5, "notice": 15.7, "product_exposure": 16,
    "faq": 17, "cta": 19, "spec_table": 21,
}
FLOW_VARIANTS: dict[str, dict[str, float]] = {
    "base": {},
    "summary": {"key_message": 9.5, "point_list_div": 9.6},
    "compare": {"compare": 9.5, "sub_div": 11.5},
}
EVIDENCE_LOCKS: dict[str, str] = {
    "certification": "certification", "perf_metric": "rating",
    "review": "review", "faq": "faq", "ingredients": "ingredient",
    "notice": "notice",
}

T = TypeVar("T")


def seed_for(product: str, run: int) -> str:
    """상품 폴더 이름과 실행 번호의 SHA-256 씨앗."""

    return hashlib.sha256(f"{product}:{run}".encode("utf-8")).hexdigest()


def mixed_seed(seed: str, *parts: object) -> int:
    """한 씨앗에서 용도별로 독립적인 큰 정수를 만든다."""

    text = ":".join([seed, *(str(part) for part in parts)])
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest(), "big")


def seeded_order(values: Iterable[T], seed: str, *parts: object) -> list[T]:
    """입력 자체를 바꾸지 않고 씨앗 순서로 정렬한다."""

    return [value for _, value in sorted(
        enumerate(values), key=lambda row: (mixed_seed(seed, *parts, row[1]), row[0])
    )]


def choose_variant(seed: str, previous: str | None = None) -> str:
    variants = seeded_order(FLOW_VARIANTS, seed, "variant")
    return next((item for item in variants if item != previous), variants[0])


def ranks_for(variant: str) -> dict[str, float]:
    if variant not in FLOW_VARIANTS:
        raise ValueError(f"알 수 없는 변형: {variant}")
    return {**FLOW_RANK, **FLOW_VARIANTS[variant]}


def order_sections(sections: Sequence[str], variant: str, seed: str, turn: int = 0) -> list[str]:
    """순서 띠를 지키면서 같은 띠 안을 씨앗으로 섞는다."""

    ranks = ranks_for(variant)
    counts: dict[str, int] = {}
    rows: list[tuple[float, int, int, str]] = []
    for index, section in enumerate(sections):
        nth = counts.get(section, 0)
        counts[section] = nth + 1
        rows.append((
            ranks.get(section, 11), mixed_seed(seed, "flow", turn, section, nth),
            index, section,
        ))
    return [row[3] for row in sorted(rows)]


def section_order_distance(left: Sequence[str], right: Sequence[str]) -> float:
    """섹션 순서 편집 거리를 긴 쪽 길이로 나눈다."""

    previous = list(range(len(right) + 1))
    for i, left_value in enumerate(left, 1):
        current = [i]
        for j, right_value in enumerate(right, 1):
            current.append(min(
                previous[j] + 1, current[j - 1] + 1,
                previous[j - 1] + (left_value != right_value),
            ))
        previous = current
    length = max(len(left), len(right))
    return 0.0 if length == 0 else previous[-1] / length


def section_kind_distance(left: Sequence[str], right: Sequence[str]) -> float:
    """섹션 종류 집합의 자카드 거리."""

    left_set, right_set = set(left), set(right)
    union = left_set | right_set
    return 0.0 if not union else 1 - len(left_set & right_set) / len(union)


def evidence_allows(section: str, evidence: Iterable[str], has_cert_image: bool) -> bool:
    evidence_set = set(evidence)
    needed = EVIDENCE_LOCKS.get(section)
    if needed and needed not in evidence_set:
        return False
    return section != "certification" or has_cert_image


def surface_issues(surfaces: Sequence[str]) -> list[str]:
    issues: list[str] = []
    if surfaces and surfaces.count("D") / len(surfaces) > 0.3:
        issues.append("짙은 바탕은 전체의 30% 이하여야 합니다.")
    for index in range(2, len(surfaces)):
        if surfaces[index - 2] == surfaces[index - 1] == surfaces[index]:
            issues.append(f"같은 바탕이 3번 이어집니다: {index - 1}~{index + 1}")
            break
    return issues
