"""읽기 로직(selectors): 거르기, AI 판단, 상세 꺼내기.

main.py 의 주소는 여기 함수만 부른다. 이름은 <대상>_<동작> (HackSoft Django Styleguide).
  filter_list()                         화면에서 고를 수 있는 항목
  benefit_search(*, profile)            조건 코드로 거른 목록
  ExtractJudging(profile)               거른 뒤 조건 뽑기(저장된 것 + LLM) → 룰 판정 (기본, api/app/jobs.py 가 돌림)
  RuleJudging(profile)                  정규식 뽑기 → 룰 판정 (AI 없음)
  Judging(profile)                      예전 방식: AI 가 바로 판정
  benefit_get(*, benefit_id)            상세 (없으면 None)

profile: {district, age, sex('M'|'F'|None), income(JA02xx|None), codes[list]}
서비스 dict 는 공공서비스 API 원본 그대로(한글 키)다.
"""
import asyncio
import os
import time

from api.app import ai, cache, extract, judge, store


class BadProfile(ValueError):
    """화면에서 보낸 조건 코드가 목록에 없음 → 400"""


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

# 추가 질문: 판단이 끝난 뒤 '아마 해당'·'확인 필요'에서 많이 빠진 정보를 묻는다.
# key 는 profile.extra 의 키, label 은 ai.MISSING 의 이름과 같다. income 은 profile.income(소득 구간 코드)에 넣는다.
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
UNSURE = ("아마 해당", "확인 필요")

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
    extra = "".join(f"\n- {QUESTIONS[k]['label']}: {QUESTIONS[k]['options'][v]}"
                    for k, v in (me.get("extra") or {}).items() if k != "income")
    return (f"- 거주지: 서울특별시 {me['district']}\n- 나이: 만 {me['age']}세\n- 성별: {sex}\n"
            f"- 가구 소득(기준 중위소득 대비): {income}\n- 해당 항목: {', '.join(codes) or '없음'}{extra}")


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

FIRST_CHUNK = int(os.environ.get("JUDGE_FIRST_CHUNK", "5"))
JUDGE_CHUNK = int(os.environ.get("JUDGE_CHUNK", "20"))
JUDGE_PARALLEL = int(os.environ.get("JUDGE_PARALLEL", "12"))
# 조건 뽑기 묶음: 작게 나눠 동시에 돌려서 뽑히는 대로 결과가 차례로 뜨게 한다 (묶음이 크면 한 묶음 출력이 길어 늦게 뜸)
EXTRACT_CHUNK = int(os.environ.get("EXTRACT_CHUNK", "5"))
VERDICT_ORDER = {"해당": 0, "아마 해당": 1, "확인 필요": 2, "해당 안 됨": 3}
NO_RESULT = "판단 결과를 받지 못했어요."   # 실패한 묶음의 서비스에 붙는 이유 (bench 가 비교에서 뺄 때도 씀)


def _check(profile: dict) -> None:
    """화면에서 온 조건 코드와 소득 구간이 목록에 있는지 본다. 없으면 BadProfile"""
    unknown = [c for c in profile.get("codes") or [] if c not in CODE_LABELS]
    if unknown:
        raise BadProfile(f"알 수 없는 해당 항목: {', '.join(unknown)}")
    if profile.get("income") and profile["income"] not in INCOME_LABELS:
        raise BadProfile(f"알 수 없는 소득 구간: {profile['income']}")
    for k, v in (profile.get("extra") or {}).items():
        if k == "income" or k not in QUESTIONS or v not in QUESTIONS[k]["options"]:
            raise BadProfile(f"알 수 없는 추가 답: {k}={v}")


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
    return {"districts": DISTRICTS, "codes": CODE_LABELS, "income": INCOME_LABELS,
            "questions": {k: {"label": q["label"], "options": q["options"]} for k, q in QUESTIONS.items()}}


def benefit_search(*, profile: dict) -> dict:
    """AI 없이 조건 코드로만 거른 목록과 개수"""
    _check(profile)
    items = [_summary(s) for s in _first_filter(profile, store.services, store.conditions)]
    return {"total": len(items), "local_total": sum(1 for i in items if i["is_local"]), "items": items}


