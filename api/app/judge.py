"""보정표(correct.py)로 만든 조건 줄을 사용자 정보와 맞춰 판정한다. 판정 기준은 전부 이 파일의 코드다.

조건 하나 → yes(충족) · no(불충족) · unknown(모름). 줄끼리는 '그리고', 줄 안에서 mode any 는 '또는', all 은 '그리고'.
최종은 두 가지: 줄 하나라도 no → 해당 안 됨 / 그 밖에는 해당.
  모르는 것은 거르지 않는다 (입력하지 않은 정보 = 전 범위). 대신 해당에 depends 로 남긴다:
  모름인 조건의 종류(소득 · 재산 · …)와 조건으로 못 바꾼 글 줄('그 밖의 조건'). 결과 화면은 depends 로 탭을 나눈다.
  우대 줄은 판정에서 빼고 perks 로만.
받는 사람: 서비스의 for(self · child · parent · household)로 고른 사람마다(candidates) 따로 판정한다.
  사람 조건(나이 · 장애 · 학생 · 고용 · 집단)은 받는 사람, who 가 applicant 면 신청하는 나와 비교하고,
  가구 조건(가구 · 임신·출산 · 소득 · 주거 · 지역)은 우리 집과 비교한다. 입력으로 묻지 않는 것(재산 · 거주 기간 등)은 모름.
judge(ctx, lines) → {"verdict", "reason", "perks": [우대 줄 글], "depends": [종류], "income_max": 소득 상한 | None}
ctx = context(profile, 사람)
"""
from api.app import options, regions

YES, NO, UNKNOWN = "yes", "no", "unknown"
INF = float("inf")

YES_VERDICT, NO_VERDICT = "해당", "해당 안 됨"
# 모름인 조건의 종류 → 결과 화면 탭 이름 (조건 type 이 여기 없으면 other)
DEPENDS = {"income": "소득", "assets": "재산", "residence": "거주 기간", "housing": "사는 집",
           "assistance": "수급·차상위", "other": "그 밖의 조건"}

# 사용자가 고른 구간 → (아래, 위). 조건 값과 구간이 걸치기만 하면 unknown
INCOME_RANGE = {"JA0201": (0, 50), "JA0202": (51, 75), "JA0203": (76, 100), "JA0204": (101, 200), "JA0205": (201, INF)}
AGE_WORDS = {"youth": (19, 39), "senior": (65, INF), "child": (0, 12)}

# 조건 → 사람 코드 (options.people). 아는 코드(known)면 있으면 yes · 없으면 no, 모르는 코드면 unknown.
# 여러 코드면 하나라도 있으면 yes (농어업인: 농업 · 어업 · 축산업 · 임업)
PERSON_CODES = {"disability.disabled": "JA0328", "student.student": "JA0320", "job.jobseeker": "JA0327",
                "job.worker": "JA0326", "group.veteran": "JA0329", "group.business": "biz", "health.patient": "JA0330",
                "group.farmer": options.FARMER, "group.defector": options.DEFECTOR}
# 조건 → 우리 집 코드 (options.house_codes: 고른 것 + 계산한 것, 아는 것만 yes · no)
HOUSE_CODES = {"household.single": "JA0404", "household.single_parent": "JA0403", "household.many_kids": "JA0411",
               "household.multicultural": "JA0401", "pregnancy.pregnant": "JA0302", "pregnancy.birth": "JA0303",
               "pregnancy.infertile": "JA0301"}
# 입력으로 고를 수 없는 집단 → 늘 no (해당 항목에 없는 상태는 해당하지 않는 것으로 본다)
NOT_EXPRESSIBLE = {"group.soldier", "group.artist", "group.victim", "group.foreigner",
                   "group.homeless", "group.special_worker"}
FOR_LABELS = {"self": "나", "child": "자녀", "parent": "부모님", "household": "가구"}
NOBODY = {"role": None, "label": "", "age": None, "sex": None, "work": None, "codes": set(), "known": set()}   # 신청하는 나를 안 고름 → 모름
# 사는 집(입력 '우리 집')으로 판정: 조건 → ({답: 상태}, 그 밖의 답일 때). 답이 없으면 모름
HOUSING = {"housing.no_house": ({"own": NO, "etc": UNKNOWN}, YES),   # 부모님 집 등: 내 집이 있는지 모름
           "housing.monthly": ({"monthly": YES}, NO),
           "housing.jeonse": ({"jeonse": YES}, NO),
           "housing.rent": ({"monthly": YES, "jeonse": YES, "own": NO}, UNKNOWN)}
ASSISTANCE = {"assistance.basic", "assistance.near"}     # 수급 · 차상위: 묻지 않음 → 모름
NO_ASSISTANCE_INCOME = {"JA0203", "JA0204", "JA0205"}   # 이 소득 구간이면 수급 · 차상위는 no

