"""지원금을 신청하러 가는 곳(주민센터 · 구청 · 보건소 · 고용센터 · 건보/연금 지사)을 모아
data/raw/places/places.json 으로 저장한다. build_db.py 가 이 파일로 places 표를 채운다.

- 주민센터: 공공데이터포털 각 구 "동주민센터 현황" (좌표 포함)
- 고용센터 · 건보지사 · 연금지사: 공공데이터포털 현황 파일 (주소만) → OpenStreetMap 으로 좌표
- 구청 · 보건소: OpenStreetMap 에서 이름으로 찾음
- 카카오 로컬 결과는 저장이 허용되지 않아 쓰지 않는다.
- OpenStreetMap 좌표는 data/raw/places/geocode.json 에 남겨 두고 다시 부르지 않는다 (© OpenStreetMap contributors, ODbL).

사용: python api/scripts/fetch_places.py   (프로젝트 폴더에서)
     python api/scripts/fetch_places.py --refresh   (공공데이터 파일을 다시 받기)
"""
import csv
import http.cookiejar
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "raw" / "places"
GEOCODE_CACHE = OUT / "geocode.json"
DISTRICTS = ["광진구", "송파구", "강동구"]
UA = "subsidy-finder/0.1 (local MVP)"

# 공공데이터포털 파일 (data.go.kr/data/{id}/fileData.do), 모두 이용허락범위 제한 없음
DATASETS = {
    "광진구_동주민센터": "15116566",
    "강동구_동주민센터": "15116920",
    "송파구_동주민센터": "15116616",
    "고용복지플러스센터": "15066368",
    "건보_지사": "15142232",
    "연금_지사": "15010814",
}


# ---------- 받기 ----------

def _opener():
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", "Mozilla/5.0")]
    return op


def download(name, pid, op):
    """공공데이터포털 화면의 '다운로드' 버튼과 같은 순서로 받는다. UTF-8 CSV 로 저장."""
    path = OUT / f"{name}.csv"
    html = op.open(f"https://www.data.go.kr/data/{pid}/fileData.do", timeout=30).read().decode("utf-8", "ignore")
    pk = re.search(r'name="publicDataDetailPk" value="([^"]+)"', html).group(1)
    body = urllib.parse.urlencode({"publicDataDetailPk": pk, "publicDataPk": pid,
                                   "publicDataTyCode": "PR0051", "fileDetailSn": "1"}).encode()
    info = json.loads(op.open("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do", body, timeout=30).read())
    if not info.get("status"):
        raise RuntimeError(f"{name}: 다운로드 거절 {info.get('error')}")
    raw = op.open("https://www.data.go.kr/cmm/cmm/fileDownload.do?"
                  + urllib.parse.urlencode({"atchFileId": info["atchFileId"], "fileDetailSn": info["fileDetailSn"]}),
                  timeout=60).read()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise RuntimeError(f"{name}: 글자 인코딩을 알 수 없음")
    path.write_text(text, encoding="utf-8")
    print(f"  받음 {name} ({pid}) {len(text.splitlines()) - 1}줄")


