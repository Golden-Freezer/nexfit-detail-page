"""KIPRIS Plus Open API 클라이언트와 응답 정규화."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import io
import json
import os
from pathlib import Path
import re
import socket
import sys
from typing import Any
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import quote, quote_plus, urlencode, urlsplit, urlunsplit
import urllib.request
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://plus.kipris.or.kr"
TIMEOUT_SECONDS = 60
MAX_XML_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
NUM_OF_ROWS = 500
MONTHLY_FREE_LIMIT = 1000

ENDPOINTS = {
    "design": "/kipo-api/kipi/designInfoSearchService/getAdvancedSearch",
    "patent": "/kipo-api/kipi/patUtiModInfoSearchSevice/getAdvancedSearch",
    "trademark": "/kipo-api/kipi/trademarkInfoSearchService/getAdvancedSearch",
}
TM_TRUE_FLAGS = (
    "trademark", "serviceMark", "trademarkServiceMark", "businessEmblem",
    "collectiveMark", "geoOrgMark", "internationalMark", "certMark", "geoCertMark",
    "character", "figure", "compositionCharacter", "figureComposition",
    "sound", "fragrance", "color", "dimension", "colorMixed",
    "hologram", "motion", "visual", "invisible",
)
DEAD_WORDS = ("거절", "소멸", "취하", "포기", "무효", "취소")
PENDING_WORDS = ("출원", "공고", "공개", "심사")
PAREN_RE = re.compile(r"\([^)]*\)")

# 종류별 정규화: (상태 원문 키, [(출력 키, 후보 XML 키들), ...])
ITEM_SPECS: dict[str, tuple[str, tuple[tuple[str, tuple[str, ...]], ...]]] = {
    "design": ("applicationStatus", (
        ("registrationNumber", ("registrationNumber",)), ("articleName", ("articleName",)),
        ("applicationStatus", ("applicationStatus",)), ("applicantName", ("applicantName",)),
        ("applicationDate", ("applicationDate",)), ("registrationDate", ("registrationDate",)),
        ("designMainClassification", ("designMainClassification",)),
        ("imageUrl", ("imagePathLarge", "imagePath")),
    )),
    "patent": ("registerStatus", (
        ("registerNumber", ("registerNumber",)), ("inventionTitle", ("inventionTitle",)),
        ("registerStatus", ("registerStatus",)), ("applicantName", ("applicantName",)),
        ("applicationDate", ("applicationDate",)), ("registerDate", ("registerDate",)),
        ("astrtCont", ("astrtCont",)), ("ipcNumber", ("ipcNumber",)),
        ("imageUrl", ("bigDrawing", "drawing")),
    )),
    "trademark": ("applicationStatus", (
        ("registrationNumber", ("registrationNumber",)), ("title", ("title",)),
        ("applicationStatus", ("applicationStatus",)), ("classificationCode", ("classificationCode",)),
        ("applicantName", ("applicantName",)), ("regPrivilegeName", ("regPrivilegeName",)),
        ("applicationDate", ("applicationDate",)), ("imageUrl", ("bigDrawing", "drawing")),
    )),
}


class KiprisError(Exception):
    """키나 주소를 숨긴 안전한 KIPRIS 오류."""

    def __init__(self, message: str, category: str = "오류") -> None:
        super().__init__(message)
        self.category = category


class _RedirectBlocked(Exception):
    pass


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        raise _RedirectBlocked()


def safe_console() -> None:
    """한국어 Windows 창(cp949)에서도 출력 때문에 멈추지 않게 한다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def default_usage_path(root: Path = ROOT) -> Path:
    return root / "output" / "ip" / "usage.json"


def load_api_key(root: Path = ROOT, env: Mapping[str, str] | None = None) -> str | None:
    source = os.environ if env is None else env
    val = source.get("KIPRIS_API_KEY", "").strip()
    if val:
        return val
    env_file = root / ".env"
    if not env_file.is_file():
        return None
    try:
        lines = env_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or not line.startswith("KIPRIS_API_KEY="):
            continue
        value = line.split("=", 1)[1].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1].strip()
        if value:
            return value
    return None


def _month_key(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y-%m")


def read_usage(path: Path) -> dict[str, int]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        k: v for k, v in raw.items()
        if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 0
    }


def record_usage(path: Path, count: int = 1, month: str | None = None) -> int:
    data = read_usage(path)
    key = month or _month_key()
    data[key] = data.get(key, 0) + count
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data[key]


def status_kind(raw: str | None) -> str:
    if not isinstance(raw, str):
        return "unknown"
    text = unicodedata.normalize("NFKC", raw).strip()
    if not text:
        return "unknown"
    if any(word in text for word in DEAD_WORDS):
        return "dead"
    no_paren = PAREN_RE.sub("", text).strip()
    if any(word in no_paren for word in PENDING_WORDS):
        return "pending"
    return "registered" if text == "등록" else "unknown"


