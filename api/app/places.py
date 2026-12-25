"""카카오 키워드 검색으로 장소 후보를 찾고 응답을 메모리에 둔다."""
import os
import time
from threading import Lock

import httpx

KAKAO_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
SEARCH_TTL = 24 * 3600
SEARCH_SIZE = 10
CACHE_LIMIT = 256
_cache: dict[str, tuple[float, list]] = {}
_cache_lock = Lock()


class NoKey(RuntimeError):
    """KAKAO_REST_KEY 가 없음"""


def _search(query: str) -> list[dict]:
    """카카오 키워드 검색. 같은 검색어는 하루 동안 다시 부르지 않는다."""
    key = os.environ.get("KAKAO_REST_KEY")
    if not key:
        raise NoKey("KAKAO_REST_KEY 가 없어요 (.env 확인)")
    with _cache_lock:
        hit = _cache.get(query)
    if hit and time.time() - hit[0] < SEARCH_TTL:
        return hit[1]
    params = {"query": query, "size": SEARCH_SIZE}
    r = httpx.get(KAKAO_URL, params=params, headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
    r.raise_for_status()
    docs = r.json().get("documents", [])[:SEARCH_SIZE]
    with _cache_lock:
        _cache.pop(query, None)
        _cache[query] = (time.time(), docs)
        if len(_cache) > CACHE_LIMIT:
            del _cache[next(iter(_cache))]
    return docs


def candidates(query: str) -> list[dict]:
    """장소 등록 후보. 현재 위치 없이 이름으로만 찾는다."""
    return [{"name": d["place_name"], "address": d.get("road_address_name") or d.get("address_name") or "",
             "category": d.get("category_group_name") or (d.get("category_name") or "").rsplit(">", 1)[-1].strip(),
             "lat": float(d["y"]), "lng": float(d["x"])} for d in _search(query)]
