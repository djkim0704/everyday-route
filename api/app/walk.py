"""카카오 도보 경로를 받아 화면에 필요한 값만 돌려준다."""
from math import ceil
import os

import httpx

from api.app.places import NoKey
from api.app.transit import BadRoute, _points, trusted_url


URL = "https://dapi.kakao.com/v2/routing/walk"
NO_ROUTE = {
    "START_LINK_NOT_FOUND": "출발지 근처에서 걷는 길을 찾지 못했어요.",
    "END_LINK_NOT_FOUND": "도착지 근처에서 걷는 길을 찾지 못했어요.",
    "ROUTE_RESULT_NOT_FOUND": "두 장소 사이의 걷는 길을 찾지 못했어요.",
    "TOO_FAR_AWAY": "걸어가기에는 너무 멀어요.",
    "TOO_MANY_SEARCH_LINK": "걸어가기에는 너무 멀어요.",
}


def _step(step: dict) -> dict:
    p = step["properties"]
    return {"type": "WALKING", "minutes": ceil(p["time"] / 60), "vehicles": [],
            "from": "", "to": "", "guidance": p.get("guidance") or "", "points": _points(step)}


def get(start: dict, end: dict) -> dict:
    """출발·도착 좌표로 도보 경로를 받는다."""
    key = os.environ.get("KAKAO_REST_KEY")
    if not key:
        raise NoKey("KAKAO_REST_KEY 가 없어요.")
    params = {"start_x": start["lng"], "start_y": start["lat"], "end_x": end["lng"], "end_y": end["lat"]}
    r = httpx.get(URL, params=params, headers={"Authorization": f"KakaoAK {key}"}, timeout=8)
    r.raise_for_status()
    data = r.json()
    status = data["status"]
    if status == "SAME_POINT":
        raise BadRoute("출발지와 도착지가 같아요. 다른 장소를 골라 주세요.")
    if status in NO_ROUTE:
        return {"routes": [], "message": NO_ROUTE[status]}
    if status != "OK":
        raise ValueError("알 수 없는 카카오 경로 상태")

    route = data["route"]
    props = route["properties"]
    steps = [_step(step) for leg in route["legs"] for step in leg["steps"]]
    return {"routes": [{
        "kind": "WALK", "minutes": ceil(props["totalTime"] / 60), "distance": props["totalDistance"],
        "transfers": 0, "fare": {}, "first": None, "steps": steps,
        "url": trusted_url(props.get("landingUrl")),
    }], "message": None}