def validate_drawing_url(url: str | None) -> str:
    if not isinstance(url, str) or not url.strip():
        raise KiprisError("도면 주소가 비어 있습니다.", "허용되지 않은 주소")
    parts = urlsplit(url.strip())
    bad = (
        parts.scheme.lower() not in ("http", "https")
        or parts.username is not None or parts.password is not None or parts.port is not None
        or parts.netloc.lower() != "plus.kipris.or.kr"
        or parts.path != "/openapi/fileToss.jsp"
    )
    if bad:
        raise KiprisError("허용되지 않은 도면 주소입니다.", "허용되지 않은 주소")
    return urlunsplit(("https", "plus.kipris.or.kr", parts.path, parts.query, ""))


def build_query_params(kind: str, query: str, api_key: str, *, include_dead: bool = False) -> dict[str, str]:
    common = {"numOfRows": str(NUM_OF_ROWS), "pageNo": "1", "ServiceKey": api_key}
    if kind == "design":
        dead = "true" if include_dead else "false"
        return {
            "articleName": query, "open": "true", "notice": "true", "registration": "true",
            "rejection": dead, "destroy": dead, "cancle": dead, "invalid": dead, "abandonment": dead,
            "simi": "true", "part": "true", "etc": "true", **common,
        }
    if kind == "patent":
        return {"inventionTitle": query, "patent": "true", "utility": "true", **common}
    if kind == "trademark":
        params = {
            "trademarkName": query, "application": "true", "registration": "true", "publication": "true",
            "refused": "false", "expiration": "false", "withdrawal": "false",
            "cancel": "false", "abandonment": "false",
            **{flag: "true" for flag in TM_TRUE_FLAGS}, **common,
        }
        return params
    raise KiprisError("알 수 없는 검색 종류입니다.", "요청 오류")


def _contains_key(data: bytes, api_key: str) -> bool:
    if not api_key:
        return False
    text = data.decode("utf-8", errors="replace")
    if api_key in text:
        return True
    lowered = text.lower()
    return any(enc and enc.lower() in lowered for enc in (quote(api_key, safe=""), quote_plus(api_key)))


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_text(root: ET.Element, *names: str) -> str:
    wanted = set(names)
    for elem in root.iter():
        if _strip_ns(elem.tag) in wanted:
            val = (elem.text or "").strip()
            if val:
                return val
    return ""


def _pick(raw: dict[str, str], keys: tuple[str, ...]) -> str:
    for key in keys:
        val = raw.get(key, "").strip()
        if val:
            return val
    return ""


def normalize_item(kind: str, raw: dict[str, str]) -> dict[str, str] | None:
    app_no = raw.get("applicationNumber", "").strip()
    id_source = "applicationNumber"
    if not app_no:
        # 국제등록(헤이그) 디자인·상표는 국내 출원번호가 비어 있다. 국제등록번호나 등록번호로 대신 가린다.
        for key in ("internationalRegisterNumber", "internationalRegistrationNumber", "registrationNumber"):
            val = raw.get(key, "").strip()
            if val:
                app_no, id_source = f"INT-{val}" if key.startswith("international") else f"REG-{val}", key
                # 국제등록 하나에 디자인이 여러 개 묶일 수 있어 디자인 일련번호까지 붙인다.
                design_no = raw.get("designNumber", "").strip()
                if key.startswith("international") and design_no:
                    app_no = f"{app_no}-{design_no}"
                break
    if not app_no or kind not in ITEM_SPECS:
        return None
    status_key, fields = ITEM_SPECS[kind]
    out = {"applicationNumber": app_no, "idSource": id_source}
    for dest, sources in fields:
        out[dest] = _pick(raw, sources)
    out["status"] = status_kind(out.get(status_key, ""))
    return out


def parse_xml(data: bytes, kind: str) -> tuple[int, list[dict[str, str]]]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise KiprisError("응답을 못 읽음: XML 형식이 올바르지 않습니다.", "응답 오류") from None
    if _strip_ns(root.tag) not in ("response", "OpenAPI_ServiceResponse"):
        raise KiprisError("응답을 못 읽음: 알 수 없는 응답 형식입니다.", "응답 오류") from None
    code = _find_text(root, "resultCode", "returnReasonCode")
    success_yn = _find_text(root, "successYN").upper()
    if code == "30":
        raise KiprisError("이 서비스 이용 신청이 안 됐거나 승인 전입니다.", "서비스 미승인") from None
    if success_yn == "N" or (code and code != "00"):
        suffix = f" (코드 {code})" if code else ""
        raise KiprisError(f"KIPRIS API 오류{suffix}", "API 오류") from None
    total_text = _find_text(root, "totalCount")
    if not re.fullmatch(r"\d+", total_text):
        raise KiprisError("응답을 못 읽음: totalCount가 올바르지 않습니다.", "응답 오류") from None
    items: list[dict[str, str]] = []
    for elem in root.iter():
        if _strip_ns(elem.tag) != "item":
            continue
        raw = {_strip_ns(child.tag): (child.text or "").strip() for child in elem}
        normalized = normalize_item(kind, raw)
        if normalized is not None:
            items.append(normalized)
    return int(total_text), items


