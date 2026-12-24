"""서울시 지하철 실시간 도착정보에서 탈 수 있는 방향의 열차를 고른다."""
from collections import OrderedDict
from datetime import datetime
import json
import os
import re
from threading import Lock
from time import monotonic
from urllib.parse import quote
from urllib.request import urlopen

from api.app.transit import SEOUL


# 서울 열린데이터광장 OA-12764 명세 및 실시간도착_역정보(20261102).
LINES = {
    **{str(1000 + n): f"{n}호선" for n in range(1, 10)},
    "1032": "GTX-A", "1061": "중앙선", "1063": "경의중앙선", "1065": "공항철도", "1067": "경춘선",
    "1075": "수인분당선", "1077": "신분당선", "1081": "경강선", "1092": "우이신설선", "1093": "서해선", "1094": "신림선",
}
STATION_NAMES = {
    "응암": "응암순환(상선)", "공릉": "공릉(서울산업대입구)", "천호": "천호(풍납토성)",
    "몽촌토성": "몽촌토성(평화의문)", "남한산성입구": "남한산성입구(성남법원,검찰청)",
    "총신대입구": "총신대입구(이수)", "화랑대": "화랑대(서울여대입구)",
}
TTL = 15
CACHE_MAX = 128
_cache: OrderedDict[tuple[bool, str], tuple[float, list]] = OrderedDict()
_lock = Lock()


class Unavailable(RuntimeError):
    """서울시 응답을 받을 수 없다."""


def _station(name: str) -> str:
    short = re.sub(r"\([^)]*\)", "", name).strip().removesuffix("역").strip()
    return "총신대입구" if short == "이수" else short


def _line(name: str) -> str:
    return re.sub(r"[\s·]", "", name)


def _read(station: str, key: str, end: int) -> list:
    # 키가 HTTP 경로에 들어간다. 요청 URL을 로깅하는 httpx 대신 기본 로깅이 없는 클라이언트를 쓴다.
    url = f"http://swopenAPI.seoul.go.kr/api/subway/{quote(key, safe='')}/json/realtimeStationArrival/0/{end}/{quote(station, safe='')}"
    try:
        with urlopen(url, timeout=4) as response:
            data = json.load(response)
    except (OSError, ValueError):
        raise Unavailable("지하철 도착 정보를 받지 못했어요.") from None
    if isinstance(data, dict):
        info = data.get("errorMessage", data.get("RESULT"))
        if isinstance(info, dict) and info.get("code") == "INFO-200":
            return []
        if isinstance(info, dict) and info.get("code") == "INFO-000":
            rows = data.get("realtimeArrivalList")
            if rows is None:
                return []
            if isinstance(rows, list):
                return rows
    raise Unavailable("지하철 도착 정보를 받지 못했어요.")


def _rows(station: str, key: str) -> list:
    sample = key == "sample"
    cache_key = (sample, station)
    with _lock:
        hit = _cache.get(cache_key)
        if hit and monotonic() - hit[0] < TTL:
            _cache.move_to_end(cache_key)
            return hit[1]
        rows = _read(station, key, 5 if sample else 30)
        _cache[cache_key] = (monotonic(), rows)
        _cache.move_to_end(cache_key)
        if len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)
        return rows


def get(lines: list[str], types: list[str], stops: list[str], now: datetime | None = None) -> list[dict]:
    wanted = {_line(name) for name in lines}
    codes = {code for code, name in LINES.items() if _line(name) in wanted}
    stations = [_station(stop) for stop in stops]
    if not codes or not all(stations):
        return []
    boarding = stations[0]
    query = "신촌(경의중앙선)" if boarding == "신촌" and codes == {"1063"} else STATION_NAMES.get(boarding, boarding)
    key = os.environ.get("SEOUL_SUBWAY_KEY") or "sample"
    if key == "sample" and query != "서울":
        return []
    rows = _rows(query, key)
    now = (now or datetime.now(SEOUL)).astimezone(SEOUL)
    trains = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("subwayId"))
        if code not in codes or row.get("btrainSttus") not in types:
            continue
        direction = re.search(r"\s-\s*(.+?)방면", str(row.get("trainLineNm", "")))
        destination = row.get("bstatnNm")
        if not direction or _station(direction[1]) != stations[1] or not isinstance(destination, str) or not destination.strip():
            continue
        # 경로 중간의 종착역은 걸러도, 이름만으로 다른 지선까지 판별할 수는 없다.
        if _station(destination) in stations[:-1]:
            continue
        try:
            seconds = int(row.get("barvlDt"))
            received = datetime.strptime(row["recptnDt"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=SEOUL)
        except (KeyError, TypeError, ValueError):
            continue
        age = (now - received).total_seconds()
        remaining = int(seconds - age)
        if seconds > 0 and -60 <= age <= 180 and remaining > 0:
            trains.append({"line": LINES[code], "destination": destination.strip(), "seconds": remaining,
                           "last": str(row.get("lstcarAt")) == "1"})
    return sorted(trains, key=lambda train: train["seconds"])