def rows(name):
    with open(OUT / f"{name}.csv", encoding="utf-8") as f:
        return [{k.strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


# ---------- OpenStreetMap 좌표 ----------

_cache = json.loads(GEOCODE_CACHE.read_text(encoding="utf-8")) if GEOCODE_CACHE.exists() else {}


def osm(query):
    """Nominatim 검색 결과 첫 줄 (1초에 1번 규칙을 지킨다). 결과는 geocode.json 에 남긴다."""
    if query not in _cache:
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": query, "format": "jsonv2", "limit": 3, "countrycodes": "kr", "addressdetails": 1})
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
            _cache[query] = json.load(r)
        time.sleep(1.1)
    return _cache[query]


def clean_address(addr):
    """'서울 송파구 중대로 135 IT벤처타워, 3~5층' → '서울특별시 송파구 중대로 135' (건물명·층 빼기)"""
    a = re.sub(r"\(.*?\)", "", addr)
    a = re.sub(r"^서울시?\s", "서울특별시 ", a.strip())
    a = re.sub(r"(로|길)\s+(\d+[가-힣]*길)", r"\1\2", a)   # '올림픽로 35다길' → '올림픽로35다길'
    m = re.match(r"(서울특별시\s+\S+구\s+\S+?(?:로|길)(?:\s*\d+[가-힣]*길)?\s*\d+(?:-\d+)?)", a)
    return re.sub(r"\s+", " ", m.group(1) if m else a.split(",")[0]).strip()


def by_address(addr):
    """주소로 좌표 찾기. 번지까지 맞으면 building, 도로까지만 맞으면 street."""
    q = clean_address(addr)
    res = osm(q)
    if not res:
        raise RuntimeError(f"OpenStreetMap 에서 못 찾음: {q}")
    r = res[0]
    accuracy = "building" if r.get("address", {}).get("house_number") else "street"
    return float(r["lat"]), float(r["lon"]), accuracy


def by_name(name, district):
    """이름으로 찾기. 관공서·병원 같은 건물만 받는다 (정류장·역은 버림)."""
    for r in osm(f"{name}, 서울특별시 {district}"):
        if r["category"] in ("office", "amenity", "building") and r["type"] not in ("bus_station",):
            a = r.get("address", {})
            road = " ".join(x for x in [a.get("road"), a.get("house_number")] if x)
            return {"lat": float(r["lat"]), "lng": float(r["lon"]),
                    "address": f"서울특별시 {district} {road}".strip(),
                    "accuracy": "building"}   # 이름이 맞는 건물 자체를 찾음 (번지가 OSM 에 없어도)
    return None


# ---------- 모으기 ----------

def dong_centers():
    out = []
    for r in rows("광진구_동주민센터"):
        out.append({"kind": "주민센터", "district": "광진구", "dong": r["행정동"], "name": f"{r['행정동']} 주민센터",
                    "address": r["소재지"], "phone": r["대표전화"], "lat": float(r["위도"]), "lng": float(r["경도"])})
    for r in rows("강동구_동주민센터"):
        dong = r["시설명"].replace("주민센터", "").strip()
        out.append({"kind": "주민센터", "district": "강동구", "dong": dong, "name": f"{dong} 주민센터",
                    "address": r["소재지도로명주소"], "phone": r["전화번호"], "lat": float(r["위도"]), "lng": float(r["경도"])})
    for r in rows("송파구_동주민센터"):
        lat, lng = float(r["위도"]), float(r["경도"])
        if lat > lng:   # 원본 파일은 위도·경도 칸이 뒤바뀌어 있다
            lat, lng = lng, lat
        dong = r["주민센터명"].strip()
        out.append({"kind": "주민센터", "district": "송파구", "dong": dong, "name": f"{dong} 주민센터",
                    "address": r["소재지"], "phone": None, "lat": lat, "lng": lng})
    for p in out:
        p.update(area=p["dong"], accuracy="building", source=f"공공데이터포털 {p['district']}_동주민센터 현황")
    return out


def gu_offices():
    out = []
    for d in DISTRICTS:
        for kind, name in [("구청", f"{d}청"), ("보건소", f"{d}보건소")]:
            hit = by_name(name, d)
            if hit is None and kind == "구청":
                # 이름으로 찾으면 정류장·역만 나오는 경우 (예: 강동구청) → 구청 주소로
                addr = {"광진구": "서울특별시 광진구 아차산로 400", "송파구": "서울특별시 송파구 올림픽로 326",
                        "강동구": "서울특별시 강동구 성내로 25"}[d]
                lat, lng, acc = by_address(addr)
                hit = {"lat": lat, "lng": lng, "address": addr, "accuracy": acc}
            if hit is None:
                raise RuntimeError(f"OpenStreetMap 에서 못 찾음: {name}")
            out.append({"kind": kind, "district": d, "dong": None, "name": name, "phone": None, "area": d,
                        "source": "OpenStreetMap", **hit})
    return out


def district_of(addr):
    m = re.search(r"서울\S*\s+(\S+구)", addr)
    return m.group(1) if m else ""


def branch_offices():
    out = []
    covers = lambda area: any(d in area for d in DISTRICTS) and "서울" in area  # noqa: E731
    for r in rows("고용복지플러스센터"):
        if covers(r["관할구역"]):
            out.append({"kind": "고용센터", "name": r["센터명"], "address": r["소재지"], "phone": r["대표전화"],
                        "area": r["관할구역"].replace("서울특별시 ", ""), "source": "공공데이터포털 고용노동부_고용복지플러스센터 현황"})
    for r in rows("건보_지사"):
        if covers(r["지사 관할구역"]):
            out.append({"kind": "건보지사", "name": r["기관명"], "address": r["주소"], "phone": r["전화번호"],
                        "area": r["지사 관할구역"].replace("서울특별시 ", ""), "source": "공공데이터포털 국민건강보험공단_공단 본부 및 지사 현황"})
    for r in rows("연금_지사"):
        name = r["지사(센터)명"]
        if name.endswith("지사") and any(d[:2] in name for d in DISTRICTS):   # 성동광진지사 · 송파지사 · 강동하남지사
            out.append({"kind": "연금지사", "name": f"국민연금공단 {name}", "address": r["주소"], "phone": r["전화번호"],
                        "area": "ㆍ".join(d for d in DISTRICTS if d[:2] in name), "source": "공공데이터포털 국민연금공단_지사 및 상담센터 현황"})
    for p in out:
        p["lat"], p["lng"], p["accuracy"] = by_address(p["address"])
        p["district"], p["dong"] = district_of(clean_address(p["address"])), None
        p["source"] += " + OpenStreetMap 좌표"
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    refresh = "--refresh" in sys.argv
    op = _opener()
    for name, pid in DATASETS.items():
        if refresh or not (OUT / f"{name}.csv").exists():
            download(name, pid, op)
    try:
        places = dong_centers() + gu_offices() + branch_offices()
    finally:   # 중간에 실패해도 이미 찾은 좌표는 남긴다
        GEOCODE_CACHE.write_text(json.dumps(_cache, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "places.json").write_text(json.dumps(places, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{OUT / 'places.json'}: {len(places)}곳")
    for p in places:
        if p["kind"] != "주민센터":
            print(f"  {p['kind']:5s} {p['name']:24s} {p['accuracy']:8s} {p['address']}  ({p['lat']:.5f}, {p['lng']:.5f})")


if __name__ == "__main__":
    main()
