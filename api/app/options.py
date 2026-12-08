"""입력 화면에서 고를 수 있는 것(트리)과 화면에서 온 상황 검사, 상황 → 받는 사람별 정보.

입력은 트리: 사는 곳 → 누구를 위한 지원금인지(targets: self · child · parent 중 하나) → 그 사람 정보 → 우리 집.
필수: 사는 곳 · 받는 사람 · 그 사람 나이. 나머지는 선택이고, 답하지 않은 것은 '모름'이다.
코드마다 '있음(yes)'과 '아는지(known)'를 같이 들고 다닌다: known 에 없는 코드는 모름이고, 모름은 거르지 않는다
(1차 거르기 · 판정 모두 통과, 결과에서 그 정보별 탭으로). 코드는 세 가지로 정한다:
  계산    입력으로 알 수 있는 것: 초 · 중 · 고등학생(만 나이), 임산부(나가 남성이고 배우자 없음 → 아님), 1인가구 등
  묻지 않으면 아님   특수 대상(농어업인 · 북한이탈주민 등, UNASKED_NO): '나'는 해당하면 칸에서 고르고, 자녀 · 부모님은 아님
  모름    선택 입력을 비운 것: 사는 집 → 무주택, 임신 · 출산, 하는 일, 배우자 · 자녀 수 → 1인가구 · 한부모 · 다자녀
profile: {region(지역 코드, regions.py), targets[하나], me{age, sex, work, codes} | None, children[{age | None(태어날 아이), disabled}],
          parents[{age, together, disabled}], spouse(bool | None), kids(none|one|many | None, 자녀를 안 골랐을 때),
          pregnancy(키 | None), income(JA02xx | None), housing(키 | None), codes[우리 집 해당 코드]}
"""


from api.app import regions


class BadProfile(ValueError):
    """화면에서 보낸 값이 목록에 없거나 고른 사람의 정보가 빠짐 → 400"""


TARGETS = {"self": "나", "child": "자녀", "parent": "부모님"}
WORK = {"student": "학생", "jobseeker": "구직 중", "worker": "직장", "biz": "자영업", "none": "일 안 함"}
SELF_CODES = {"JA0328": "장애", "JA0330": "오래 치료 중인 병", "JA0329": "국가보훈",
              "JA0313": "농업인", "JA0314": "어업인", "JA0315": "축산업인", "JA0316": "임업인", "JA0402": "북한이탈주민"}
KIDS = {"none": "없음", "one": "1명", "many": "2명 이상"}
PREGNANCY = {"pregnant": "임신 중", "infertile": "난임 · 임신 준비", "birth": "1년 안에 출산 · 입양", "none": "해당 없음"}
HOUSE_CODES = {"JA0401": "다문화가족", "JA0413": "최근 전입"}
INCOME_LABELS = {
    "JA0201": "중위소득 50% 이하", "JA0202": "51~75%", "JA0203": "76~100%",
    "JA0204": "101~200%", "JA0205": "200% 초과",
}
HOUSING = {"own": "자가", "jeonse": "전세", "monthly": "월세", "etc": "그 밖에 (부모님 집 등)"}

# 고른 답 → 지원조건 코드 (1차 거르기 search · 판정 judge 가 쓴다). biz 는 코드가 없어 판정용 표시만
WORK_CODES = {"student": "JA0320", "jobseeker": "JA0327", "worker": "JA0326", "biz": "biz"}
PREGNANCY_CODES = {"pregnant": "JA0302", "infertile": "JA0301", "birth": "JA0303"}
DISABLED = "JA0328"
FARMER, DEFECTOR = ("JA0313", "JA0314", "JA0315", "JA0316"), "JA0402"
UNASKED_NO = {*FARMER, DEFECTOR, "JA0414"}   # 묻지 않으면 아님 (JA0414 는 병역명문가 하나뿐이라 칸도 안 둠)
SCHOOL = {"JA0317": (6, 12), "JA0318": (12, 15), "JA0319": (15, 18)}   # 초 · 중 · 고등학생: 만 나이로 계산 (경계는 둘 다)
SINGLE, SINGLE_PARENT, MANY_KIDS, NO_HOUSE = "JA0404", "JA0403", "JA0411", "JA0412"
ORDINAL = ["첫째", "둘째", "셋째", "넷째", "다섯째"]


