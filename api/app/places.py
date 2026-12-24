"""카카오 키워드 검색으로 장소 후보를 찾고 응답을 메모리에 둔다."""
import os
import time

import httpx

KAKAO_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
SEARCH_TTL = 24 * 3600
_cache: dict[str, tuple[float, list]] = {}


class NoKey(RuntimeError):
    """KAKAO_REST_KEY 가 없음"""


def _search(query: str) -> list[dict]:
    """카카오 키워드 검색. 같은 검색어는 하루 동안 다시 부르지 않는다."""
    key = os.environ.get("KAKAO_REST_KEY")
    if not key:
        raise NoKey("KAKAO_REST_KEY 가 없어요 (.env 확인)")
    hit = _cache.get(query)
    if hit and time.time() - hit[0] < SEARCH_TTL:
        return hit[1]
    params = {"query": query, "size": 5}
    r = httpx.get(KAKAO_URL, params=params, headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
    r.raise_for_status()
    docs = r.json().get("documents", [])
    _cache[query] = (time.time(), docs)
    return docs


def candidates(query: str) -> list[dict]:
    """장소 등록 후보. 현재 위치 없이 이름으로만 찾는다."""
    return [{"name": d["place_name"], "address": d.get("road_address_name") or d.get("address_name") or "",
             "lat": float(d["y"]), "lng": float(d["x"])} for d in _search(query)[:5]]