def _split(rows: list, first: int, size: int) -> list[list]:
    """앞 first 개를 첫 묶음으로, 나머지는 size 개씩 나눈다 (첫 결과를 빨리 띄우려고 첫 묶음만 작게)"""
    if not rows:
        return []
    head, rest = ([rows[:first]], rows[first:]) if first else ([], rows)
    return head + [rest[i:i + size] for i in range(0, len(rest), size)]


class Judging:
    """AI 판단 한 번. 묶음이 끝날 때마다 결과가 쌓이고 view() 로 지금까지 결과를 본다.

    조건으로 거른 서비스를 첫 묶음 FIRST_CHUNK(5)개, 나머지 JUDGE_CHUNK(20)개씩 나눠
    ai.judge 를 동시에 JUDGE_PARALLEL(12)개까지 앞 묶음부터 돌린다.
    AI 가 답에서 빠뜨린 서비스는 그것만 모아 한 번 더 묻는다 (retries, 끝내 못 받으면 omitted).
    실패한 묶음과 끝내 못 받은 서비스는 '확인 필요'(이유 NO_RESULT)로 두고, 묶음이 전부 실패하면 status 'failed'.
    """

    def __init__(self, profile: dict, *, base: "Judging | None" = None, first: int | None = None,
                 size: int | None = None, parallel: int | None = None, model: str | None = None,
                 effort: str | None = None):
        """base 를 주면(추가 질문에 답한 뒤) base 에서 '해당'·'해당 안 됨'은 그대로 두고 '아마 해당'·'확인 필요'만 다시 판단"""
        _check(profile)
        self.profile = profile
        self.rows = _first_filter(profile, store.services, store.conditions)
        self.verdicts: dict[str, dict] = {}
        self.sources: dict[str, dict] = {}   # 서비스ID → {source: saved|llm|regex, hash, lines} (판정 과정 보기용)
        todo = self.rows
        if base is not None:
            todo = []
            for s in self.rows:
                old = base.verdicts.get(s["서비스ID"])
                if old and old["verdict"] not in UNSURE and old["reason"] != NO_RESULT:
                    self.verdicts[s["서비스ID"]] = old
                else:
                    todo.append(s)
        self.rechecked = len(todo) if base is not None else None
        self.chunks = _split(todo, FIRST_CHUNK if first is None else first, size or JUDGE_CHUNK)
        self.parallel = parallel or JUDGE_PARALLEL
        self.model, self.effort = model, effort
        self.done_calls = 0
        self.errors: list[str] = []          # 실패한 묶음 호출
        self.retries = 0                      # AI 가 빠뜨린 서비스를 다시 물은 횟수
        self.retry_errors: list[str] = []     # 다시 묻기가 실패한 것
        self.omitted = 0                      # 다시 물어도 끝내 판단을 못 받은 서비스 수
        self.cost = 0.0
        self.tokens_in = self.tokens_out = 0
        self.status = "running"
        self.started = time.monotonic()
        self.first_at: float | None = None
        self.finished_at: float | None = None

    async def run(self) -> None:
        """모든 묶음을 판단한다. 끝나면 status 가 done 또는 failed"""
        sem = asyncio.Semaphore(self.parallel)   # 기다리는 순서대로 들어가서 앞 묶음이 먼저 돈다
        text = _profile_text(self.profile)

        async def ask(chunk) -> list[dict]:
            """묶음 하나를 물어 묶음 안 서비스의 올바른 판정만 돌려준다 (묶음에 없는 id · 이상한 판정은 버림)"""
            out = await ai.judge(text, [_service_brief(s) for s in chunk], model=self.model, effort=self.effort)
            self.cost += out["cost_usd"]
            self.tokens_in += out["tokens_in"]
            self.tokens_out += out["tokens_out"]
            ids = {s["서비스ID"] for s in chunk}
            return [r for r in out["results"] if r.get("id") in ids and r.get("verdict") in VERDICT_ORDER]

        def keep(results):
            for r in results:
                missing = [m for m in r.get("missing") or [] if m in QUESTION_BY_LABEL] if r["verdict"] in UNSURE else []
                self.verdicts[r["id"]] = {"verdict": r["verdict"], "reason": r.get("reason", ""), "missing": missing}

        async def one(chunk):
            async with sem:
                try:
                    keep(await ask(chunk))
                except Exception as e:  # noqa: BLE001 — 묶음 하나가 실패해도 나머지는 계속
                    self.errors.append(str(e))
                else:
                    # 호출은 성공했는데 AI 가 답에서 빠뜨린 서비스는 그것만 모아 한 번 더 묻는다
                    missing = [s for s in chunk if s["서비스ID"] not in self.verdicts]
                    if missing:
                        self.retries += 1
                        try:
                            keep(await ask(missing))
                        except Exception as e:  # noqa: BLE001 — 다시 묻기가 실패하면 빠진 채로 둔다
                            self.retry_errors.append(str(e))
                        self.omitted += sum(1 for s in missing if s["서비스ID"] not in self.verdicts)
                for s in chunk:
                    self.verdicts.setdefault(s["서비스ID"], {"verdict": "확인 필요", "reason": NO_RESULT})
                self.done_calls += 1
                if self.first_at is None:
                    self.first_at = time.monotonic()

        await asyncio.gather(*(one(c) for c in self.chunks))
        self.finished_at = time.monotonic()
        self.status = "failed" if self.chunks and len(self.errors) == len(self.chunks) else "done"

    def questions(self) -> list[dict]:
        """'아마 해당'·'확인 필요'에서 많이 빠진 정보 순으로 아직 안 물은 질문 MAX_QUESTIONS 개 (MIN_QUESTION_COUNT 개 넘게 갈리는 것만).
        count = 그 정보가 빠진 서비스 수"""
        answered = set(self.profile.get("extra") or {}) | ({"income"} if self.profile.get("income") else set())
        counts: dict[str, int] = {}
        for v in self.verdicts.values():
            for label in v.get("missing") or []:
                key = QUESTION_BY_LABEL[label]
                if key not in answered:
                    counts[key] = counts.get(key, 0) + 1
        top = sorted(((k, n) for k, n in counts.items() if n >= MIN_QUESTION_COUNT), key=lambda kv: -kv[1])[:MAX_QUESTIONS]
        return [{"key": k, "count": n, "ask": QUESTIONS[k]["ask"], "options": QUESTIONS[k]["options"]} for k, n in top]

    def view(self) -> dict:
        """지금까지 판단한 결과. '해당 안 됨'은 items 에서 빼고 판정 순서 → 서울시·자치구 먼저로 정렬"""
        items, excluded, counts = [], [], {k: 0 for k in VERDICT_ORDER}
        for s in self.rows:
            v = self.verdicts.get(s["서비스ID"])
            if not v:
                continue
            counts[v["verdict"]] += 1
            if v["verdict"] != "해당 안 됨":
                items.append({**_summary(s), "verdict": v["verdict"], "reason": v["reason"],
                              "places": (self.sources.get(s["서비스ID"]) or {}).get("places") or []})
            else:
                excluded.append({"id": s["서비스ID"], "name": s.get("서비스명"), "org": s.get("소관기관명"),
                                 "reason": v["reason"]})
        items.sort(key=lambda i: (VERDICT_ORDER[i["verdict"]], not i["is_local"]))
        now = self.finished_at or time.monotonic()
        return {
            "mode": "rules" if isinstance(self, RuleJudging) else "ai",
            "questions": self.questions() if self.status == "done" else [], "rechecked": self.rechecked,
            "status": self.status,
            "error": f"AI 판단에 실패했어요: {self.errors[0]}" if self.status == "failed" else None,
            "searched": len(self.rows), "judged": len(self.verdicts), "counts": counts, "items": items,
            "excluded": excluded if self.status != "running" else [],
            "llm_calls": len(self.chunks), "done_calls": self.done_calls, "failed_calls": len(self.errors),
            "retries": self.retries, "omitted": self.omitted,
            "first_seconds": round(self.first_at - self.started, 1) if self.first_at else None,
            "seconds": round(now - self.started, 1),
            "cost_usd": round(self.cost, 4), "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
        }


