"""입력 화면에서 고를 수 있는 것(트리)과 화면에서 온 상황 검사, 상황 → 받는 사람별 정보.

입력은 트리: 사는 곳 → 누구를 위한 지원금인지(targets: self · child · parent) → 고른 사람마다 묻는 것 → 우리 집.
profile: {district, targets[list], me{age, sex, work, codes} | None, children[{age | None(태어날 아이), disabled}],
          parents[{age, together, disabled, care}], spouse(bool | None), kids(none|one|many | None, 자녀를 안 골랐을 때),
          pregnancy(키 | None), income(JA02xx | None), codes[우리 집 해당 코드], extra{질문 key: 답 key}}
"""


class BadProfile(ValueError):
    """화면에서 보낸 값이 목록에 없거나 고른 사람의 정보가 빠짐 → 400"""


DISTRICTS = ["광진구", "송파구", "강동구"]

TARGETS = {"self": "나", "child": "자녀", "parent": "부모님"}
WORK = {"student": "학생", "jobseeker": "구직 중", "worker": "직장", "biz": "자영업", "none": "일 안 함"}
SELF_CODES = {"JA0328": "장애", "JA0330": "오래 치료 중인 병", "JA0329": "국가보훈"}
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
DISABLED, CHRONIC = "JA0328", "JA0330"
SINGLE, SINGLE_PARENT, MANY_KIDS, NO_HOUSE = "JA0404", "JA0403", "JA0411", "JA0412"
ORDINAL = ["첫째", "둘째", "셋째", "넷째", "다섯째"]

# 추가 질문: 판단이 끝난 뒤 '아마 해당'·'확인 필요'에서 많이 빠진 정보를 묻는다.
# key 는 profile.extra 의 키, label 은 judge.QUESTION_LABELS 와 같다. income 은 profile.income(소득 구간 코드)에 넣는다.
QUESTIONS = {
    "income": {"label": "소득", "ask": "가구 소득은 기준 중위소득의 몇 % 쯤인가요?", "options": INCOME_LABELS},
    "housing": {"label": "주거 형태", "ask": "지금 사는 집은요?", "options": HOUSING},
    "assets": {"label": "재산", "ask": "가구 재산(집 · 땅 · 예금 · 차 합계)은요?",
               "options": {"a1": "5천만 원 이하", "a2": "5천만 ~ 1억 3천만 원", "a3": "1억 3천만 ~ 3억 원", "a4": "3억 원 넘음"}},
    "residence": {"label": "거주 기간", "ask": "지금 사는 구에 산 지 얼마나 됐나요?",
                  "options": {"r1": "6개월 미만", "r2": "6개월 ~ 1년", "r3": "1 ~ 3년", "r4": "3년 넘음"}},
    "assistance": {"label": "수급·차상위", "ask": "기초생활수급이나 차상위 대상인가요?",
                   "options": {"basic": "기초생활수급", "near": "차상위", "none": "아니요"}},
}
QUESTION_BY_LABEL = {q["label"]: k for k, q in QUESTIONS.items()}
MAX_QUESTIONS = 3
MIN_QUESTION_COUNT = 5   # 이 정보로 갈리는 서비스가 이보다 적으면 묻지 않는다


def check(profile: dict) -> None:
    """고른 값이 목록에 있는지, 고른 받는 사람의 정보가 있는지 본다. 아니면 BadProfile"""
    targets = profile.get("targets") or []
    if not targets or any(t not in TARGETS for t in targets):
        raise BadProfile("누구를 위한 지원금인지 하나 이상 골라 주세요")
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
    for key, table in (("kids", KIDS), ("pregnancy", PREGNANCY), ("income", INCOME_LABELS)):
        if profile.get(key) and profile[key] not in table:
            raise BadProfile(f"알 수 없는 값: {key}={profile[key]}")
    for k, v in (profile.get("extra") or {}).items():
        if k == "income" or k not in QUESTIONS or v not in QUESTIONS[k]["options"]:
            raise BadProfile(f"알 수 없는 추가 답: {k}={v}")


