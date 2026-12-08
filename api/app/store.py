"""서비스 데이터: 고른 지역의 것을 그때 정부24 API(odcloud gov24 v3)로 받아 메모리에 둔다. 미리 받아 두지 않는다.

받는 단위와 보관 (TTL 하루, 지나면 다음 요청 때 다시 받음):
  지역 서비스   serviceList cond[소관기관코드::EQ] = 지역의 기관 코드마다 (시군구 · 시도 · 시도 교육청, regions.py)
                산하 기관(지방공기업 · 출연기관)도 이 코드라 같이 온다
  전국 서비스   serviceList cond[소관기관유형::EQ] = 중앙행정기관 · 공공기관 (어느 지역이든 같아서 한 번 받아 같이 씀)
  지원조건 코드 supportConditions 전체 (약 1만 개 · 11쪽). 기관으로 거를 수 없어 서비스마다 받으면 1,600번이 넘어서 전체를 받는다
  상세          serviceDetail cond[서비스ID::EQ] — 상세 화면을 열 때 하나씩
쪽(1000개)이 여러 개면 첫 쪽의 matchCount 를 보고 나머지를 동시에 받는다.
같은 것을 동시에 받지 않게 받는 단위마다 잠근다. 받기에 실패하면 FetchError (다른 방법으로 대신하지 않음 → 502).
나중에 Redis 로 옮겨 시험한다 (서버를 다시 켜도 남게).
"""
import asyncio
import os
import time

import httpx

from api.app import regions

BASE = "https://api.odcloud.kr/api/gov24/v3/"
PER_PAGE = 1000
TTL = 24 * 3600
TIMEOUT = 30
NATIONAL = ("중앙행정기관", "공공기관")   # 어느 지역이든 받는 서비스의 소관기관유형

by_id: dict[str, dict] = {}        # 서비스ID → 서비스 (API 원본 그대로, 받은 것 전부)
conditions: dict[str, dict] = {}   # 서비스ID → 지원조건 코드
details: dict[str, dict] = {}      # 서비스ID → 상세 원본 (serviceDetail)
_lists: dict[str, tuple[float, list[str]]] = {}   # 받는 단위('org:3040000' · 'type:공공기관') → (받은 시각, 서비스ID)
_cond_at = 0.0
_locks: dict[str, asyncio.Lock] = {}


class NoKey(RuntimeError):
    """DATA_GO_KR_KEY 가 없음 → 503"""


class FetchError(RuntimeError):
    """정부24 API 를 받지 못함 → 502"""


async def _get(client: httpx.AsyncClient, ep: str, params: dict) -> dict:
    """한 번 부르기. {data, matchCount, …}"""
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key:
        raise NoKey("DATA_GO_KR_KEY 가 없어요 (.env 확인)")
    try:
        r = await client.get(BASE + ep, params={"serviceKey": key, "perPage": PER_PAGE, **params})
        r.raise_for_status()
        d = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise FetchError(f"정부24 {ep} 를 받지 못했어요 ({type(e).__name__})") from e
    if "data" not in d:
        raise FetchError(f"정부24 {ep} 응답이 이상해요: {str(d)[:200]}")
    return d


async def _all(ep: str, cond: dict) -> list[dict]:
    """조건에 맞는 것 전부. 첫 쪽의 matchCount 로 남은 쪽 수를 알고 나머지를 동시에"""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        first = await _get(client, ep, {"page": 1, **cond})
        pages = -(-first.get("matchCount", len(first["data"])) // PER_PAGE)
        rest = await asyncio.gather(*(_get(client, ep, {"page": p, **cond}) for p in range(2, pages + 1)))
    return first["data"] + [row for d in rest for row in d["data"]]


def _fresh(at: float) -> bool:
    return time.time() - at < TTL


async def _list(unit: str, cond: dict) -> list[str]:
    """받는 단위 하나의 서비스ID (TTL 안이면 다시 안 받음)"""
    hit = _lists.get(unit)
    if hit and _fresh(hit[0]):
        return hit[1]
    async with _locks.setdefault(unit, asyncio.Lock()):
        hit = _lists.get(unit)
        if hit and _fresh(hit[0]):
            return hit[1]
        rows = await _all("serviceList", cond)
        for s in rows:
            by_id[s["서비스ID"]] = s
        _lists[unit] = (time.time(), [s["서비스ID"] for s in rows])
        return _lists[unit][1]


async def _conditions() -> None:
    """지원조건 코드 전체 (TTL 안이면 다시 안 받음)"""
    global _cond_at
    if _fresh(_cond_at):
        return
    async with _locks.setdefault("conditions", asyncio.Lock()):
        if _fresh(_cond_at):
            return
        rows = await _all("supportConditions", {})
        conditions.update({c["서비스ID"]: c for c in rows})
        _cond_at = time.time()


def _units(region: dict) -> list[tuple[str, dict]]:
    """지역 하나에 필요한 받는 단위: 전국(유형) + 지역 기관 코드"""
    return ([(f"type:{t}", {"cond[소관기관유형::EQ]": t}) for t in NATIONAL]
            + [(f"org:{c}", {"cond[소관기관코드::EQ]": c}) for c in region["orgs"]])


async def load(region_code: str) -> list[dict]:
    """고른 지역에서 볼 서비스(전국 + 지역)를 받아 두고 돌려준다. 지원조건 코드도 함께 받아 둔다"""
    region = regions.get(region_code)
    if region is None:
        raise KeyError(region_code)
    lists, _ = await asyncio.gather(asyncio.gather(*(_list(u, c) for u, c in _units(region))), _conditions())
    return [by_id[sid] for sid in dict.fromkeys(sid for ids in lists for sid in ids)]


async def load_all() -> list[dict]:
    """전국 서비스 전부와 지원조건 코드 (api/scripts/sheet_rows.py 가 보정표에 넣을 다음 서비스를 고를 때). 보관 단위는 'all'"""
    ids, _ = await asyncio.gather(_list("all", {}), _conditions())
    return [by_id[sid] for sid in ids]


async def service(benefit_id: str) -> dict | None:
    """서비스 하나 (받아 둔 것, 없으면 그 하나만 받음). 없는 id 면 None"""
    if benefit_id not in by_id:
        rows = await _all("serviceList", {"cond[서비스ID::EQ]": benefit_id})
        if not rows:
            return None
        by_id[benefit_id] = rows[0]
    return by_id[benefit_id]


async def detail(benefit_id: str) -> dict:
    """서비스 하나의 정부24 상세 원본 (서류 · 신청 주소 · 문의처 · 법령). 없으면 {}"""
    if benefit_id not in details:
        rows = await _all("serviceDetail", {"cond[서비스ID::EQ]": benefit_id})
        details[benefit_id] = rows[0] if rows else {}
    return details[benefit_id]


def stats() -> dict:
    """받아 둔 양 (확인용)"""
    return {"services": len(by_id), "conditions": len(conditions), "details": len(details),
            "units": {u: len(ids) for u, (_, ids) in _lists.items()}}
