# 2단계. 섹션과 디자인 고르기

1. 이 단계의 목표를 확인한다.
   1. 상품에 맞는 컨셉과 색 조합을 고른다.
   2. 18~22개 섹션의 템플릿과 바탕을 고른다.
   3. 결과를 `output/<상품>/plan.json`에 저장한다.
   4. `select_sections.py check`가 통과할 때까지 고친다.

2. 먼저 우선 규칙을 읽는다.
   1. `my/rules.md`가 있으면 먼저 읽는다.
   2. `my/templates/`에 같은 경로의 조각이 있으면 그 조각이 사용된다.
   3. 사용자 규칙은 상품 사실과 검사 규칙 안에서 적용한다.

3. 입력을 확인한다.
   1. `output/<상품>/research.json`이 있어야 한다.
   2. `products/<상품>/photos/`를 다시 확인한다.
   3. `templates/concepts.json`을 읽는다.
   4. `templates/index.json`을 읽는다.
   5. 이전 결과가 있으면 `products/<상품>/history.json`을 읽는다.
   6. 입력 파일은 수정하지 않는다.

4. 후보를 만든다.
   1. 저장소 루트에서 다음 명령을 실행한다.

```text
python scripts/select_sections.py propose products/<상품> output/<상품>
```

   2. 성공하면 `output/<상품>/candidates.json`이 생긴다.
   3. 성공 메시지는 `완료: <경로>` 형식이다.
   4. 종료 코드 0은 후보 생성 성공이다.
   5. 종료 코드 1은 후보 규칙 문제다.
   6. 종료 코드 2는 파일이나 사용법 문제다.
   7. 오류가 나면 메시지에 나온 파일부터 확인한다.

5. `candidates.json`의 공통 값을 읽는다.
   1. `product`는 상품 폴더 이름이다.
   2. `run`은 이번 생성 번호다.
   3. `seed`는 이번 후보 묶음의 식별값이다.
   4. `variant`는 섹션 흐름 변형이다.
   5. `length`는 목표 섹션 수다.
   6. 이 다섯 값은 임의로 바꾸지 않는다.

6. 후보 파일의 형태를 이해한다.

```json
{
  "product": "sample",
  "run": 1,
  "seed": "sample-seed",
  "variant": "base",
  "length": 20,
  "concepts": [
    {
      "id": "simple-life",
      "palettes": [
        "sage",
        "clay",
        "navy"
      ],
      "why": "생활용품과 실용 구매자에 맞는 차분한 분위기"
    }
  ],
  "sections": [
    {
      "section": "hook_3step",
      "candidates": [
        "hook_3step.center-bleed",
        "hook_3step.overlay-bottom-left"
      ],
      "surfaces": [
        "W",
        "N"
      ]
    }
  ],
  "avoid": {
    "concepts": [],
    "variant": null,
    "templates": []
  },
  "draft": {
    "product": "sample",
    "run": 1,
    "seed": "sample-seed",
    "variant": "base",
    "concept": "simple-life",
    "palette": "sage",
    "sections": [
      {
        "template": "hook_3step.center-bleed",
        "surface": "W"
      }
    ]
  }
}
```

7. 컨셉을 고른다.
   1. `concepts`에 나온 후보만 비교한다.
   2. 상품 카테고리와 실제 쓰는 장소를 본다.
   3. `research.json`의 구매자와 분위기를 본다.
   4. 상품 사진의 재질과 대표 색을 본다.
   5. 컨셉 이름보다 `templates/concepts.json`의 분위기와 카테고리를 본다.
   6. 목록 앞쪽에 있다는 이유로 고르지 않는다.
   7. 화려함보다 상품을 빠르게 알아보는지를 우선한다.
   8. `avoid.concepts`는 최근 사용한 컨셉이다.
   9. 최근 결과와 같은 컨셉은 피한다.
   10. 후보 밖 컨셉은 사용자가 분명히 원할 때만 쓴다.
   11. 글꼴은 컨셉에 정해져 있다. `templates/concepts.json`의 `fonts`가 제목(`head`)·본문(`body`)·포인트(`point`, POINT·SPEC 같은 영문과 큰 번호) 글꼴이다. 모두 `templates/fonts.json`의 상업 이용 무료 글꼴이다.
   12. 사용자가 글꼴을 바꾸라고 할 때만 `plan.json`에 `"fonts": {"head": "Black Han Sans"}`처럼 적는다. 이름은 `templates/fonts.json`의 `family`를 그대로 쓰고, 그 글꼴의 `roles`에 있는 자리에만 쓴다.

8. 색 조합을 고른다.
   1. 고른 컨셉의 `palettes` 세 개만 비교한다.
   2. 상품색과 배경색이 섞여 보이지 않게 한다.
   3. 글과 상품 윤곽이 분명한 조합을 우선한다.
   4. 사진의 조명색을 상품색으로 착각하지 않는다.
   5. 사용자가 지정한 브랜드 색이 있으면 가장 가까운 후보를 고른다.
   6. 후보 밖 색 조합은 사용자가 분명히 원할 때만 쓴다.

