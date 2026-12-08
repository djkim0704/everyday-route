"""지역 표(regions.json, api/scripts/build_regions.py 가 정부24 소관기관코드로 만듦): 시도 → 시군구 드롭다운과
고른 지역 코드 → 그 지역의 이름 · 기관 코드.

고르는 값은 시군구 코드. 시군구 코드가 없는 시도(세종 · 제주)는 시도 코드를 고른다.
지역 하나 = {code, name('서울특별시 광진구'), sido, sigungu(None = 시도 전체), orgs, words}
  orgs: 이 지역 서비스의 소관기관코드 (시군구 · 시도 · 시도 교육청). 산하 기관(지방공기업 · 출연기관)도 이 코드를 쓴다
  words: 서비스 글의 지역 조건(예: '서울시 거주자')을 판정할 때 내 지역으로 보는 말 (judge)
"""
import json
from pathlib import Path

PATH = Path(__file__).resolve().parent / "regions.json"
# 시도 이름 끝 → 줄인 이름 ('서울특별시' → '서울', '충청북도' → '충북'). 긴 것부터 맞춘다
SUFFIXES = ("통합특별시", "특별자치시", "특별자치도", "특별시", "광역시", "도")
# 이름만으로 줄일 수 없는 옛 이름 (통합 전 시도). 서비스 글에는 아직 옛 이름이 나온다
OLD_NAMES = {"전남광주통합특별시": ("전라남도", "전남", "광주광역시", "광주시"), "전북특별자치도": ("전라북도",),
             "강원특별자치도": ("강원도",), "제주특별자치도": ("제주도",)}

_sido: list[dict] = json.loads(PATH.read_text(encoding="utf-8"))["sido"]
_by_code: dict[str, dict] = {}


def _short(name: str) -> str:
    """'서울특별시' → '서울', '충청북도' → '충북', '경기도' → '경기'"""
    base = next((name.removesuffix(s) for s in SUFFIXES if name.endswith(s)), name)
    if name.endswith("도") and len(base) == 3:          # 충청북 · 경상남 · 전라북 → 충북 · 경남 · 전북
        return base[0] + base[2]
    return base


for _s in _sido:
    _words = (_s["name"], _short(_s["name"]), *OLD_NAMES.get(_s["name"], ()))
    _base = {"sido": _s["name"], "orgs": (_s["code"], _s["edu"])}
    if not _s["sigungu"]:
        _by_code[_s["code"]] = {**_base, "code": _s["code"], "name": _s["name"], "sigungu": None, "words": _words}
    for _g in _s["sigungu"]:
        _by_code[_g["code"]] = {**_base, "code": _g["code"], "name": f"{_s['name']} {_g['name']}", "sigungu": _g["name"],
                                "orgs": (_g["code"], *_base["orgs"]), "words": (*_words, _g["name"])}


def get(code: str) -> dict | None:
    """고른 지역 코드 → 지역. 표에 없으면 None"""
    return _by_code.get(code)


def tree() -> list[dict]:
    """드롭다운: [{code, name, sigungu: [{code, name}]}]. sigungu 가 비면 시도 코드를 그대로 고른다"""
    return [{"code": s["code"], "name": s["name"], "sigungu": s["sigungu"]} for s in _sido]