def trace_get(job: "Judging", benefit_id: str) -> dict | None:
    """판정 과정: 원문 → 뽑은 조건(어디서 왔나 · 글 해시) → 조건마다 충족/불충족/모름 → 최종. 작업에 없는 서비스면 None"""
    v = job.verdicts.get(benefit_id)
    s = store.by_id.get(benefit_id)
    if v is None or s is None:
        return None
    src = job.sources.get(benefit_id)
    return {"id": benefit_id, "name": s.get("서비스명"), "target": s.get("지원대상"), "criteria": s.get("선정기준"),
            "verdict": v["verdict"], "reason": v["reason"], "missing": v.get("missing") or [],
            "perks": v.get("perks") or [],
            "source": src["source"] if src else "ai", "hash": (src or {}).get("hash", "")[:12],
            "lines": src["lines"] if src else None,
            "steps": judge.explain(job.profile, src["lines"]) if src else None}


class RuleJudging(Judging):
    """룰 판정 (AI 없이): 서비스마다 api/app/rules/extract.json 으로 조건을 뽑고 judge.py 로 판정한다.
    Judging 과 화면 · api 가 같게 보도록 view() 는 그대로 쓰고, 호출 수 · 비용은 0, 바로 끝난다.
    같은 입력이면 늘 같은 결과라 추가 질문에 답하면 전부 다시 판정한다 (base 는 쓰지 않음)."""

    def __init__(self, profile: dict, *, base: "Judging | None" = None, **_):
        super().__init__(profile, first=0)
        self.rechecked = len(self.rows) if base is not None else None
        self.chunks = []

    async def run(self) -> None:
        self.run_now()

    def run_now(self) -> None:
        """바로 판정한다 (AI 를 안 불러서 기다릴 게 없음)"""
        for s in self.rows:
            lines = extract.extract(s)
            self.sources[s["서비스ID"]] = {"source": "regex", "lines": lines, "places": extract.find_places(s)}
            v = judge.judge(self.profile, lines)
            self.verdicts[s["서비스ID"]] = {"verdict": v["verdict"], "reason": v["reason"],
                                           "missing": v["missing"], "perks": v["perks"]}
        self.first_at = self.finished_at = time.monotonic()
        self.status = "done"