9. 페이지 흐름을 잡는다.
   1. `draft.sections`를 안전한 시작점으로 쓴다.
   2. 첫 두 섹션은 `hook_3step`, `main_cut` 순서다.
   3. 마지막 두 섹션은 `cta`, `spec_table` 순서다.
   4. 중간은 고민, 해결, 장점, 근거, 사용, 권유 흐름으로 읽는다.
   5. 고민 섹션 뒤에는 답이 되는 장점이 있어야 한다.
   6. 같은 역할과 같은 모양이 길게 이어지지 않게 한다.
   7. 글이 많은 섹션과 사진 중심 섹션을 번갈아 본다.
   8. 바탕도 같은 값이 길게 이어지지 않게 한다.

10. 근거가 필요한 섹션을 거른다.
    1. `research.json`의 `evidence`를 기준으로 한다.
    2. 실제 인증 자료가 없으면 인증 섹션을 뺀다.
    3. 실제 후기 사실이 없으면 후기 섹션을 뺀다.
    4. 실제 평점 사실이 없으면 평점 섹션을 뺀다.
    5. 실제 질문과 답이 없으면 질문 섹션을 뺀다.
    6. 성분 사실이 없으면 성분 섹션을 뺀다.
    7. 주의 사항이 없으면 주의 섹션을 뺀다.
    8. 빈 섹션을 채우려고 사실을 만들지 않는다.
    9. 사진 중심 후보로 자리를 바꿀 수 있다.

11. 섹션별 템플릿을 고른다.
    1. 각 `sections` 항목을 위에서 아래로 본다.
    2. `candidates`에 나온 템플릿만 고른다.
    3. 후보 값을 템플릿 id로 그대로 쓴다.
    4. 이미지 칸은 4단계에서 모두 새로 만든다. 판매자 사진 수는 고르는 기준이 아니다.
    5. 각 후보의 슬롯을 `templates/index.json`에서 확인한다.
    6. 필수 사실 수와 `research.json`의 사실 수를 비교한다.
    7. 상품을 잘 보여 주는 구도를 고른다.
    8. 바로 앞 섹션과 열 수, 사진 위치, 정렬이 겹치는지 본다.
    9. 목록 앞쪽에 있다는 이유로 고르지 않는다.
    10. 후보 밖 템플릿은 사용자가 분명히 원할 때만 쓴다.

12. 바탕을 고른다.
    1. 후보 항목의 `surfaces` 안에서만 고른다.
    2. 템플릿의 `surfaces`에도 있는지 확인한다.
    3. 밝은 상품은 윤곽이 사라지지 않는 바탕을 고른다.
    4. 어두운 상품은 세부가 묻히지 않는 바탕을 고른다.
    5. 진한 바탕은 강조 구간에만 쓴다.
    6. 같은 바탕이 세 구간 이상 이어지지 않게 조정한다.

13. `plan.json`을 만든다.
    1. `draft`를 복사해 시작해도 된다.
    2. `product`, `run`, `seed`, `variant`를 유지한다.
    3. 고른 `concept`와 `palette`를 적는다.
    4. 섹션은 후보 파일의 흐름 순서대로 적는다.
    5. 각 항목에는 `template`과 `surface`만 적는다.
    6. 섹션 수는 18~22개여야 한다.

14. 다음은 구조 예시다.
    1. 실제 값은 이번 `candidates.json`에서 가져온다.
    2. 아래 두 섹션만 복사해서 검사하지 않는다.

```json
{
  "product": "sample",
  "run": 1,
  "seed": "sample-seed",
  "variant": "base",
  "concept": "simple-life",
  "palette": "sage",
  "sections": [
    {
      "template": "hook_3step.center-bleed",
      "surface": "W"
    },
    {
      "template": "main_cut.bottom-center",
      "surface": "N"
    }
  ]
}
```

15. 계획 검사를 실행한다.

```text
python scripts/select_sections.py check output/<상품>
```

16. 검사 결과를 처리한다.
    1. `검사 통과`와 종료 코드 0이면 완료다.
    2. 종료 코드 1이면 규칙 위반을 고친다.
    3. 종료 코드 2이면 경로나 JSON 형식을 고친다.
    4. 섹션 수 오류는 18~22개로 맞춘다.
    5. 시작 오류는 첫 두 섹션을 고친다.
    6. 끝 오류는 마지막 두 섹션을 고친다.
    7. 순서 띠 오류는 중간 흐름을 `draft`와 비교한다.
    8. 근거 오류는 해당 섹션을 뺀다.
    9. 바탕 오류는 허용 `surfaces` 안에서 다시 고른다.
    10. 인접 오류는 둘 중 하나의 후보를 바꾼다.
    11. 컨셉이나 색 오류는 후보 값으로 되돌린다.
    12. 직전 실행 오류는 `avoid`와 다른 선택을 한다.

17. 고친 뒤 같은 검사 명령을 다시 실행한다.
    1. 한 번에 한 종류의 오류를 고친다.
    2. 오류를 숨기려고 근거를 만들지 않는다.
    3. `검사 통과` 전에는 3단계로 가지 않는다.

18. 사용자에게 한 줄로 알린다.
    1. `2단계 완료: 컨셉과 섹션 구성을 골라 plan.json 검사를 통과했습니다.`라고 알린다.