def _kid_count(profile: dict) -> int | None:
    """자녀 수. 자녀를 골랐으면 넣은 아이(태어날 아이 빼고) 수, 아니면 우리 집 답, 모르면 None"""
    if "child" in (profile.get("targets") or []):
        return sum(1 for c in profile.get("children") or [] if c.get("age") is not None)
    return {"none": 0, "one": 1, "many": 2}.get(profile.get("kids"))


def house_codes(profile: dict) -> set[str]:
    """우리 집 코드: 고른 것 + 계산한 것 (1인가구 · 한부모 · 다자녀 · 무주택 · 임신·출산)"""
    codes = set(profile.get("codes") or [])
    kids = _kid_count(profile)
    children = profile.get("children") if "child" in (profile.get("targets") or []) else []
    parent_together = any(p.get("together") for p in profile.get("parents") or [])
    if profile.get("spouse") is False and kids == 0 and not parent_together:
        codes.add(SINGLE)
    if profile.get("spouse") is False and kids:
        codes.add(SINGLE_PARENT)
    if kids and kids >= 2:
        codes.add(MANY_KIDS)
    housing = (profile.get("extra") or {}).get("housing")
    if housing and housing != "own":
        codes.add(NO_HOUSE)
    if profile.get("pregnancy") in PREGNANCY_CODES:
        codes.add(PREGNANCY_CODES[profile["pregnancy"]])
    if any(c.get("age") is None for c in children or []):
        codes.add(PREGNANCY_CODES["pregnant"])
    if any(c.get("age") == 0 for c in children or []):
        codes.add(PREGNANCY_CODES["birth"])
    return codes


def _age_text(age) -> str:
    return "태어날 아이" if age is None else f"만 {age}세"


def people(profile: dict) -> dict[str, list[dict]]:
    """받는 사람별 정보. {self: [사람], child: [...], parent: [...]} (고른 사람만)
    사람: {role, label, age(None = 모름 · 태어날 아이), sex, work, codes(set)}"""
    targets = profile.get("targets") or []
    out = {t: [] for t in TARGETS}
    me = profile.get("me")
    if "self" in targets and me:
        codes = set(me.get("codes") or [])
        if me.get("work") in WORK_CODES:
            codes.add(WORK_CODES[me["work"]])
        out["self"].append({"role": "self", "label": f"나 · {_age_text(me['age'])}", "age": me["age"],
                            "sex": me.get("sex"), "work": me.get("work"), "codes": codes})
    if "child" in targets:
        for i, c in enumerate(profile.get("children") or []):
            name = "태어날 아이" if c.get("age") is None else f"{ORDINAL[i] if i < len(ORDINAL) else f'{i + 1}번째'} · 만 {c['age']}세"
            out["child"].append({"role": "child", "label": name, "age": c.get("age"), "sex": None, "work": None,
                                 "codes": {DISABLED} if c.get("disabled") else set()})
    if "parent" in targets:
        many = len(profile.get("parents") or []) > 1
        for i, p in enumerate(profile.get("parents") or []):
            codes = ({DISABLED} if p.get("disabled") else set()) | ({CHRONIC} if p.get("care") else set())
            out["parent"].append({"role": "parent", "label": f"부모님{f' {i + 1}' if many else ''} · 만 {p['age']}세",
                                  "age": p["age"], "sex": None, "work": None, "codes": codes})
    return out


def filter_list() -> dict:
    """입력 화면에서 고를 수 있는 것 (트리 순서대로)"""
    return {"districts": DISTRICTS, "targets": TARGETS, "work": WORK, "self_codes": SELF_CODES, "kids": KIDS,
            "pregnancy": PREGNANCY, "house_codes": HOUSE_CODES, "income": INCOME_LABELS, "housing": HOUSING,
            "questions": {k: {"label": q["label"], "options": q["options"]} for k, q in QUESTIONS.items()}}
