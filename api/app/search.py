"""1차 거르기: 지역 · 사용자구분 · 지원조건 코드로 내 상황에 안 맞는 서비스를 뺀다 (AI 없음).
모르는 정보(답하지 않은 것)로는 빼지 않는다: 코드 그룹은 아는 코드로만 '아님'을 판단한다.

서비스 dict 는 공공서비스 API 원본 그대로(한글 키)다.
"""
from api.app.options import INCOME_LABELS, house_codes, people

SEOUL_GU = ["종로구", "중구", "용산구", "성동구", "광진구", "동대문구", "중랑구", "성북구", "강북구",
            "도봉구", "노원구", "은평구", "서대문구", "마포구", "양천구", "강서구", "구로구", "금천구",
            "영등포구", "동작구", "관악구", "서초구", "강남구", "송파구", "강동구"]

# 그룹 안에 Y가 하나라도 있으면, 사용자 코드와 겹치거나 '해당사항없음'이 Y거나 모르는 코드가 있어야 통과한다.
GROUP_TARGET = ["JA0301", "JA0302", "JA0303", "JA0313", "JA0314", "JA0315", "JA0316",
                "JA0317", "JA0318", "JA0319", "JA0320", "JA0326", "JA0327",
                "JA0328", "JA0329", "JA0330"]
TARGET_NONE = "JA0322"
GROUP_HOUSE = ["JA0401", "JA0402", "JA0403", "JA0404", "JA0411", "JA0412", "JA0413", "JA0414"]
HOUSE_NONE = "JA0410"
GROUP_INCOME = list(INCOME_LABELS)
GROUP_BIZ = ["JA1101", "JA1102", "JA1103", "JA1201", "JA1202", "JA1299",
             "JA2101", "JA2102", "JA2103", "JA2201", "JA2202", "JA2203", "JA2299"]


def _region_ok(s, district):
    """지역으로 거른다: 중앙부처·전국 공공기관, 서울시, 내 구, 다른 구 것이 아닌 서울 산하 기관만 통과"""
    name = s.get("소관기관명") or ""
    kind = s.get("소관기관유형")
    if kind in ("중앙행정기관", "공공기관"):
        return True
    if name == "서울특별시" or name == f"서울특별시 {district}":
        return True
    if kind in ("지방공기업", "지방출자_출연기관", "교육청") and name.startswith("서울"):
        # 다른 구의 산하 기관(예: 서울특별시노원구시설관리공단)은 뺀다
        other = [g for g in SEOUL_GU if g in name and g != district]
        return not other
    return False


def _user_type_ok(s):
    """사용자구분에 개인 또는 가구가 있는 서비스만 통과 (사업자·단체 전용은 뺀다)"""
    kinds = set((s.get("사용자구분") or "").split("||"))
    return bool(kinds & {"개인", "가구"})


def _group_ok(c, group, mine, known, none_code=None):
    """코드 그룹 하나를 검사한다. Y가 없거나, '해당사항없음'이 Y거나, 내 코드와 겹치거나,
    Y 인 코드 중 내가 해당하는지 모르는 것(known 에 없음)이 있으면 통과"""
    on = [k for k in group if c.get(k) == "Y"]
    if not on:
        return True
    if none_code and c.get(none_code) == "Y":
        return True
    return bool(set(on) & mine) or any(k not in known for k in on)


def _cond_ok(c, me, persons, codes, known):
    """지원조건 코드로 거른다: 나이 범위 · 성별(고른 사람 중 한 명이라도 맞으면, 모르면 통과), 대상·가구·소득 그룹, 사업자 전용 여부.
    나이 코드는 누구 나이인지 적혀 있지 않아서 고른 사람 모두와 비교한다 (자녀 나이 0~6 → 자녀가 맞으면 통과)"""
    lo, hi = c.get("JA0110"), c.get("JA0111")
    ages = [0 if p["age"] is None else p["age"] for p in persons]
    if (lo is not None or hi is not None) and ages:
        if not any((lo is None or a >= lo) and (hi is None or a <= hi) for a in ages):
            return False
    sexes = {p["sex"] for p in persons if p.get("sex")}
    known_sex = bool(persons) and all(p.get("sex") for p in persons)   # 성별을 모르는 사람(자녀 · 부모님 · 답 안 함)이 있으면 거르지 않음
    only_male = c.get("JA0101") == "Y" and c.get("JA0102") != "Y"
    only_female = c.get("JA0102") == "Y" and c.get("JA0101") != "Y"
    if known_sex and ((only_male and "M" not in sexes) or (only_female and "F" not in sexes)):
        return False
    if not _group_ok(c, GROUP_TARGET, codes, known, TARGET_NONE):
        return False
    if not _group_ok(c, GROUP_HOUSE, codes, known, HOUSE_NONE):
        return False
    if me.get("income") and not _group_ok(c, GROUP_INCOME, {me["income"]}, set(GROUP_INCOME)):
        return False
    # 사업자 대상 코드만 있는 서비스는 개인 MVP에서 뺀다
    if any(c.get(k) == "Y" for k in GROUP_BIZ) and not set(GROUP_BIZ) & codes:
        if all(c.get(k) != "Y" for k in GROUP_TARGET + GROUP_HOUSE):
            return False
    return True


def is_local(s):
    """서울시·자치구와 그 산하 기관(전국 단위 공공기관·중앙부처 제외)"""
    return s.get("소관기관유형") not in ("중앙행정기관", "공공기관")


def run(me: dict, services: list[dict], conds: dict) -> list[dict]:
    """조건에 맞는 서비스만 (me = profile), 서울시 · 자치구 것 먼저 그다음 조회수 순"""
    persons = [p for group in people(me).values() for p in group]
    house = house_codes(me)
    codes = house["yes"].union(*(p["codes"] for p in persons))
    known = house["known"].union(*(p["known"] for p in persons))
    out = []
    for s in services:
        c = conds.get(s["서비스ID"])
        if c and _region_ok(s, me["district"]) and _user_type_ok(s) and _cond_ok(c, me, persons, codes, known):
            out.append(s)
    # 서울시·자치구 서비스를 먼저, 그다음 조회수 순
    out.sort(key=lambda s: (not is_local(s), -(s.get("조회수") or 0)))
    return out


def summary(s: dict) -> dict:
    """목록 화면용 서비스 요약 (한글 키 → 영문 키)"""
    return {
        "id": s["서비스ID"],
        "name": s.get("서비스명"),
        "org": s.get("소관기관명"),
        "support_type": s.get("지원유형"),
        "content": s.get("지원내용"),
        "deadline": s.get("신청기한"),
        "is_local": is_local(s),
    }
