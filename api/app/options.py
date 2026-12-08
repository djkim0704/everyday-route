"""입력 화면에서 고를 수 있는 것(구 · 해당 항목 · 소득 구간 · 추가 질문)과 화면에서 온 상황 검사.

profile: {district, age, sex('M'|'F'|None), income(JA02xx|None), codes[list], extra{질문 key: 답 key}}
"""


class BadProfile(ValueError):
    """화면에서 보낸 조건 코드가 목록에 없음 → 400"""


DISTRICTS = ["광진구", "송파구", "강동구"]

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

# 추가 질문: 판단이 끝난 뒤 '아마 해당'·'확인 필요'에서 많이 빠진 정보를 묻는다.
# key 는 profile.extra 의 키, label 은 judge.QUESTION_LABELS 와 같다. income 은 profile.income(소득 구간 코드)에 넣는다.
QUESTIONS = {
    "income": {"label": "소득", "ask": "가구 소득은 기준 중위소득의 몇 % 쯤인가요?", "options": INCOME_LABELS},
    "housing": {"label": "주거 형태", "ask": "지금 사는 집은요?",
                "options": {"own": "자가", "jeonse": "전세", "monthly": "월세", "etc": "그 밖에 (부모님 집 등)"}},
    "assets": {"label": "재산", "ask": "가구 재산(집 · 땅 · 예금 · 차 합계)은요?",
               "options": {"a1": "5천만 원 이하", "a2": "5천만 ~ 1억 3천만 원", "a3": "1억 3천만 ~ 3억 원", "a4": "3억 원 넘음"}},
    "residence": {"label": "거주 기간", "ask": "지금 사는 구에 산 지 얼마나 됐나요?",
                  "options": {"r1": "6개월 미만", "r2": "6개월 ~ 1년", "r3": "1 ~ 3년", "r4": "3년 넘음"}},
    "work": {"label": "일하는 형태", "ask": "지금 어떻게 일하고 있나요?",
             "options": {"none": "일 안 함", "job": "직장 (4대 보험)", "free": "프리랜서 · 아르바이트", "biz": "자영업"}},
    "health": {"label": "건강·장애", "ask": "건강 상태는요?",
               "options": {"none": "특별히 없음", "disabled": "장애 등록", "chronic": "오래 치료 중인 병"}},
    "assistance": {"label": "수급·차상위", "ask": "기초생활수급이나 차상위 대상인가요?",
                   "options": {"basic": "기초생활수급", "near": "차상위", "none": "아니요"}},
    "family": {"label": "가족 관계", "ask": "가족은요?",
               "options": {"single": "미혼", "married": "기혼 (자녀 없음)", "kids": "자녀 있음", "single_parent": "한부모"}},
}
QUESTION_BY_LABEL = {q["label"]: k for k, q in QUESTIONS.items()}
MAX_QUESTIONS = 3
MIN_QUESTION_COUNT = 5   # 이 정보로 갈리는 서비스가 이보다 적으면 묻지 않는다


def check(profile: dict) -> None:
    """화면에서 온 조건 코드와 소득 구간이 목록에 있는지 본다. 없으면 BadProfile"""
    unknown = [c for c in profile.get("codes") or [] if c not in CODE_LABELS]
    if unknown:
        raise BadProfile(f"알 수 없는 해당 항목: {', '.join(unknown)}")
    if profile.get("income") and profile["income"] not in INCOME_LABELS:
        raise BadProfile(f"알 수 없는 소득 구간: {profile['income']}")
    for k, v in (profile.get("extra") or {}).items():
        if k == "income" or k not in QUESTIONS or v not in QUESTIONS[k]["options"]:
            raise BadProfile(f"알 수 없는 추가 답: {k}={v}")


def filter_list() -> dict:
    """입력 화면에서 고를 수 있는 구, 해당 항목, 소득 구간"""
    return {"districts": DISTRICTS, "codes": CODE_LABELS, "income": INCOME_LABELS,
            "questions": {k: {"label": q["label"], "options": q["options"]} for k, q in QUESTIONS.items()}}
