"""읽기 로직(selectors): 거르기, AI 판단, 상세 꺼내기.

main.py 의 주소는 여기 함수만 부른다. 이름은 <대상>_<동작> (HackSoft Django Styleguide).
  filter_list()                         화면에서 고를 수 있는 항목
  benefit_search(*, profile)            조건 코드로 거른 목록
  benefit_recommend(*, profile)         거른 뒤 AI 판단 (async)
  benefit_get(*, benefit_id)            상세 (없으면 None)

profile: {district, age, sex('M'|'F'|None), income(JA02xx|None), codes[list]}
서비스 dict 는 공공서비스 API 원본 그대로(한글 키)다.
"""
import asyncio
import os
import time

from api import ai, store


class BadProfile(ValueError):
    """화면에서 보낸 조건 코드가 목록에 없음 → 400"""


class AiFailed(RuntimeError):
    """AI 판단이 전부 실패함 → 502"""


DISTRICTS = ["광진구", "송파구", "강동구"]
SEOUL_GU = ["종로구", "중구", "용산구", "성동구", "광진구", "동대문구", "중랑구", "성북구", "강북구",
            "도봉구", "노원구", "은평구", "서대문구", "마포구", "양천구", "강서구", "구로구", "금천구",
            "영등포구", "동작구", "관악구", "서초구", "강남구", "송파구", "강동구"]

# 화면에서 고를 수 있는 사용자 조건 코드
CODE_LABELS = {
    "JA0404": "1인가구", "JA0412": "무주택", "JA0413": "최근 전입", "JA0403": "한부모·조손가정",
    "JA0411": "다자녀가구", "JA0401": "다문화가족",
    "JA0327": "구직 중", "JA0326": "직장인", "JA0320": "대학생·대학원생",
    "JA0301": "예비부모·난임", "JA0302": "임신 중", "JA0303": "출산·입양",
    "JA0328": "장애인", "JA0329": "국가보훈대상자", "JA0330": "질병·질환",
}
INCOME_LABELS = {
    "JA0201": "중위소득 50% 이하", "JA0202": "51~75%", "JA0203": "76~100%",
    "JA0204": "101~200%", "JA0205": "200% 초과",
}

# 그룹 안에 Y가 하나라도 있으면, 사용자 코드와 겹치거나 '해당사항없음'이 Y여야 통과한다.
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


def _group_ok(c, group, mine, none_code=None):
    """코드 그룹 하나를 검사한다. Y가 없거나, '해당사항없음'이 Y거나, 내 코드와 겹치면 통과"""
    on = [k for k in group if c.get(k) == "Y"]
    if not on:
        return True
    if none_code and c.get(none_code) == "Y":
        return True
    return bool(set(on) & mine)


def _cond_ok(c, me):
    """지원조건 코드로 거른다: 나이 범위, 성별, 대상·가구·소득 그룹, 사업자 전용 여부"""
    lo, hi = c.get("JA0110"), c.get("JA0111")
    if lo is not None and me["age"] < lo:
        return False
    if hi is not None and me["age"] > hi:
        return False
    if c.get("JA0101") == "Y" and c.get("JA0102") != "Y" and me.get("sex") != "M":
        return False
    if c.get("JA0102") == "Y" and c.get("JA0101") != "Y" and me.get("sex") != "F":
        return False
    codes = set(me.get("codes") or [])
    if not _group_ok(c, GROUP_TARGET, codes, TARGET_NONE):
        return False
    if not _group_ok(c, GROUP_HOUSE, codes, HOUSE_NONE):
        return False
    if me.get("income") and not _group_ok(c, GROUP_INCOME, {me["income"]}):
        return False
    # 사업자 대상 코드만 있는 서비스는 개인 MVP에서 뺀다
    if any(c.get(k) == "Y" for k in GROUP_BIZ) and not set(GROUP_BIZ) & codes:
        if all(c.get(k) != "Y" for k in GROUP_TARGET + GROUP_HOUSE):
            return False
    return True


def _profile_text(me):
    """AI 프롬프트에 넣을 사용자 정보 글 (코드를 사람이 읽는 이름으로 바꾼다)"""
    sex = {"M": "남성", "F": "여성"}.get(me.get("sex"), "성별 모름")
    income = INCOME_LABELS.get(me.get("income"), "모름")
    codes = [CODE_LABELS.get(c, c) for c in me.get("codes") or []]
    return (f"- 거주지: 서울특별시 {me['district']}\n- 나이: 만 {me['age']}세\n- 성별: {sex}\n"
            f"- 가구 소득(기준 중위소득 대비): {income}\n- 해당 항목: {', '.join(codes) or '없음'}")


def _service_brief(s, limit=500):
    """AI 에 보낼 서비스 요약. 공백을 정리하고 지원대상·선정기준은 limit 자, 지원내용은 150자로 자른다"""
    def cut(t, n):
        t = " ".join((t or "").split())
        return t if len(t) <= n else t[:n] + "…"
    return {"id": s["서비스ID"], "name": s.get("서비스명"),
            "target": cut(s.get("지원대상"), limit), "criteria": cut(s.get("선정기준"), limit),
            "content": cut(s.get("지원내용"), 150)}


