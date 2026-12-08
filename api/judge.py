"""뽑은 조건(api/extract.py)을 사용자 정보와 맞춰 판정한다. 기준은 api/rules/judge.json 하나.

조건 하나 → yes · no · unknown. 줄(그리고) 안에서 mode any 는 '또는', all 은 '그리고'.
최종: 줄 하나라도 no → 해당 안 됨 / unknown 이 남으면 확인 필요 / 모두 yes → 해당 (룰로 못 바꾼 줄이 남으면 아마 해당).
judge(profile, lines) → {"verdict", "reason", "missing": [질문 label], "perks": [우대 줄 글]}
"""
import json
from functools import lru_cache
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent / "rules" / "judge.json"
YES, NO, UNKNOWN = "yes", "no", "unknown"

# 추가 질문 key → 화면 label (selectors.QUESTIONS 의 label 과 같아야 함)
QUESTION_LABELS = {"income": "소득", "housing": "주거 형태", "assets": "재산", "residence": "거주 기간",
                   "assistance": "수급·차상위"}
WORDS = {"youth": "청년", "senior": "어르신", "child": "아동", "disabled": "장애", "single": "1인가구",
         "single_parent": "한부모", "many_kids": "다자녀", "multicultural": "다문화", "pregnant": "임신",
         "birth": "출산", "infertile": "난임", "student": "학생", "jobseeker": "구직", "worker": "재직",
         "veteran": "국가유공자", "soldier": "군인", "artist": "예술인", "victim": "피해자", "defector": "북한이탈주민",
         "foreigner": "외국인", "farmer": "농·어·임업인", "business": "사업자", "homeless": "노숙인",
         "special_worker": "특정 직종", "no_house": "무주택", "monthly": "월세", "jeonse": "전세", "rent": "임차",
         "basic": "기초생활수급", "near": "차상위", "facility_near": "시설 주변 지역"}


@lru_cache(maxsize=1)
def rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def describe(c: dict) -> str:
    """조건을 사람이 읽는 짧은 말로: 만 19~39세 · 중위소득 150% 이하 · 1인가구 …"""
    t = c["type"]
    if t == "age" and "value" not in c:
        lo, hi = c.get("min"), c.get("max")
        return f"만 {lo}~{hi}세" if lo is not None and hi is not None else (f"만 {lo}세 이상" if lo is not None else f"만 {hi}세 이하")
    if t == "income":
        return f"중위소득 {c['max']}% 이하"
    if t == "assets":
        return f"재산 {c['max_won'] // 10_000:,}만 원 이하"
    if t == "residence":
        return f"{c['min_months']}개월 이상 거주"
    if t == "region" and "area" in c:
        return f"{c['area']} 거주"
    return WORDS.get(c.get("value"), c.get("value", t))


def _range_state(lo_hi: list, cond_min=None, cond_max=None) -> str:
    """사용자 구간 [lo, hi] 이 조건 [cond_min, cond_max] 안에 다 들면 yes, 다 밖이면 no, 걸치면 unknown"""
    lo, hi = lo_hi[0], lo_hi[1] if lo_hi[1] is not None else float("inf")
    cmin = cond_min if cond_min is not None else float("-inf")
    cmax = cond_max if cond_max is not None else float("inf")
    if lo >= cmin and hi <= cmax:
        return YES
    if hi < cmin or lo > cmax:
        return NO
    return UNKNOWN


def _ranged(kind: str, answer: str | None, question: str, **cond) -> tuple[str, str | None]:
    if not answer:
        return UNKNOWN, question
    return _range_state(rules()["ranges"][kind][answer], **cond), None


def check(c: dict, me: dict) -> tuple[str, str | None]:
    """조건 하나 → (yes|no|unknown, 모르면 물어볼 질문 key)"""
    r, t, v = rules(), c["type"], c.get("value")
    extra = me.get("extra") or {}
    key = f"{t}.{v}"
    if t == "age":
        if v:
            lo, hi = r["age_words"][v]
            return _range_state([me["age"], me["age"]], lo, hi), None
        return _range_state([me["age"], me["age"]], c.get("min"), c.get("max")), None
    if t == "income":
        return _ranged("income", me.get("income"), "income", cond_max=c["max"])
    if t == "assets":
        return _ranged("assets", extra.get("assets"), "assets", cond_max=c["max_won"])
    if t == "residence":
        return _ranged("residence", extra.get("residence"), "residence", cond_min=c["min_months"])
    if t == "region":
        if v == "facility_near":
            return r["region"]["facility_near"], None
        area = c.get("area", "")
        if me["district"] in area or any(w in area for w in r["region"]["yes_words"]):
            return YES, None
        return (UNKNOWN if area[:1].isdigit() else NO), None
    if key in r["codes"]:
        return (YES if r["codes"][key] in (me.get("codes") or []) else NO), None
    if key in r["not_expressible"]["values"]:
        return NO, None
    if key in r["extra"]:
        rule = r["extra"][key]
        q = rule["question"]
        answer = extra.get(q)
        if not answer and q == "assistance" and me.get("income") in r["assistance_by_income"]["no"]:
            return NO, None
        if not answer:
            return UNKNOWN, q
        return rule["answers"].get(answer, rule["answers"].get("*", UNKNOWN)), None
    return UNKNOWN, None


def _combine(states: list[str], mode: str) -> str:
    if mode == "any":
        return YES if YES in states else (NO if all(s == NO for s in states) else UNKNOWN)
    return NO if NO in states else (YES if all(s == YES for s in states) else UNKNOWN)


def judge(me: dict, lines: list[dict]) -> dict:
    """서비스 하나 판정 → {verdict, reason, missing, perks}"""
    s = rules()["settings"]
    perks, failed, unknown_q, unknown_other, met, other_lines, any_cond = [], [], [], 0, [], 0, False
    open_lines = 0
    for line in lines:
        if line["preferential"] and s["preferential"] == "ignore":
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
        if line.get("other"):              # 룰로 못 바꾼 대상이 같은 줄에 있음
            if line["mode"] == "any" and state == NO:
                state = UNKNOWN            # 그 대상일 수도 있으니 모름 (질문으로는 못 풂)
            elif line["mode"] == "all" and state == YES:
                other_lines += 1           # 다 맞아도 글로만 적힌 조건이 남음 → 아마 해당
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
        return {"verdict": s["open_only"], "reason": "누구나 신청할 수 있어요.", "missing": [], "perks": perks}
    if not any_cond:
        return {"verdict": s["no_conditions"], "reason": "조건이 글로만 적혀 있어 직접 확인이 필요해요.",
                "missing": [], "perks": perks}
    names = " · ".join(dict.fromkeys(describe(c) for c in met))
    if other_lines:
        return {"verdict": s["only_other_left"], "reason": f"{names} 조건은 맞아요. 글로만 적힌 조건이 더 있어요.",
                "missing": [], "perks": perks}
    return {"verdict": "해당", "reason": f"{names} 조건이 맞아요.", "missing": [], "perks": perks}
