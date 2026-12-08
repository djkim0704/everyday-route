"""LLM 이 뽑은 조건(JSON, data/extract_cache.db)을 사용자 정보와 맞춰 판정한다. 판정 기준은 전부 이 파일의 코드다.

조건 하나 → yes(충족) · no(불충족) · unknown(모름). 줄끼리는 '그리고', 줄 안에서 mode any 는 '또는', all 은 '그리고'.
최종: 줄 하나라도 no → 해당 안 됨 / unknown 이 남으면 확인 필요 / 모두 yes → 해당 (조건으로 못 바꾼 줄이 남으면 아마 해당)
      / 조건 줄 없이 누구나 대상 줄만 → 해당 / 아무것도 못 뽑음 → 확인 필요. 우대 줄은 판정에서 빼고 perks 로만.
받는 사람: 서비스의 for(self · child · parent · household)로 고른 사람마다(candidates) 따로 판정한다.
  사람 조건(나이 · 장애 · 학생 · 고용 · 집단)은 받는 사람, who 가 applicant 면 신청하는 나와 비교하고,
  가구 조건(가구 · 임신·출산 · 소득 · 주거 · 재산 · 거주 · 지역)은 우리 집과 비교한다.
judge(ctx, lines) → {"verdict", "reason", "missing": [질문 label], "perks": [우대 줄 글]}   ctx = context(profile, 사람)
"""
from api.app import options

YES, NO, UNKNOWN = "yes", "no", "unknown"
INF = float("inf")

# 최종 판정 (경우별)
NO_CONDITIONS = "확인 필요"      # 줄을 하나도 못 뽑음
OPEN_ONLY = "해당"               # 누구나 대상 줄만 있음
ONLY_OTHER_LEFT = "아마 해당"    # 뽑은 조건은 다 맞는데 조건으로 못 바꾼 줄이 남음

# 사용자가 고른 구간 → (아래, 위). 조건 값과 구간이 걸치기만 하면 unknown
INCOME_RANGE = {"JA0201": (0, 50), "JA0202": (51, 75), "JA0203": (76, 100), "JA0204": (101, 200), "JA0205": (201, INF)}
ASSETS_RANGE = {"a1": (0, 50_000_000), "a2": (50_000_001, 130_000_000), "a3": (130_000_001, 300_000_000),
                "a4": (300_000_001, INF)}
RESIDENCE_RANGE = {"r1": (0, 5), "r2": (6, 12), "r3": (12, 36), "r4": (37, INF)}   # 개월
AGE_WORDS = {"youth": (19, 39), "senior": (65, INF), "child": (0, 12)}

# 조건 → 사람 코드 (options.people). 있으면 yes, 없으면 no. 자녀 · 부모님은 KNOWN_FOR_OTHERS 만 물었으니 나머지는 모름
PERSON_CODES = {"disability.disabled": "JA0328", "student.student": "JA0320", "job.jobseeker": "JA0327",
                "job.worker": "JA0326", "group.veteran": "JA0329", "group.business": "biz"}
KNOWN_FOR_OTHERS = {"disability.disabled"}
# 조건 → 우리 집 코드 (options.house_codes: 고른 것 + 계산한 것)
HOUSE_CODES = {"household.single": "JA0404", "household.single_parent": "JA0403", "household.many_kids": "JA0411",
               "household.multicultural": "JA0401", "pregnancy.pregnant": "JA0302", "pregnancy.birth": "JA0303",
               "pregnancy.infertile": "JA0301"}
# 입력으로 고를 수 없는 집단 → 늘 no (해당 항목에 없는 상태는 해당하지 않는 것으로 본다)
NOT_EXPRESSIBLE = {"group.soldier", "group.artist", "group.victim", "group.defector", "group.foreigner",
                   "group.farmer", "group.homeless", "group.special_worker"}
FOR_LABELS = {"self": "나", "child": "자녀", "parent": "부모님", "household": "가구"}
NOBODY = {"role": None, "label": "", "age": None, "sex": None, "work": None, "codes": set()}   # 신청하는 나를 안 고름 → 모름
# 추가 질문 답으로 판정: 조건 → (질문 key, {답: 상태}, 그 밖의 답일 때). 답이 없으면 unknown + 그 질문
EXTRA = {"housing.no_house": ("housing", {"own": NO}, YES),
         "housing.monthly": ("housing", {"monthly": YES}, NO),
         "housing.jeonse": ("housing", {"jeonse": YES}, NO),
         "housing.rent": ("housing", {"monthly": YES, "jeonse": YES, "own": NO}, UNKNOWN),
         "assistance.basic": ("assistance", {"basic": YES}, NO),
         "assistance.near": ("assistance", {"near": YES}, NO)}