def _is_local(s):
    """서울시·자치구와 그 산하 기관(전국 단위 공공기관·중앙부처 제외)"""
    return s.get("소관기관유형") not in ("중앙행정기관", "공공기관")


def _first_filter(me, services, conds):
    """me: {district, age, sex('M'|'F'|None), income(JA02xx|None), codes[list]}"""
    out = []
    for s in services:
        c = conds.get(s["서비스ID"])
        if c and _region_ok(s, me["district"]) and _user_type_ok(s) and _cond_ok(c, me):
            out.append(s)
    # 서울시·자치구 서비스를 먼저, 그다음 조회수 순
    out.sort(key=lambda s: (not _is_local(s), -(s.get("조회수") or 0)))
    return out


# ---- 공개 selectors ----

JUDGE_CHUNK = int(os.environ.get("JUDGE_CHUNK", "20"))
JUDGE_PARALLEL = int(os.environ.get("JUDGE_PARALLEL", "12"))
VERDICT_ORDER = {"해당": 0, "아마 해당": 1, "확인 필요": 2, "해당 안 됨": 3}


def _check(profile: dict) -> None:
    """화면에서 온 조건 코드와 소득 구간이 목록에 있는지 본다. 없으면 BadProfile"""
    unknown = [c for c in profile.get("codes") or [] if c not in CODE_LABELS]
    if unknown:
        raise BadProfile(f"알 수 없는 해당 항목: {', '.join(unknown)}")
    if profile.get("income") and profile["income"] not in INCOME_LABELS:
        raise BadProfile(f"알 수 없는 소득 구간: {profile['income']}")


def _summary(s: dict) -> dict:
    """목록 화면용 서비스 요약 (한글 키 → 영문 키)"""
    return {
        "id": s["서비스ID"],
        "name": s.get("서비스명"),
        "org": s.get("소관기관명"),
        "support_type": s.get("지원유형"),
        "content": s.get("지원내용"),
        "deadline": s.get("신청기한"),
        "is_local": _is_local(s),
    }


def filter_list() -> dict:
    """입력 화면에서 고를 수 있는 구, 해당 항목, 소득 구간"""
    return {"districts": DISTRICTS, "codes": CODE_LABELS, "income": INCOME_LABELS}


def benefit_search(*, profile: dict) -> dict:
    """AI 없이 조건 코드로만 거른 목록과 개수"""
    _check(profile)
    items = [_summary(s) for s in _first_filter(profile, store.services, store.conditions)]
    return {"total": len(items), "local_total": sum(1 for i in items if i["is_local"]), "items": items}


async def benefit_recommend(*, profile: dict) -> dict:
    """조건으로 거른 뒤 AI 가 서비스마다 받을 수 있는지 판단한다.

    거른 서비스를 JUDGE_CHUNK(20)개씩 묶어 ai.judge 를 부르고, 동시에 JUDGE_PARALLEL(12)개까지 돌린다.
    일부 묶음이 실패하면 그 서비스는 '확인 필요'로 두고, 전부 실패하면 AiFailed(→ 502).
    '해당 안 됨'은 items 에서 빼고 판정 순서 → 서울시·자치구 먼저로 정렬한다.

    돌려주는 값: {searched, counts(판정별 개수), items, llm_calls, failed_calls, seconds}
    """
    _check(profile)
    rows = _first_filter(profile, store.services, store.conditions)
    chunks = [rows[i:i + JUDGE_CHUNK] for i in range(0, len(rows), JUDGE_CHUNK)]
    sem = asyncio.Semaphore(JUDGE_PARALLEL)
    text = _profile_text(profile)
    started = time.monotonic()

    async def one(chunk):
        async with sem:
            return await ai.judge(text, [_service_brief(s) for s in chunk])

    outs = await asyncio.gather(*(one(c) for c in chunks), return_exceptions=True)
    verdicts, errors = {}, []
    for out in outs:
        if isinstance(out, Exception):
            errors.append(str(out))
            continue
        for r in out["results"]:
            verdicts[r["id"]] = r
    if chunks and len(errors) == len(chunks):
        raise AiFailed(f"AI 판단에 실패했어요: {errors[0]}")

    items, counts = [], {k: 0 for k in VERDICT_ORDER}
    for s in rows:
        v = verdicts.get(s["서비스ID"]) or {"verdict": "확인 필요", "reason": "판단 결과를 받지 못했어요."}
        counts[v["verdict"]] += 1
        if v["verdict"] != "해당 안 됨":
            items.append({**_summary(s), "verdict": v["verdict"], "reason": v["reason"]})
    items.sort(key=lambda i: (VERDICT_ORDER[i["verdict"]], not i["is_local"]))
    return {"searched": len(rows), "counts": counts, "items": items, "llm_calls": len(chunks),
            "failed_calls": len(errors), "seconds": round(time.monotonic() - started, 1)}


def benefit_get(*, benefit_id: str) -> dict | None:
    """지원금 하나의 상세. 없으면 None"""
    s = store.by_id.get(benefit_id)
    if not s:
        return None
    return {
        **_summary(s),
        "purpose": s.get("서비스목적요약"),
        "target": s.get("지원대상"),
        "criteria": s.get("선정기준"),
        "apply_method": s.get("신청방법"),
        "receive_org": s.get("접수기관"),
        "phone": s.get("전화문의"),
        "url": s.get("상세조회URL"),
    }