class ExtractJudging(Judging):
    """기본 흐름: 조건 뽑기는 LLM, 판정은 코드 (api/app/judge.py).

    1. 거른 서비스마다 글 해시로 저장소(api/app/cache.py)를 찾는다 → 있으면 바로 판정
    2. 없는 것만(글이 같은 것은 하나로) EXTRACT_CHUNK(5)개씩 묶어 ai.extract 에 보내고, 받은 조건을 다듬어(extract.normalize)
       저장한 뒤 판정한다. 묶음 순서 · 동시 실행 · 빠뜨린 것 다시 묻기는 Judging 과 같다
    3. 끝내 못 뽑은 것은 정규식 뽑기(extract.extract)로 판정하고 저장하지 않는다 (fallback)
    판정이 룰이라 추가 질문에 답하면 저장된 조건으로 전부 바로 다시 판정한다.
    cache_mode: use(기본) · refresh(저장된 것을 안 읽고 새로 뽑아 덮어씀, bench 용)
    """

    def __init__(self, profile: dict, *, base: "Judging | None" = None, cache_mode: str = "use", **kw):
        super().__init__(profile, **kw)
        self.rechecked = len(self.rows) if base is not None else None
        self.version = ai.extract_version()
        self.cache_hits = self.fallback = 0
        keys = {s["서비스ID"]: cache.key(s, self.version) for s in self.rows}
        found = cache.get_many(set(keys.values())) if cache_mode == "use" else {}
        self.waiting: dict[str, list[dict]] = {}      # 해시 → 그 글을 쓰는 서비스들 (뽑기를 기다림)
        for s in self.rows:
            k = keys[s["서비스ID"]]
            if k in found:
                self._judge(s, found[k], "saved", k)
                self.cache_hits += 1
            else:
                self.waiting.setdefault(k, []).append(s)
        self.keys = keys
        todo = [group[0] for group in self.waiting.values()]
        size = kw.get("size") or EXTRACT_CHUNK
        self.chunks = _split(todo, size if kw.get("first") is None else kw["first"], size)
        if self.cache_hits:
            self.first_at = time.monotonic()           # 저장된 조건으로 판정한 결과는 바로 보인다
        if not self.chunks:
            self.first_at = self.finished_at = time.monotonic()
            self.status = "done"

    def _judge(self, s: dict, data, source: str, k: str = "") -> None:
        """뽑은 것(data = {lines, places})으로 판정하고 출처를 적어 둔다"""
        if isinstance(data, list):                    # 예전 모양(lines 만)
            data = {"lines": data, "places": extract.find_places(s)}
        lines = data["lines"]
        self.sources[s["서비스ID"]] = {"source": source, "hash": k, "lines": lines, "places": data["places"]}
        v = judge.judge(self.profile, lines)
        self.verdicts[s["서비스ID"]] = {"verdict": v["verdict"], "reason": v["reason"],
                                       "missing": v["missing"], "perks": v["perks"]}

    async def run(self) -> None:
        """저장소에 없던 글만 뽑는다. 끝나면 status done (묶음이 전부 실패하면 failed, 그래도 정규식 판정은 채움)"""
        if self.status == "done":
            return
        sem = asyncio.Semaphore(self.parallel)

        async def ask(chunk) -> None:
            out = await ai.extract([{"id": s["서비스ID"], "target": s.get("지원대상"), "criteria": s.get("선정기준"),
                                     "apply": s.get("신청방법"), "receive": s.get("접수기관"), "org": s.get("소관기관명")}
                                    for s in chunk], model=self.model, effort=self.effort)
            self.cost += out["cost_usd"]
            self.tokens_in += out["tokens_in"]
            self.tokens_out += out["tokens_out"]
            by_id = {s["서비스ID"]: s for s in chunk}
            for r in out["results"]:
                s = by_id.get(r.get("id"))
                if s is None or s["서비스ID"] in self.verdicts:
                    continue
                data = {"lines": extract.normalize(r.get("lines")), "places": extract.normalize_places(r.get("places"))}
                k = self.keys[s["서비스ID"]]
                cache.put(k, s["서비스ID"], self.version, data)
                for same in self.waiting.get(k, [s]):
                    self._judge(same, data, "llm", k)

        async def one(chunk):
            async with sem:
                try:
                    await ask(chunk)
                except Exception as e:  # noqa: BLE001 — 묶음 하나가 실패해도 나머지는 계속
                    self.errors.append(str(e))
                else:
                    missing = [s for s in chunk if s["서비스ID"] not in self.verdicts]
                    if missing:
                        self.retries += 1
                        try:
                            await ask(missing)
                        except Exception as e:  # noqa: BLE001
                            self.retry_errors.append(str(e))
                        self.omitted += sum(1 for s in missing if s["서비스ID"] not in self.verdicts)
                for s in chunk:
                    if s["서비스ID"] not in self.verdicts:          # 끝내 못 뽑음 → 정규식으로
                        for same in self.waiting.get(self.keys[s["서비스ID"]], [s]):
                            data = {"lines": extract.extract(same), "places": extract.find_places(same)}
                            self._judge(same, data, "regex", self.keys[s["서비스ID"]])
                            self.fallback += 1
                self.done_calls += 1
                if self.first_at is None:
                    self.first_at = time.monotonic()

        await asyncio.gather(*(one(c) for c in self.chunks))
        self.finished_at = time.monotonic()
        self.status = "failed" if len(self.errors) == len(self.chunks) else "done"

    def view(self) -> dict:
        v = super().view()
        v.update(mode="llm", cache_hits=self.cache_hits, fallback=self.fallback,
                 error=f"조건 뽑기에 실패해 글자 규칙으로만 판정했어요: {self.errors[0]}" if self.status == "failed" else None)
        return v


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
        **_detail(benefit_id),
    }


EMPTY = {"", "-", "해당없음", "해당 없음", "없음"}


def _split_laws(v: str | None) -> list[str]:
    """'법령A||법령B' → 중복 없는 목록"""
    return list(dict.fromkeys(x.strip() for x in (v or "").split("||") if x.strip()))


def _detail(benefit_id: str) -> dict:
    """정부24 상세에만 있는 칸: 서류 · 온라인 신청 주소 · 문의처 · 근거 법령과 조례"""
    d = {k: (None if (v or "").strip() in EMPTY else v) for k, v in (store.details.get(benefit_id) or {}).items()}
    url = (d.get("apply_url") or "").strip()
    if url and not url.startswith("http"):
        url = "https://" + url
    return {
        "docs": d.get("docs"), "docs_self": d.get("docs_self"), "docs_official": d.get("docs_official"),
        "apply_url": url or None, "contact": d.get("contact"),
        "laws": _split_laws(d.get("laws")), "local_laws": _split_laws(d.get("local_laws")),
    }
