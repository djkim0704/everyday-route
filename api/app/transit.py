"""카카오 대중교통 경로를 받아 화면에 필요한 값만 돌려준다."""
from datetime import datetime
from math import ceil
import os
from zoneinfo import ZoneInfo

import httpx

from api.app.places import NoKey


URL = "https://dapi.kakao.com/v2/routing/publictraffic"
SEOUL = ZoneInfo("Asia/Seoul")
NO_ROUTE = {
    "STARTNODES_NULL": "출발지 근처에서 대중교통을 찾지 못했어요.",
    "ENDNODES_NULL": "도착지 근처에서 대중교통을 찾지 못했어요.",
    "NO_RESULTS": "두 장소 사이의 대중교통 경로를 찾지 못했어요.",
}
BAD_ROUTE = {
    "EQUAL_POINTS": "출발지와 도착지가 같아요. 다른 장소를 골라 주세요.",
    "INVALID_REQUEST": "경로를 조회할 수 없어요. 출발지와 도착지를 다시 골라 주세요.",
}


class BadRoute(ValueError):
    """출발지나 도착지를 다시 골라야 하는 요청."""


def trusted_url(url) -> str | None:
    """카카오맵 https 주소만 남긴다."""
    return url if isinstance(url, str) and url.startswith("https://map.kakao.com/") else None


def _points(step: dict) -> list:
    """단계 선이 없거나 좌표가 잘못됐으면 그 단계의 선만 빼고 안내는 남긴다."""
    path = step.get("path")
    points = path.get("points") if isinstance(path, dict) else None
    if not isinstance(points, list) or len(points) < 2:
        return []
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            return []
        lng, lat = point
        if (type(lng) not in (int, float) or type(lat) not in (int, float)
                or not (-180 <= lng <= 180 and -90 <= lat <= 90)):
            return []
    return points


def _step(step: dict, night: bool) -> dict | None:
    p = step["properties"]
    kind = p["type"]
    names = list(dict.fromkeys(v["name"] for v in p.get("vehicles", [])
                               if night or "(심야)" not in v["name"]))
    if kind == "BUS" and not names:
        return None
    stops = [s["name"] for s in p.get("stops", [])]
    result = {"type": kind, "minutes": ceil(p["time"] / 60), "vehicles": names,
              "from": stops[0] if stops else "", "to": stops[-1] if stops else "", "points": _points(step)}
    if kind == "SUBWAY":
        result["stops"] = stops
        result["types"] = list(dict.fromkeys(v["type"] for v in p.get("vehicles", [])
                                             if v.get("type") and v["name"] in names))
    return result


def get(start: dict, end: dict, now: datetime) -> dict:
    """출발·도착 좌표로 경로를 받고 한국 시각에 맞지 않는 심야 버스를 뺀다."""
    key = os.environ.get("KAKAO_REST_KEY")
    if not key:
        raise NoKey("KAKAO_REST_KEY 가 없어요.")
    params = {"start_x": start["lng"], "start_y": start["lat"], "end_x": end["lng"], "end_y": end["lat"]}
    r = httpx.get(URL, params=params, headers={"Authorization": f"KakaoAK {key}"}, timeout=8)
    r.raise_for_status()
    data = r.json()
    status = data["status"]
    if status in NO_ROUTE:
        return {"routes": [], "message": NO_ROUTE[status]}
    if status in BAD_ROUTE:
        raise BadRoute(BAD_ROUTE[status])
    if status != "OK":
        raise ValueError("알 수 없는 카카오 경로 상태")

    hour = now.astimezone(SEOUL).hour
    night = hour >= 23 or hour < 5
    url = trusted_url(data.get("properties", {}).get("landingURL"))
    routes = []
    by_kind = {"BUS": 0, "SUBWAY": 0}
    for route in sorted(data["routes"], key=lambda x: x["properties"]["totalTime"]):
        steps = [_step(s, night) for s in route["steps"]]
        if None in steps:
            continue
        rides = [s for s in steps if s["type"] in by_kind]
        ride_types = {s["type"] for s in rides}
        kind = rides[0]["type"] if len(ride_types) == 1 else "MIXED"
        if len(routes) >= 3 and by_kind.get(kind, 3) >= 3:
            continue
        if kind in by_kind:
            by_kind[kind] += 1
        first = rides[0] if rides else None
        p = route["properties"]
        fare = p.get("fare") or {}
        routes.append({"kind": kind, "minutes": ceil(p["totalTime"] / 60), "transfers": p["transfers"],
                       "fare": {k: fare[k] for k in ("value", "min", "max") if k in fare},
                       "first": {"stop": first["from"], "vehicles": first["vehicles"]} if first else None,
                       "steps": steps, "url": url})
        if len(routes) >= 3 and all(count >= 3 for count in by_kind.values()):
            break
    return {"routes": routes, "message": None if routes else NO_ROUTE["NO_RESULTS"]}