def check(profile: dict) -> None:
    """고른 값이 목록에 있는지, 고른 받는 사람의 정보가 있는지 본다. 아니면 BadProfile"""
    if not regions.get(profile.get("region") or ""):
        raise BadProfile("사는 곳(시도 · 시군구)을 골라 주세요")
    targets = profile.get("targets") or []
    if len(targets) != 1 or targets[0] not in TARGETS:
        raise BadProfile("누구를 위한 지원금인지 하나만 골라 주세요")
    me = profile.get("me")
    if "self" in targets and not me:
        raise BadProfile("'나'를 골랐으면 내 나이를 알려 주세요")
    if "child" in targets and not profile.get("children"):
        raise BadProfile("'자녀'를 골랐으면 자녀를 한 명 이상 넣어 주세요")
    if "parent" in targets and not profile.get("parents"):
        raise BadProfile("'부모님'을 골랐으면 부모님을 한 분 이상 넣어 주세요")
    if me:
        if me.get("work") and me["work"] not in WORK:
            raise BadProfile(f"알 수 없는 하는 일: {me['work']}")
        unknown = [c for c in me.get("codes") or [] if c not in SELF_CODES]
        if unknown:
            raise BadProfile(f"알 수 없는 해당 항목: {', '.join(unknown)}")
    unknown = [c for c in profile.get("codes") or [] if c not in HOUSE_CODES]
    if unknown:
        raise BadProfile(f"알 수 없는 해당 항목: {', '.join(unknown)}")
    for key, table in (("kids", KIDS), ("pregnancy", PREGNANCY), ("income", INCOME_LABELS), ("housing", HOUSING)):
        if profile.get(key) and profile[key] not in table:
            raise BadProfile(f"알 수 없는 값: {key}={profile[key]}")


def _kid_count(profile: dict) -> int | None:
    """자녀 수. 자녀를 골랐으면 넣은 아이(태어날 아이 빼고) 수, 아니면 우리 집 답, 모르면 None"""
    if "child" in (profile.get("targets") or []):
        return sum(1 for c in profile.get("children") or [] if c.get("age") is not None)
    return {"none": 0, "one": 1, "many": 2}.get(profile.get("kids"))


def house_codes(profile: dict) -> dict[str, set[str]]:
    """우리 집 코드 {yes: 해당하는 것, known: 해당 여부를 아는 것}. 고른 것 + 계산한 것
    (1인가구 · 한부모 · 다자녀 · 무주택 · 임신·출산). 배우자 · 자녀 수 · 집 · 임신을 답하지 않았으면 그 코드는 모름"""
    yes = set(profile.get("codes") or [])
    known = set(HOUSE_CODES)                       # 체크 칸: 안 골랐으면 아님
    kids = _kid_count(profile)
    spouse = profile.get("spouse")
    children = profile.get("children") if "child" in (profile.get("targets") or []) else []
    parent_together = any(p.get("together") for p in profile.get("parents") or [])
    if spouse is not None and kids is not None:
        known |= {SINGLE, SINGLE_PARENT}
        if spouse is False and kids == 0 and not parent_together:
            yes.add(SINGLE)
        if spouse is False and kids:
            yes.add(SINGLE_PARENT)
    if kids is not None:
        known.add(MANY_KIDS)
        if kids >= 2:
            yes.add(MANY_KIDS)
    if profile.get("housing") and profile["housing"] != "etc":   # 그 밖에(부모님 집 등): 무주택인지 모름
        known.add(NO_HOUSE)
        if profile["housing"] != "own":
            yes.add(NO_HOUSE)
    me = profile.get("me") or {}
    if not profile.get("pregnancy") and me.get("sex") == "M" and spouse is False:   # 집에 임신할 사람이 없음
        known.add(PREGNANCY_CODES["pregnant"])
    if profile.get("pregnancy"):
        known |= set(PREGNANCY_CODES.values())
        if profile["pregnancy"] in PREGNANCY_CODES:
            yes.add(PREGNANCY_CODES[profile["pregnancy"]])
    if any(c.get("age") is None for c in children or []):
        known.add(PREGNANCY_CODES["pregnant"])
        yes.add(PREGNANCY_CODES["pregnant"])
    if any(c.get("age") == 0 for c in children or []):
        known.add(PREGNANCY_CODES["birth"])
        yes.add(PREGNANCY_CODES["birth"])
    return {"yes": yes, "known": known}