WORDS = {"youth": "청년", "senior": "어르신", "child": "아동", "disabled": "장애", "single": "1인가구",
         "single_parent": "한부모", "many_kids": "다자녀", "multicultural": "다문화", "pregnant": "임신",
         "birth": "출산", "infertile": "난임", "student": "학생", "jobseeker": "구직", "worker": "재직",
         "veteran": "국가유공자", "soldier": "군인", "artist": "예술인", "victim": "피해자", "defector": "북한이탈주민",
         "foreigner": "외국인", "farmer": "농·어·임업인", "business": "사업자", "homeless": "노숙인",
         "special_worker": "특정 직종", "patient": "질병 · 환자", "no_house": "무주택", "monthly": "월세", "jeonse": "전세", "rent": "임차",
         "basic": "기초생활수급", "near": "차상위", "facility_near": "시설 주변 지역"}


def _won_text(won: int) -> str:
    """130_000_000 → '1억 3,000만 원', 50_000_000 → '5,000만 원'"""
    eok, man = divmod(won // 10_000, 10_000)
    parts = ([f"{eok}억"] if eok else []) + ([f"{man:,}만"] if man else [])
    return " ".join(parts or ["0"]) + " 원"


def describe(c: dict) -> str:
    """조건을 사람이 읽는 짧은 말로: 만 19~39세 · 중위소득 150% 이하 · 1인가구 … (신청인 기준이면 앞에 '신청인')"""
    text = _describe(c)
    return f"신청인 {text}" if c.get("who") == "applicant" else text


def _describe(c: dict) -> str:
    t = c["type"]
    if t == "age" and "value" not in c:
        lo, hi = c.get("min"), c.get("max")
        return f"만 {lo}~{hi}세" if lo is not None and hi is not None else (f"만 {lo}세 이상" if lo is not None else f"만 {hi}세 이하")
    if t == "income":
        return f"중위소득 {c['max']}% 이하"
    if t == "assets":
        return f"재산 {_won_text(c['max_won'])} 이하"
    if t == "residence":
        return f"{c['min_months']}개월 이상 거주"
    if t == "region" and "area" in c:
        return f"{c['area']} 거주"
    return WORDS.get(c.get("value"), c.get("value", t))


def _range_state(lo_hi: tuple, cond_min=None, cond_max=None) -> str:
    """사용자 구간 (lo, hi) 이 조건 [cond_min, cond_max] 안에 다 들면 yes, 다 밖이면 no, 걸치면 unknown"""
    lo, hi = lo_hi
    cmin = cond_min if cond_min is not None else -INF
    cmax = cond_max if cond_max is not None else INF
    if lo >= cmin and hi <= cmax:
        return YES
    if hi < cmin or lo > cmax:
        return NO
    return UNKNOWN


def candidates(profile: dict, for_: str) -> list[dict]:
    """서비스 받는 사람(for) → 판정할 사람들. 고르지 않은 받는 사람이면 빈 목록 (결과에 안 보임).
    가구 대상(주거급여 · 생계급여 …)은 나를 골랐을 때만 나로 본다"""
    groups = options.people(profile)
    return groups["self"] if for_ == "household" else groups.get(for_, [])


def context(profile: dict, person: dict) -> dict:
    """판정에 쓰는 값: 받는 사람(target) · 신청하는 나(applicant) · 우리 집 코드(house) · 구 · 소득 · 사는 집"""
    me = options.people(profile)["self"]
    return {"region": regions.get(profile["region"]), "income": profile.get("income"), "housing": profile.get("housing"),
            "house": options.house_codes(profile), "target": person, "applicant": me[0] if me else NOBODY}


def check(c: dict, me: dict) -> str:
    """조건 하나 → yes | no | unknown. me = context(...)"""
    t, v = c["type"], c.get("value")
    key = f"{t}.{v}"
    person = me["applicant"] if c.get("who") == "applicant" else me["target"]
    if t == "age":
        lo, hi = AGE_WORDS[v] if v else (c.get("min"), c.get("max"))
        if person["age"] is None:
            return UNKNOWN
        return _range_state((person["age"], person["age"]), lo, hi)
    if t == "income":
        return _range_state(INCOME_RANGE[me["income"]], cond_max=c["max"]) if me.get("income") else UNKNOWN
    if t == "region":
        if v == "facility_near":            # 발전소 · 공항 등 시설 주변 지역: 동네까지는 모름
            return UNKNOWN
        area = c.get("area", "")             # 내 지역 이름(시도 · 줄인 이름 · 옛 이름 · 시군구)이 있으면 yes,
        if any(w in area for w in me["region"]["words"]):   # 다른 지명이면 no, '32개 시·군'처럼 수만 있으면 모름
            return YES
        return UNKNOWN if area[:1].isdigit() else NO
    if key in HOUSE_CODES:
        code = HOUSE_CODES[key]
        return (YES if code in me["house"]["yes"] else NO) if code in me["house"]["known"] else UNKNOWN
    if key == "student.student" and person["age"] is not None and person["age"] < options.ADULT:
        return YES if person["age"] >= 6 else NO     # 재학생: 만 6~17세는 학교에 다니는 것으로, 그 아래는 아님
    if key in PERSON_CODES:
        codes = PERSON_CODES[key] if isinstance(PERSON_CODES[key], tuple) else (PERSON_CODES[key],)
        if any(c in person["codes"] for c in codes):
            return YES
        return NO if all(c in person["known"] for c in codes) else UNKNOWN
    if key in NOT_EXPRESSIBLE:
        return NO
    if key in HOUSING:
        answers, otherwise = HOUSING[key]
        return answers.get(me["housing"], otherwise) if me.get("housing") else UNKNOWN
    if key in ASSISTANCE:
        return NO if me.get("income") in NO_ASSISTANCE_INCOME else UNKNOWN
    return UNKNOWN


def _combine(states: list[str], mode: str) -> str:
    if mode == "any":
        return YES if YES in states else (NO if all(s == NO for s in states) else UNKNOWN)
    return NO if NO in states else (YES if all(s == YES for s in states) else UNKNOWN)


def _kind(c: dict) -> str:
    """모름인 조건의 종류 (DEPENDS 키)"""
    return c["type"] if c["type"] in DEPENDS else "other"


def judge(me: dict, lines: list[dict]) -> dict:
    """서비스 하나 판정 → {verdict, reason, perks, depends, income_max}. 불충족 줄이 없으면 해당"""
    perks, failed, unknown, met, other_lines = [], [], [], [], 0
    for line in lines:
        if line["preferential"]:            # 우대 줄: 판정에서 빼고 표시만
            if line["conds"]:
                perks.append(line["text"])
            continue
        if line.get("open"):                # 누구나 대상인 줄
            continue
        if not line["conds"]:               # 조건으로 못 바꾼 글 줄
            other_lines += 1
            continue
        results = [(c, check(c, me)) for c in line["conds"]]
        state = _combine([st for _, st in results], line["mode"])
        if state == NO:
            failed += [c for c, st in results if st == NO][:1]
        elif state == UNKNOWN:
            unknown += [c for c, st in results if st == UNKNOWN]
        else:
            met += [c for c, st in results if st == YES][:1]
    if failed:
        return {"verdict": NO_VERDICT, "reason": f"{describe(failed[0])} 조건과 맞지 않아요.", "perks": perks,
                "depends": [], "income_max": None}
    depends = list(dict.fromkeys([_kind(c) for c in unknown] + (["other"] if other_lines or not lines else [])))
    incomes = [c["max"] for c in unknown if c["type"] == "income"]
    names = " · ".join(dict.fromkeys(describe(c) for c in met))
    parts = [f"{names} 조건이 맞아요." if names else ("누구나 신청할 수 있어요." if not depends else "")]
    if depends:
        parts.append(f"{' · '.join(DEPENDS[d] for d in depends)} 조건은 입력하지 않았거나 글로만 적혀 있어 빼고 봤어요.")
    return {"verdict": YES_VERDICT, "reason": " ".join(p for p in parts if p), "perks": perks,
            "depends": depends, "income_max": max(incomes) if incomes else None}


def income_fits(income_max: int | None) -> list[str]:
    """소득 상한(중위소득 %) → 그 안에 들 수 있는 소득 구간 코드들 (결과 화면 소득 필터용). 상한이 없으면 전부"""
    if income_max is None:
        return list(INCOME_RANGE)
    return [k for k, (lo, _) in INCOME_RANGE.items() if lo <= income_max]


def explain(me: dict, lines: list[dict]) -> list[dict]:
    """판정 과정 (화면에서 보기용): 줄마다 무엇으로 보고 조건마다 충족/불충족/모름인지.
    [{text, reason(어디서 온 줄인지), kind: 우대|누구나|기타|그리고|또는, state, conds: [{desc, state}]}]"""
    out = []
    for line in lines:
        item = {"text": line.get("text", ""), "reason": line.get("reason", ""), "conds": [], "state": None}
        if line["preferential"]:
            item["kind"] = "우대"
        elif line.get("open"):
            item["kind"], item["state"] = "누구나", YES
        elif not line["conds"]:
            item["kind"], item["state"] = "기타", UNKNOWN
        else:
            item["kind"] = "또는" if line["mode"] == "any" else "그리고"
        for c in line["conds"]:
            item["conds"].append({"desc": describe(c), "state": check(c, me)})
        if item["state"] is None and item["conds"] and item["kind"] != "우대":
            item["state"] = _combine([c["state"] for c in item["conds"]], line["mode"])
        out.append(item)
    return out
