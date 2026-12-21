"""kor-travel-geo v2 기반 행정구역 보강."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import httpx
from kortravelcommon.geo_data_version import DATA_TOKEN_PATTERN, compare_data_tokens
from kortravelcommon.ops.request_id import current_request_id
from sqlalchemy import BigInteger, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ktc.core import ops_console
from ktc.core.config import Settings, get_settings
from ktc.models import AuditLog, TravelPlace, utcnow

ADMIN_CODE_SOURCE = "kor-travel-geo-v2"
ADMIN_CODE_SOURCE_UNRESOLVED = "kor-travel-geo-v2:unresolved"
GEO_HTTP_TIMEOUT = httpx.Timeout(10.0, connect=2.0)
_PLACE_XMIN = literal_column("travel_places.xmin::text::bigint", type_=BigInteger)


def _geo_headers(api_key):
    """geo 호출 헤더. 요청 ID가 있으면 전달해 앱 간 요청 타임라인이 잇는다(common 설계 §9.1·§9.3, T-221)."""
    headers = {"X-KTG-API-Key": api_key}
    request_id = current_request_id()
    if request_id:
        headers["X-Request-ID"] = request_id
    return headers


@dataclass(frozen=True)
class AdminRegion:
    """TravelPlace에 저장할 행정구역 코드 묶음."""

    sigungu_code: str | None
    sigungu_name: str | None
    legal_dong_code: str | None
    legal_dong_name: str | None
    data_token: str | None = None


@dataclass(frozen=True)
class AdminEnrichmentSnapshot:
    """외부 admin 조회 요청과 늦은 응답의 안전한 적용을 잇는 장소 snapshot."""

    place_id: int
    version: int
    latitude: float
    longitude: float
    sigungu_code: str | None
    sigungu_name: str | None
    legal_dong_code: str | None
    legal_dong_name: str | None
    admin_code_source: str | None
    admin_code_updated_at: datetime | None
    admin_code_geo_data_token: str | None


@dataclass(frozen=True)
class AdminEnrichmentGuard:
    """MCP pending owner만 외부 조회 결과를 적용하도록 묶는 fencing token."""

    audit_log_id: int
    pending_owner: str


def _admin_snapshot(place: TravelPlace, version: int) -> AdminEnrichmentSnapshot:
    return AdminEnrichmentSnapshot(
        place_id=place.place_id,
        version=version,
        latitude=place.latitude,
        longitude=place.longitude,
        sigungu_code=place.sigungu_code,
        sigungu_name=place.sigungu_name,
        legal_dong_code=place.legal_dong_code,
        legal_dong_name=place.legal_dong_name,
        admin_code_source=place.admin_code_source,
        admin_code_updated_at=place.admin_code_updated_at,
        admin_code_geo_data_token=place.admin_code_geo_data_token,
    )


async def resolve_admin_region(
    snapshot: AdminEnrichmentSnapshot,
    *,
    base_url: str,
    api_key: str,
    http_client: httpx.AsyncClient | None = None,
) -> AdminRegion | None:
    """DB session 없이 장소 snapshot의 행정구역을 외부 API에서 조회한다."""

    async def _fetch(client: httpx.AsyncClient) -> AdminRegion | None:
        return await fetch_admin_region(
            client,
            lat=snapshot.latitude,
            lon=snapshot.longitude,
            base_url=base_url,
            api_key=api_key,
        )

    if http_client is not None:
        return await _fetch(http_client)
    async with ops_console.http_client(timeout=GEO_HTTP_TIMEOUT) as client:
        return await _fetch(client)


@dataclass(frozen=True)
class AdminLookup:
    """코드 없음과 조회 오류를 분리하며 정상 응답의 토큰도 보존한다."""

    region: AdminRegion | None
    data_token: str | None


@dataclass(frozen=True)
class EnrichResult:
    outcome: Literal["resolved", "unresolved", "errored", "skipped"]
    dirty: bool = False


async def enrich_place_admin_codes_isolated(
    session_factory: async_sessionmaker[AsyncSession],
    place_id: int,
    *,
    http_client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
    apply_guard: AdminEnrichmentGuard | None = None,
) -> bool:
    """기존 best-effort 호출 계약은 성공 여부 bool을 유지한다."""
    result = await _enrich_place_admin_codes_isolated(
        session_factory,
        place_id,
        http_client=http_client,
        settings=settings,
        apply_guard=apply_guard,
    )
    return result.outcome == "resolved"


async def refresh_place_admin_codes_isolated(
    session_factory: async_sessionmaker[AsyncSession],
    place_id: int,
    *,
    data_token: str,
    http_client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
) -> EnrichResult:
    """코드가 이미 있어도 재해결하되 정상 응답·요청 snapshot만 조건부 적용한다."""
    if parse_data_token(data_token) is None:
        raise ValueError("유효한 geo 데이터 토큰이 필요합니다")
    return await _enrich_place_admin_codes_isolated(
        session_factory,
        place_id,
        http_client=http_client,
        settings=settings,
        force_token=data_token,
    )


def _export_admin_state(place: TravelPlace) -> tuple:
    return (
        place.sigungu_code,
        place.sigungu_name,
        place.legal_dong_code,
        place.legal_dong_name,
        place.admin_code_geo_data_token,
        place.admin_code_source,
    )


async def resolve_admin_region_lookup(
    snapshot: AdminEnrichmentSnapshot,
    *,
    base_url: str,
    api_key: str,
    http_client: httpx.AsyncClient | None = None,
) -> AdminLookup:
    if http_client is not None:
        return await fetch_admin_region_lookup(
            http_client,
            lat=snapshot.latitude,
            lon=snapshot.longitude,
            base_url=base_url,
            api_key=api_key,
        )
    async with ops_console.http_client(timeout=GEO_HTTP_TIMEOUT) as client:
        return await fetch_admin_region_lookup(
            client,
            lat=snapshot.latitude,
            lon=snapshot.longitude,
            base_url=base_url,
            api_key=api_key,
        )


async def _enrich_place_admin_codes_isolated(
    session_factory: async_sessionmaker[AsyncSession],
    place_id: int,
    *,
    http_client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
    apply_guard: AdminEnrichmentGuard | None = None,
    force_token: str | None = None,
) -> EnrichResult:
    """별도 짧은 DB session들 사이에서 admin HTTP를 수행하고 조건부 적용한다.

    place/secret SELECT transaction은 HTTP 전에 끝낸다. 응답 적용 시 최신 장소를
    `FOR UPDATE`로 다시 읽어 요청 xmin·좌표·기존 admin 필드가 모두 그대로일 때만 쓴다.
    모든 실패는 이 격리 session 안에서 흡수해 core 장소 확정과 호출자 session을 보존한다.
    """
    resolved_settings = settings or get_settings()
    base_url = resolved_settings.KOR_TRAVEL_GEO_V2_BASE_URL.strip()
    if not _configured(base_url):
        return EnrichResult("skipped")

    try:
        from ktc.services import settings_service  # 지연 import: 순환 회피

        async with session_factory() as read_session:
            row = (
                await read_session.execute(
                    select(TravelPlace, _PLACE_XMIN).where(
                        TravelPlace.place_id == place_id
                    )
                )
            ).one_or_none()
            if row is None:
                await read_session.commit()
                return EnrichResult("skipped")
            place, version = row
            snapshot = _admin_snapshot(place, int(version))
            if (
                force_token is None
                and snapshot.sigungu_code
                and snapshot.legal_dong_code
            ):
                await read_session.commit()
                return EnrichResult("skipped")
            if apply_guard is not None and not await _admin_guard_matches(
                read_session,
                apply_guard,
            ):
                await read_session.commit()
                return EnrichResult("skipped")
            api_key = await settings_service.get_secret(
                read_session, "kor_travel_geo_v2_api_key"
            )
            # place/secret SELECT가 연 transaction과 connection을 HTTP 전에 반환한다.
            await read_session.commit()
        if not _configured(api_key):
            return EnrichResult("skipped")

        if force_token is not None:
            lookup = await resolve_admin_region_lookup(
                snapshot,
                base_url=base_url,
                api_key=api_key,
                http_client=http_client,
            )
            region = lookup.region
            # 릴리스가 호출 사이에 바뀌거나 옛 서버가 토큰을 주지 않으면 봉인하지 않는다.
            if compare_data_tokens(force_token, lookup.data_token) != "match":
                return EnrichResult("errored")
        else:
            region = await resolve_admin_region(
                snapshot,
                base_url=base_url,
                api_key=api_key,
                http_client=http_client,
            )
            if region is None:
                return EnrichResult("skipped")

        if region is not None and _loses_admin_name(snapshot, region):
            return EnrichResult("errored")

        async with session_factory() as write_session:
            from ktc.services import feature_export_service

            # 기존 보정/공급과 같은 export -> place -> audit 잠금 순서를 유지한다.
            await feature_export_service.acquire_feature_export_lock(write_session)
            row = (
                await write_session.execute(
                    select(TravelPlace, _PLACE_XMIN)
                    .where(TravelPlace.place_id == place_id)
                    .with_for_update()
                )
            ).one_or_none()
            if row is None:
                await write_session.commit()
                return EnrichResult("skipped")
            current, current_version = row
            if _admin_snapshot(current, int(current_version)) != snapshot:
                await write_session.commit()
                return EnrichResult("skipped")
            # finalizer와 같은 place -> audit lock 순서를 지킨다. 외부 HTTP 뒤에도
            # pending owner가 그대로인 경우에만 늦은 응답을 실제 장소에 적용한다.
            if apply_guard is not None and not await _admin_guard_matches(
                write_session,
                apply_guard,
                for_update=True,
            ):
                await write_session.commit()
                return EnrichResult("skipped")
            before = _export_admin_state(current)
            if region is None:
                current.admin_code_geo_data_token = force_token
                current.admin_code_source = ADMIN_CODE_SOURCE_UNRESOLVED
                current.admin_code_updated_at = utcnow()
                outcome = "unresolved"
            else:
                apply_admin_region(current, region)
                outcome = "resolved"
            dirty = before != _export_admin_state(current)
            if dirty:
                await feature_export_service.mark_place_candidates_dirty(
                    write_session, place_id, reason="geo_release"
                )
            await write_session.commit()
            return EnrichResult(outcome, dirty=dirty)
    except Exception:  # noqa: BLE001 - 격리 세션의 실패는 장소별 재시도 대상으로 반환한다
        return EnrichResult("errored")


async def _admin_guard_matches(
    session: AsyncSession,
    guard: AdminEnrichmentGuard,
    *,
    for_update: bool = False,
) -> bool:
    stmt = (
        select(AuditLog)
        .where(AuditLog.id == guard.audit_log_id)
        .execution_options(populate_existing=True)
    )
    if for_update:
        stmt = stmt.with_for_update()
    audit_log = (await session.execute(stmt)).scalar_one_or_none()
    if audit_log is None or not audit_log.payload_json:
        return False
    try:
        payload = json.loads(audit_log.payload_json)
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, dict):
        return False
    return (
        audit_log.idempotency_key is not None
        and audit_log.idempotency_state == "pending"
        and payload.get("idempotency_key") == audit_log.idempotency_key
        and payload.get("idempotency_state") == audit_log.idempotency_state
        and payload.get("pending_owner") == guard.pending_owner
    )


async def enrich_place_admin_codes(
    session: AsyncSession,
    place: TravelPlace,
    *,
    http_client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
) -> bool:
    """좌표 기준 행정구역 코드를 채운다.

    외부 API 실패가 장소 확정 흐름을 막지 않도록 best-effort로 동작한다. 이미
    `sigungu_code`와 `legal_dong_code`가 모두 있으면 다시 호출하지 않는다.
    """
    if place.sigungu_code and place.legal_dong_code:
        return False
    resolved_settings = settings or get_settings()
    base_url = resolved_settings.KOR_TRAVEL_GEO_V2_BASE_URL.strip()
    if not _configured(base_url):
        return False
    from ktc.services import settings_service  # 지연 import: place_service 순환 회피

    api_key = await settings_service.get_secret(session, "kor_travel_geo_v2_api_key")
    if not _configured(api_key):
        return False

    async def _fetch(client: httpx.AsyncClient) -> AdminRegion | None:
        return await fetch_admin_region(
            client,
            lat=place.latitude,
            lon=place.longitude,
            base_url=base_url,
            api_key=api_key,
        )

    try:
        if http_client is not None:
            region = await _fetch(http_client)
        else:
            async with ops_console.http_client(timeout=GEO_HTTP_TIMEOUT) as client:
                region = await _fetch(client)
    except Exception:  # noqa: BLE001 - 선택적 Geo 조회 실패가 장소 확정을 막지 않게 한다
        return False
    if region is None or _loses_admin_name(place, region):
        return False
    apply_admin_region(place, region)
    return True


async def fetch_admin_region(
    client: httpx.AsyncClient,
    *,
    lat: float,
    lon: float,
    base_url: str,
    api_key: str,
) -> AdminRegion | None:
    return (
        await fetch_admin_region_lookup(
            client,
            lat=lat,
            lon=lon,
            base_url=base_url,
            api_key=api_key,
        )
    ).region


async def fetch_admin_region_lookup(
    client: httpx.AsyncClient,
    *,
    lat: float,
    lon: float,
    base_url: str,
    api_key: str,
) -> AdminLookup:
    """kor-travel-geo v2 reverse 응답에서 행정구역 정보를 추출한다."""
    response = await client.post(
        f"{base_url.rstrip('/')}/v2/reverse",
        headers=_geo_headers(api_key),
        json={
            "lon": lon,
            "lat": lat,
            "include_region": True,
            "include_zipcode": False,
            "radius_m": 200,
        },
    )
    response.raise_for_status()
    payload = _validated_payload(response, allow_not_found=True)
    data_token = _payload_data_token(payload)
    if payload["status"] == "NOT_FOUND":
        if payload.get("candidates", []) != []:
            raise ValueError("geo reverse 상태와 후보 불일치")
        return AdminLookup(None, data_token)
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        raise TypeError("geo reverse candidates 형식 오류")
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise TypeError("geo reverse candidate 형식 오류")
        for field in ("region", "address"):
            if candidate.get(field) is not None and not isinstance(
                candidate[field], dict
            ):
                raise TypeError("geo reverse candidate 필드 형식 오류")
    best = _RegionParts()
    for candidate in candidates:
        parts = _region_from_candidate(candidate)
        if parts.sigungu_code and parts.dong_code:
            # Geo의 완전한 리 후보도 legal_dong에 상위 명칭이 올 수 있다.
            # 이미 처리할 후보를 확정한 뒤 부모 검증에만 반경을 한 번 쓴다.
            if (
                _is_li(parts.dong_code)
                and parts.dong
                and not parts.eup_myeon_dong
                and data_token is not None
            ):
                best = parts
                break
            return _lookup(parts, _RegionParts(), data_token)
        # 기존 후보 순서를 유지하되 시도만 있는 후보보다 저장 가능한 후보를 우선한다.
        if best.sigungu_code or best.dong_code:
            continue
        if parts.sigungu_code or parts.dong_code or not best.sido_code:
            best = parts
    radius, radius_token = await _fetch_region_within_radius(
        client, lat=lat, lon=lon, base_url=base_url, api_key=api_key
    )
    token = (
        data_token if compare_data_tokens(data_token, radius_token) == "match" else None
    )
    return _lookup(best, radius, token)


@dataclass(frozen=True)
class _RegionParts:
    """저장 전 대조할 원본 계층. 시도 단독과 8자리 읍면동도 그대로 유지한다."""

    sido_code: str | None = None
    sigungu_code: str | None = None
    dong_code: str | None = None
    sido: str | None = None
    sigungu: str | None = None
    dong: str | None = None
    eup_myeon_dong: str | None = None


async def _fetch_region_within_radius(
    client: httpx.AsyncClient,
    *,
    lat: float,
    lon: float,
    base_url: str,
    api_key: str,
) -> tuple[_RegionParts, str | None]:
    response = await client.post(
        f"{base_url.rstrip('/')}/v2/regions/within-radius",
        headers=_geo_headers(api_key),
        json={
            "lon": lon,
            "lat": lat,
            "radius_km": 1,
            "levels": ["sido", "sigungu", "emd"],
        },
    )
    response.raise_for_status()
    payload = _validated_payload(response, allow_not_found=False)
    data_token = _payload_data_token(payload)

    def containing(field: str, width: int) -> tuple[str | None, str | None]:
        values = payload.get(field)
        if not isinstance(values, list):
            raise TypeError("geo radius collection 형식 오류")
        selected: tuple[str, str | None] | None = None
        relations: dict[str, str] = {}
        for item in values:
            if not isinstance(item, dict):
                raise TypeError("geo radius collection 형식 오류")
            code = _validate_code(item.get("code"), (width,))
            if code is None:
                raise ValueError("geo radius code 누락")
            name = _clean_str(item.get("name"))
            relation = item.get("relation")
            # relation을 생략한 기존 단일 행 응답만 호환한다.
            if "relation" not in item and len(values) == 1:
                relation = "contains"
            if relation not in ("contains", "overlaps"):
                raise ValueError("geo radius relation 형식 오류")
            if relations.setdefault(code, relation) != relation:
                raise ValueError("geo radius 포함 관계 불일치")
            if relation == "overlaps":
                continue
            if selected is not None:
                if selected[0] != code:
                    raise ValueError("geo radius 포함 지역 중복")
                name = _compatible_name(selected[1], name)
            selected = (code, name)
        if values and selected is None:
            raise ValueError("geo radius 포함 지역 미확인")
        return selected or (None, None)

    sido_code, sido = containing("sido", 2)
    sigungu_code, sigungu = containing("sigungu", 5)
    dong_code, dong = containing("emd", 8)
    return _RegionParts(
        sido_code, sigungu_code, dong_code, sido, sigungu, dong
    ), data_token


def _is_li(code: str | None) -> bool:
    return bool(code and len(code) == 10 and not code.endswith("00"))


def _loses_admin_name(
    place: TravelPlace | AdminEnrichmentSnapshot, region: AdminRegion
) -> bool:
    """부분 응답으로 같은 지역의 이름을 지운 채 새 지문을 기록하지 않는다."""
    return bool(
        (
            place.sigungu_code
            and place.sigungu_name
            and region.sigungu_code in (None, place.sigungu_code)
            and not region.sigungu_name
        )
        or (
            place.legal_dong_code
            and place.legal_dong_name
            and region.legal_dong_code in (None, place.legal_dong_code)
            and not region.legal_dong_name
        )
    )


def apply_admin_region(place: TravelPlace, region: AdminRegion) -> None:
    """행정구역 정보를 TravelPlace에 반영한다."""
    place.sigungu_code = region.sigungu_code
    place.sigungu_name = region.sigungu_name
    place.legal_dong_code = region.legal_dong_code
    place.legal_dong_name = region.legal_dong_name
    place.admin_code_geo_data_token = region.data_token
    place.admin_code_source = ADMIN_CODE_SOURCE
    place.admin_code_updated_at = utcnow()


def _region_from_candidate(candidate: dict[str, Any]) -> _RegionParts:
    region = candidate.get("region") or {}
    address = candidate.get("address") or {}
    sig = _validate_code(region.get("sig_cd"), (2, 5))
    bjd = _validate_code(region.get("bjd_cd"), (8, 10))
    dong = _compatible_code(
        bjd, _validate_code(address.get("legal_dong_code"), (8, 10))
    )
    _compatible_code(sig, dong)
    sido_name = _clean_str(region.get("sido"))
    sigungu_name = _clean_str(region.get("sigungu"))
    legal_name = _clean_str(region.get("legal_dong"))
    emd_name = _clean_str(region.get("eup_myeon_dong"))
    # 같은 후보의 주소 코드도 읍면동과 상위 명칭의 근거가 된다.
    # 주소만 리까지 구체적이면 region의 읍면동 명칭을 리 후보로 쓰지 않는다.
    if _is_li(dong):
        if bjd and len(bjd) == 8:
            emd_name = _compatible_name(legal_name, emd_name)
        dong_name = legal_name if bjd == dong else None
    else:
        dong_name = _compatible_name(legal_name, emd_name)
    return _RegionParts(
        sido_code=sig if sig and len(sig) == 2 else None,
        sigungu_code=sig if sig and len(sig) == 5 else None,
        dong_code=dong,
        sido=sido_name if sig or dong else None,
        sigungu=sigungu_name if dong or (sig and len(sig) == 5) else None,
        dong=dong_name if dong else None,
        eup_myeon_dong=emd_name,
    )


def _compatible_code(*codes: str | None) -> str | None:
    """선택한 코드들이 한 계층에 속할 때만 가장 구체적인 코드를 반환한다."""
    present = [code for code in codes if code]
    if not present:
        return None
    deepest = max(present, key=len)
    if any(not deepest.startswith(code) for code in present):
        raise ValueError("geo 행정구역 코드 불일치")
    return deepest


def _name_key(name: str) -> str:
    return unicodedata.normalize("NFC", "".join(name.split()))


def _compatible_name(primary: str | None, fallback: str | None) -> str | None:
    if primary and fallback and _name_key(primary) != _name_key(fallback):
        raise ValueError("geo 행정구역 명칭 불일치")
    return primary or fallback


def _li_name(
    primary: _RegionParts, radius: _RegionParts, token: str | None
) -> str | None:
    """Geo의 legal_dong은 리 명칭이 없으면 읍면동명이다. 상위 명칭과 구별될 때만 쓴다."""
    # _lookup에서 코드 계층 대조를 통과한 동일 지문의 읍면동명만 근거가 된다.
    parent = _compatible_name(primary.eup_myeon_dong, radius.dong if token else None)
    name = primary.dong
    if not parent or not name or _name_key(name).endswith(("읍", "면", "동", "가")):
        return None
    ancestors = (
        primary.sido,
        primary.sigungu,
        radius.sido,
        radius.sigungu,
        parent,
        radius.dong,
    )
    return (
        None if any(p and _name_key(name) == _name_key(p) for p in ancestors) else name
    )


def _lookup(
    primary: _RegionParts, radius: _RegionParts, token: str | None
) -> AdminLookup:
    # 저장할 하위 코드가 없어도 시도 충돌을 먼저 검사한다.
    _compatible_code(
        primary.sido_code,
        primary.sigungu_code,
        primary.dong_code,
        radius.sido_code,
        radius.sigungu_code,
        radius.dong_code,
    )
    sig = primary.sigungu_code or radius.sigungu_code
    dong = _normalize_legal_dong_code(primary.dong_code or radius.dong_code)
    sido = _compatible_name(primary.sido, radius.sido)
    sigungu = _compatible_name(primary.sigungu, radius.sigungu)
    if not sig and not dong:
        return AdminLookup(None, token)
    if _is_li(dong):
        legal = _li_name(primary, radius, token)
    else:
        legal = _compatible_name(primary.dong, radius.dong)
    region = AdminRegion(
        sigungu_code=sig,
        sigungu_name=_join_name(sido, sigungu) if sig and sigungu else None,
        legal_dong_code=dong,
        legal_dong_name=_join_name(sido, sigungu, legal) if dong and legal else None,
        data_token=token,
    )
    return AdminLookup(region, token)


def _normalize_legal_dong_code(value: str | None) -> str | None:
    if not value:
        return None
    _validate_code(value, (8, 10))
    if len(value) == 8:
        return f"{value}00"
    return value


def _join_name(*parts: str | None) -> str | None:
    text = " ".join(part for part in parts if part)
    return text or None


def _clean_str(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("geo 문자열 필드 형식 오류")
    text = value.strip()
    return text or None


def _configured(value: str | None) -> bool:
    if not value:
        return False
    lowered = value.strip().casefold()
    return not lowered.startswith("your_") and "placeholder" not in lowered


def parse_data_token(value: Any) -> str | None:
    """geo ADR-069의 dd1- 서빙 내용 지문 토큰만 인정한다."""
    if isinstance(value, str) and re.fullmatch(DATA_TOKEN_PATTERN, value):
        return value
    return None


def _payload_data_token(payload: dict[str, Any]) -> str | None:
    dataset = payload.get("dataset")
    if dataset is None:
        return None
    if not isinstance(dataset, dict):
        raise TypeError("geo dataset 응답 형식 오류")
    token = dataset.get("data_token")
    if token is not None and parse_data_token(token) is None:
        raise ValueError("geo data_token 응답 형식 오류")
    return token


def _validated_payload(
    response: httpx.Response, *, allow_not_found: bool
) -> dict[str, Any]:
    payload = response.json()
    statuses = ("OK", "NOT_FOUND") if allow_not_found else ("OK",)
    if not isinstance(payload, dict) or payload.get("status") not in statuses:
        raise ValueError("geo 응답 형식 오류")
    return payload


def _validate_code(value: str | None, widths: tuple[int, ...]) -> str | None:
    if value is not None and not isinstance(value, str):
        raise TypeError("geo 행정코드 형식 오류")
    if value is not None and (
        len(value) not in widths or any(c not in "0123456789" for c in value)
    ):
        raise ValueError("geo 행정코드 형식 오류")
    return value