def _age_codes(age: int | None) -> tuple[set[str], set[str]]:
    """만 나이 → (해당하는 학교 코드, 아는 코드). 나이를 모르면(태어날 아이) 둘 다 빈 것"""
    if age is None:
        return set(), set()
    return {k for k, (lo, hi) in SCHOOL.items() if lo <= age <= hi}, set(SCHOOL)


def _age_text(age) -> str:
    return "태어날 아이" if age is None else f"만 {age}세"


def people(profile: dict) -> dict[str, list[dict]]:
    """받는 사람별 정보. {self: [사람], child: [...], parent: [...]} (고른 사람만)
    사람: {role, label, age(None = 모름 · 태어날 아이), sex, work, codes(해당하는 코드), known(해당 여부를 아는 코드)}"""
    targets = profile.get("targets") or []
    out = {t: [] for t in TARGETS}
    me = profile.get("me")
    if "self" in targets and me:
        school, school_known = _age_codes(me["age"])
        codes = set(me.get("codes") or []) | school
        known = set(SELF_CODES) | UNASKED_NO | school_known            # 체크 칸: 안 골랐으면 아님
        if me.get("work"):                                             # 하는 일을 답했을 때만 일 · 학생 코드를 안다
            known |= set(WORK_CODES.values())
            if me["work"] in WORK_CODES:
                codes.add(WORK_CODES[me["work"]])
        out["self"].append({"role": "self", "label": f"나 · {_age_text(me['age'])}", "age": me["age"],
                            "sex": me.get("sex"), "work": me.get("work"), "codes": codes, "known": known})
    if "child" in targets:
        for i, c in enumerate(profile.get("children") or []):
            name = "태어날 아이" if c.get("age") is None else f"{ORDINAL[i] if i < len(ORDINAL) else f'{i + 1}번째'} · 만 {c['age']}세"
            school, school_known = _age_codes(c.get("age"))
            out["child"].append({"role": "child", "label": name, "age": c.get("age"), "sex": None, "work": None,
                                 "codes": ({DISABLED} if c.get("disabled") else set()) | school,
                                 "known": {DISABLED} | UNASKED_NO | school_known})
    if "parent" in targets:
        many = len(profile.get("parents") or []) > 1
        for i, p in enumerate(profile.get("parents") or []):
            codes = {DISABLED} if p.get("disabled") else set()   # 부모님은 장애만 묻는다 (질병 · 장기요양은 모름)
            out["parent"].append({"role": "parent", "label": f"부모님{f' {i + 1}' if many else ''} · 만 {p['age']}세",
                                  "age": p["age"], "sex": None, "work": None, "codes": codes,
                                  "known": {DISABLED} | UNASKED_NO | set(SCHOOL)})
    return out


def filter_list() -> dict:
    """입력 화면에서 고를 수 있는 것 (트리 순서대로)"""
    return {"regions": regions.tree(), "targets": TARGETS, "work": WORK, "self_codes": SELF_CODES, "kids": KIDS,
            "pregnancy": PREGNANCY, "house_codes": HOUSE_CODES, "income": INCOME_LABELS, "housing": HOUSING}