class KiprisClient:
    """urllib 기반 KIPRIS Plus 클라이언트."""

    def __init__(
        self, api_key: str = "", *, base_url: str = BASE_URL, opener: Any = None,
        usage_path: Path | None = None, month: str | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._opener = opener if opener is not None else urllib.request.build_opener(_NoRedirectHandler())
        self._usage_path = usage_path if usage_path is not None else default_usage_path()
        self._month = month
        self.calls_made = 0

    def _fetch_bytes(self, url: str, *, max_bytes: int) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "NEX-IP/1.0"})
        for attempt in range(2):
            self.calls_made += 1
            record_usage(self._usage_path, 1, month=self._month)
            try:
                with self._opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
                    status = getattr(resp, "status", None) or (resp.getcode() if hasattr(resp, "getcode") else 200)
                    if status is not None and 300 <= int(status) < 400:
                        raise KiprisError("리다이렉트는 허용하지 않습니다.", "리다이렉트 차단") from None
                    data = resp.read(max_bytes + 1)
                    if len(data) > max_bytes:
                        raise KiprisError(f"응답 크기가 {max_bytes // (1024 * 1024)}MB를 넘어 버렸습니다.", "크기 초과") from None
                    return data
            except KiprisError:
                raise
            except _RedirectBlocked:
                raise KiprisError("리다이렉트는 허용하지 않습니다.", "리다이렉트 차단") from None
            except HTTPError as exc:
                code = int(getattr(exc, "code", 0) or 0)
                if 300 <= code < 400:
                    raise KiprisError("리다이렉트는 허용하지 않습니다.", "리다이렉트 차단") from None
                if 500 <= code < 600 and attempt == 0:
                    continue
                if 500 <= code < 600:
                    raise KiprisError(f"서버 오류가 발생했습니다 (HTTP {code}).", "서버 오류") from None
                raise KiprisError(f"요청이 거부되었습니다 (HTTP {code}).", "요청 오류") from None
            except (TimeoutError, socket.timeout, URLError, OSError) as exc:
                is_to = isinstance(exc, (TimeoutError, socket.timeout)) or isinstance(
                    getattr(exc, "reason", None), (TimeoutError, socket.timeout)
                )
                # 시간 초과는 다시 보내지 않는다: 느린 서버에 같은 요청을 또 보내면 무료 횟수만 더 쓴다.
                if is_to:
                    raise KiprisError(
                        f"응답 시간이 {TIMEOUT_SECONDS}초를 넘었습니다. 잠시 뒤 다시 해 보세요.", "시간 초과"
                    ) from None
                if attempt == 0:
                    continue
                raise KiprisError("네트워크 연결에 실패했습니다.", "연결 오류") from None
        raise KiprisError("네트워크 연결에 실패했습니다.", "연결 오류") from None

    def search(self, kind: str, query: str, *, include_dead: bool = False) -> tuple[int, list[dict[str, str]]]:
        if not self._api_key:
            raise KiprisError("KIPRIS 인증키가 없습니다.", "키 오류")
        if kind not in ENDPOINTS:
            raise KiprisError("알 수 없는 검색 종류입니다.", "요청 오류")
        params = build_query_params(kind, query, self._api_key, include_dead=include_dead)
        data = self._fetch_bytes(f"{self._base_url}{ENDPOINTS[kind]}?{urlencode(params)}", max_bytes=MAX_XML_BYTES)
        if _contains_key(data, self._api_key):
            raise KiprisError("응답에 키가 포함되어 있어 결과를 버렸습니다.", "응답 오류") from None
        return parse_xml(data, kind)

    def download_drawing(self, url: str) -> bytes:
        data = self._fetch_bytes(validate_drawing_url(url), max_bytes=MAX_IMAGE_BYTES)
        try:
            from PIL import Image
        except ImportError:
            raise KiprisError("Pillow가 없어 그림을 확인할 수 없습니다.", "꾸러미 없음") from None
        try:
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
        except Exception:
            raise KiprisError("그림 파일 형식이 아닙니다.", "그림 형식 아님") from None
        return data
