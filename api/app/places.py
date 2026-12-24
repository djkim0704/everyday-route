"""지도: 내 위치 근처에서 신청할 곳(주민센터 · 구청 · 보건소 …)을 카카오 로컬 검색으로 찾는다.

신청할 곳 종류(community_center 등)는 보정표의 '신청할 곳' 칸(api/app/correct.py)에서 온다.
종류마다 검색어와 카테고리를 정해 두고, 검색 결과 중 카테고리가 맞는 가장 가까운 곳 하나를 고른다.
검색 결과는 메모리에 SEARCH_TTL 동안 둔다 (같은 동네 · 같은 종류는 다시 안 부름).
"""
import math
import os
import time

import httpx

KAKAO_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
RADIUS = 5000          # m, 카카오 최대 20000
SEARCH_TTL = 24 * 3600

# 종류 → (검색어, 카테고리 맨 끝에 들어 있어야 하는 말, 이름이 이렇게 끝나면 먼저). 검색어의 {area} 는 사용자 지역 이름
# ('서울특별시 광진구', 세종 · 제주는 시도 이름) → '서울특별시 광진구청' · '세종특별자치시청'
# 거리순 검색은 주차장 · 화장실 · 분소도 섞여 나와서 카테고리로 거르고 본 건물 이름을 먼저 고른다
SEARCH = {
    "community_center": ("행정복지센터", ("행정복지센터", "주민센터"), ("주민센터", "행정복지센터")),
    "district_office": ("{area}청", ("구청", "시청", "군청", "도청"), ("구청", "시청", "군청", "도청")),
    "health_center": ("{area} 보건소", ("보건소",), ("보건소",)),
    "job_center": ("고용복지플러스센터", ("고용센터", "고용복지"), ("센터",)),
    "welfare_center": ("종합사회복지관", ("사회복지관", "복지관"), ("복지관",)),
    "nps": ("국민연금공단", ("국민연금공단",), ("지사",)),
    "nhis": ("국민건강보험공단", ("국민건강보험공단",), ("지사",)),
    "post_office": ("우체국", ("우체국",), ("우체국",)),
    "tax_office": ("세무서", ("세무서",), ("세무서",)),
}
# 종류 → 화면 이름 (보정표에도 이 이름으로 적는다)
LABELS = {"community_center": "주민센터", "district_office": "시·군·구청", "health_center": "보건소", "job_center": "고용센터",
          "welfare_center": "복지관", "nps": "국민연금공단", "nhis": "건강보험공단", "post_office": "우체국",
          "tax_office": "세무서", "online": "온라인", "other": "그 밖의 기관"}
NOT_ON_MAP = ("online", "other")
OWN_DISTRICT = ("district_office", "health_center")   # 가까운 곳이 아니라 내가 사는 시군구의 기관으로 가야 함 → 반경 없이 이름으로

_cache: dict[tuple, tuple[float, list]] = {}


class NoKey(RuntimeError):
    """KAKAO_REST_KEY 가 없음"""


def _search(query: str, lng: float | None = None, lat: float | None = None, size: int = 5) -> list[dict]:
    """카카오 키워드 검색. 좌표를 주면 그 근처에서 가까운 순"""
    key = os.environ.get("KAKAO_REST_KEY")
    if not key:
        raise NoKey("KAKAO_REST_KEY 가 없어요 (.env 확인)")
    ck = (query, round(lng, 3) if lng else None, round(lat, 3) if lat else None, size)
    hit = _cache.get(ck)
    if hit and time.time() - hit[0] < SEARCH_TTL:
        return hit[1]
    params = {"query": query, "size": size}
    if lng is not None and lat is not None:
        params.update(x=lng, y=lat, radius=RADIUS, sort="distance")
    r = httpx.get(KAKAO_URL, params=params, headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
    r.raise_for_status()
    docs = r.json().get("documents", [])
    _cache[ck] = (time.time(), docs)
    return docs


def _meters(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """두 좌표 사이 거리 (m, 하버사인)"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return int(2 * 6_371_000 * math.asin(math.sqrt(a)))


def area_center(area: str) -> tuple[float, float]:
    """위치를 못 받았을 때 기준점: 시군구청(세종 · 제주는 시청 · 도청) 좌표 (lat, lng)"""
    docs = _search(f"{area}청", size=1)
    if not docs:
        return 37.5665, 126.9780          # 못 찾으면 서울시청
    return float(docs[0]["y"]), float(docs[0]["x"])


def nearest(kind: str, area: str, lat: float, lng: float) -> dict | None:
    """그 종류에서 카테고리가 맞는 가장 가까운 곳 (본 건물 이름을 먼저)"""
    query, cats, suffixes = SEARCH[kind]
    found = (_search(query.format(area=area), size=15) if kind in OWN_DISTRICT
             else _search(query.format(area=area), lng, lat, size=15))
    docs = [dict(d) for d in found if any(c in d.get("category_name", "").split(" > ")[-1] for c in cats)]
    for d in docs:                    # 저장해 둔 검색 결과는 건드리지 않고 복사본에 이번 위치 기준 거리
        if kind in OWN_DISTRICT or not d.get("distance"):
            d["distance"] = _meters(lat, lng, float(d["y"]), float(d["x"]))
    if not docs:
        return None
    d = min(docs, key=lambda d: (not d["place_name"].endswith(suffixes), int(d.get("distance") or 0)))
    return {"name": d["place_name"], "address": d.get("road_address_name") or d.get("address_name"),
            "phone": d.get("phone"), "url": d.get("place_url"), "distance": int(d.get("distance") or 0),
            "lat": float(d["y"]), "lng": float(d["x"])}


def map_get(items: list[dict], area: str, lat: float | None, lng: float | None) -> dict:
    """결과 items(판정 안 된 것 · 해당 안 됨 제외) → 지도에 놓을 곳.
    {center, mine, places: [{kind, label, ...곳, services}], online: [...], unknown: [...], missing_kinds}"""
    mine = lat is not None and lng is not None
    if not mine:
        lat, lng = area_center(area)
    by_kind: dict[str, list] = {}
    online, unknown = [], []
    for i in items:
        brief = {"id": i["id"], "name": i["name"], "verdict": i["verdict"]}
        kinds = [k for k in i.get("places") or [] if k in SEARCH]
        for k in kinds:
            by_kind.setdefault(k, []).append(brief)
        if not kinds:
            (online if "online" in (i.get("places") or []) else unknown).append(brief)
    places, missing = [], []
    for k, services in sorted(by_kind.items(), key=lambda kv: -len(kv[1])):
        p = nearest(k, area, lat, lng)
        if p is None:
            missing.append(LABELS[k])
            continue
        places.append({"kind": k, "label": LABELS[k], **p, "services": services})
    return {"center": {"lat": lat, "lng": lng}, "mine": mine, "places": places,
            "online": online, "unknown": unknown, "missing_kinds": missing}


def candidates(query: str) -> list[dict]:
    """장소 등록 후보. 현재 위치 없이 이름으로만 찾는다."""
    return [{"name": d["place_name"], "address": d.get("road_address_name") or d.get("address_name") or "",
             "lat": float(d["y"]), "lng": float(d["x"])} for d in _search(query, size=5)[:5]]