NO_ASSISTANCE_INCOME = {"JA0203", "JA0204", "JA0205"}   # 수급·차상위를 안 물었어도 이 소득 구간이면 no
REGION_YES_WORDS = ("서울",)   # area 에 사용자 구나 이 말이 있으면 yes, 다른 지명이면 no, '32개 시·군'처럼 수만 있으면 unknown

# 추가 질문 key → 화면 label (options.QUESTIONS 의 label 과 같아야 함)
QUESTION_LABELS = {"income": "소득", "housing": "주거 형태", "assets": "재산", "residence": "거주 기간",
                   "assistance": "수급·차상위"}
WORDS = {"youth": "청년", "senior": "어르신", "child": "아동", "disabled": "장애", "single": "1인가구",
         "single_parent": "한부모", "many_kids": "다자녀", "multicultural": "다문화", "pregnant": "임신",
         "birth": "출산", "infertile": "난임", "student": "학생", "jobseeker": "구직", "worker": "재직",
         "veteran": "국가유공자", "soldier": "군인", "artist": "예술인", "victim": "피해자", "defector": "북한이탈주민",
         "foreigner": "외국인", "farmer": "농·어·임업인", "business": "사업자", "homeless": "노숙인",
         "special_worker": "특정 직종", "no_house": "무주택", "monthly": "월세", "jeonse": "전세", "rent": "임차",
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


def _ranged(table: dict, answer: str | None, question: str, **cond) -> tuple[str, str | None]:
    """구간으로 고른 답(소득 · 재산 · 거주 기간) 비교. 답이 없으면 unknown + 그 질문"""
    if not answer:
        return UNKNOWN, question
    return _range_state(table[answer], **cond), None


def candidates(profile: dict, for_: str) -> list[dict]:
    """서비스 받는 사람(for) → 판정할 사람들. 고르지 않은 받는 사람이면 빈 목록 (결과에 안 보임).
    가구 대상(주거급여 · 생계급여 …)은 나를 골랐을 때만 나로 본다"""
    groups = options.people(profile)
    return groups["self"] if for_ == "household" else groups.get(for_, [])


def context(profile: dict, person: dict) -> dict:
    """판정에 쓰는 값: 받는 사람(target) · 신청하는 나(applicant) · 우리 집 코드(house) · 구 · 소득 · 추가 답"""
    me = options.people(profile)["self"]
    return {"district": profile["district"], "income": profile.get("income"), "extra": profile.get("extra") or {},
            "house": options.house_codes(profile), "target": person, "applicant": me[0] if me else NOBODY}


def check(c: dict, me: dict) -> tuple[str, str | None]:
    """조건 하나 → (yes|no|unknown, 모르면 물어볼 질문 key). me = context(...)"""
    t, v = c["type"], c.get("value")
    extra = me.get("extra") or {}
    key = f"{t}.{v}"
    person = me["applicant"] if c.get("who") == "applicant" else me["target"]
    if t == "age":
        lo, hi = AGE_WORDS[v] if v else (c.get("min"), c.get("max"))
        if person["age"] is None:
            return UNKNOWN, None
        return _range_state((person["age"], person["age"]), lo, hi), None
    if t == "income":
        return _ranged(INCOME_RANGE, me.get("income"), "income", cond_max=c["max"])
    if t == "assets":
        return _ranged(ASSETS_RANGE, extra.get("assets"), "assets", cond_max=c["max_won"])
    if t == "residence":
        return _ranged(RESIDENCE_RANGE, extra.get("residence"), "residence", cond_min=c["min_months"])
    if t == "region":
        if v == "facility_near":            # 발전소 · 공항 등 시설 주변 지역: 서울 세 구에는 없음
            return NO, None
        area = c.get("area", "")
        if me["district"] in area or any(w in area for w in REGION_YES_WORDS):
            return YES, None
        return (UNKNOWN if area[:1].isdigit() else NO), None
    if key in HOUSE_CODES:
        return (YES if HOUSE_CODES[key] in me["house"] else NO), None
    if key in PERSON_CODES:
        if person["role"] is None or (person["role"] != "self" and key not in KNOWN_FOR_OTHERS):
            return UNKNOWN, None
        return (YES if PERSON_CODES[key] in person["codes"] else NO), None
    if key in NOT_EXPRESSIBLE:
        return NO, None
    if key in EXTRA:
        question, answers, otherwise = EXTRA[key]
        answer = extra.get(question)
        if not answer and question == "assistance" and me.get("income") in NO_ASSISTANCE_INCOME:
            return NO, None
        if not answer:
            return UNKNOWN, question
        return answers.get(answer, otherwise), None
    return UNKNOWN, None


def _combine(states: list[str], mode: str) -> str:
    if mode == "any":
        return YES if YES in states else (NO if all(s == NO for s in states) else UNKNOWN)
    return NO if NO in states else (YES if all(s == YES for s in states) else UNKNOWN)


def judge(me: dict, lines: list[dict]) -> dict:
    """서비스 하나 판정 → {verdict, reason, missing, perks}"""
    perks, failed, unknown_q, unknown_other, met, other_lines, any_cond = [], [], [], 0, [], 0, False
    open_lines = 0
    for line in lines:
        if line["preferential"]:            # 우대 줄: 판정에서 빼고 표시만
            if line["conds"]:
                perks.append(line["text"])
            continue
        if line.get("open"):
            open_lines += 1               # 누구나 대상인 줄
            continue
        if not line["conds"]:
            other_lines += 1
            continue
        any_cond = True
        results = [(c, *check(c, me)) for c in line["conds"]]
        state = _combine([st for _, st, _ in results], line["mode"])
        if state == NO:
            failed += [c for c, st, _ in results if st == NO][:1]
        elif state == UNKNOWN:
            qs = [q for _, st, q in results if st == UNKNOWN and q]
            unknown_q += qs
            unknown_other += 0 if qs else 1
        else:
            met += [c for c, st, _ in results if st == YES][:1]
    missing = list(dict.fromkeys(QUESTION_LABELS[q] for q in unknown_q))
    if failed:
        return {"verdict": "해당 안 됨", "reason": f"{describe(failed[0])} 조건과 맞지 않아요.", "missing": [], "perks": perks}
    if unknown_q or unknown_other:
        reason = (f"{' · '.join(missing)}을(를) 알면 판단할 수 있어요." if missing
                  else "조건 일부가 글로만 적혀 있어 직접 확인이 필요해요.")
        return {"verdict": "확인 필요", "reason": reason, "missing": missing, "perks": perks}
    if not any_cond and open_lines and not other_lines:
        return {"verdict": OPEN_ONLY, "reason": "누구나 신청할 수 있어요.", "missing": [], "perks": perks}
    if not any_cond:
        return {"verdict": NO_CONDITIONS, "reason": "조건이 글로만 적혀 있어 직접 확인이 필요해요.",
                "missing": [], "perks": perks}
    names = " · ".join(dict.fromkeys(describe(c) for c in met))
    if other_lines:
        return {"verdict": ONLY_OTHER_LEFT, "reason": f"{names} 조건은 맞아요. 글로만 적힌 조건이 더 있어요.",
                "missing": [], "perks": perks}
    return {"verdict": "해당", "reason": f"{names} 조건이 맞아요.", "missing": [], "perks": perks}


def explain(me: dict, lines: list[dict]) -> list[dict]:
    """판정 과정 (화면에서 보기용): 줄마다 무엇으로 보고 조건마다 충족/불충족/모름인지.
    [{text, kind: 우대|누구나|기타|그리고|또는, state, conds: [{desc, state, question}]}]"""
    out = []
    for line in lines:
        item = {"text": line.get("text", ""), "conds": [], "state": None}
        if line["preferential"]:
            item["kind"] = "우대"
        elif line.get("open"):
            item["kind"], item["state"] = "누구나", YES
        elif not line["conds"]:
            item["kind"], item["state"] = "기타", UNKNOWN
        else:
            item["kind"] = "또는" if line["mode"] == "any" else "그리고"
        for c in line["conds"]:
            st, q = check(c, me)
            item["conds"].append({"desc": describe(c), "state": st, "question": QUESTION_LABELS.get(q) if q else None})
        if item["state"] is None and item["conds"] and item["kind"] != "우대":
            item["state"] = _combine([c["state"] for c in item["conds"]], line["mode"])
        out.append(item)
    return out
