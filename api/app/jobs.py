"""판정 작업: 1차로 거른 서비스를 보정표(correct.py, 사람이 구글 시트에 정리한 조건)로 judge.py 가 다시 거른다 (2차).
판정 뒤에 LLM(pick.py, Haiku)이 '해당' 중 꼭 필요한 것 TOP 30 을 골라 그것만 보여 준다 (판정은 LLM 이 하지 않음). 작업은 메모리에만 두고 id 로 찾는다 (상세 · 지도가 같은 결과를 보게).

1. 1차 거르기(search.run): 지역 · 사용자구분 · 지원유형(현금 · 융자 · 장학금) · 지원조건 코드로 넉넉하게 고른다
2. 보정표에 정리된 서비스는 그 조건으로 판정한다 (2차). 받는 사람(for)에 맞는 사람마다 하고 가장 좋은 판정을 쓴다
   (자녀 둘이면 둘 다 보고 맞는 아이 기준, 둘 다 해당이면 모르는 조건(depends)이 적은 쪽).
   고르지 않은 받는 사람의 서비스(예: 자녀를 안 골랐는데 자녀 대상)는 결과에 안 보인다 (other_target 개수만)
3. 보정표에 아직 없는 서비스는 1차 결과 그대로 보인다 ('해당' · 그 밖의 조건, unchecked 개수)

같은 상황(profile)으로 1시간 안에 다시 오면 같은 작업을 돌려준다 (보정표 파일이 바뀌었으면 새로 판정).
"""
import asyncio
import hashlib
import json
import time
import uuid

from api.app import correct, judge, options, pick, regions, search, store

VERDICTS = (judge.YES_VERDICT, judge.NO_VERDICT)   # 화면(items · 지도)에는 해당만
TTL = 60 * 60


class Job:
    """판정 한 번. 판정은 만들 때 끝나고, TOP 고르기(pick)는 running 으로 두고 choose() 가 한다"""

    def __init__(self, profile: dict, services: list[dict]):
        options.check(profile)
        self.profile = profile
        table = correct.all_records()
        # services: store.load(지역) 이 받아 둔 것. 보정표 '남김'은 지원유형과 상관없이 살리고, '뺌'은 1차 결과에서도 뺀다
        keep = frozenset(sid for sid, rec in table.items() if rec.get("keep"))
        self.rows = [s for s in search.run(profile, services, store.conditions, keep)
                     if not table.get(s["서비스ID"], {}).get("drop")]
        self.started = time.monotonic()
        self.verdicts: dict[str, dict] = {}
        self.sources: dict[str, dict] = {}   # 서비스ID → {for, lines, places, memo, person, checked} (판정 과정 보기용)
        for s in self.rows:
            rec = table.get(s["서비스ID"])
            if rec and rec["checked"]:
                self._judge(s, rec)
            else:
                self._unchecked(s)
        self.status = "running"
        self.top: list[dict] | None = None   # pick 결과 [{id, why}] (None 이면 아직 · 고르지 않음)
        self.error: str | None = None

    async def choose(self) -> None:
        """판정이 '해당'인 것 중 TOP 을 LLM 으로 고른다. 실패하면 error (다른 걸 대신 보여 주지 않음)"""
        try:
            self.top = await pick.top(_situation(self.profile, self.people()), self._yes())
            self.status = "done"
        except pick.PickError as e:
            self.error, self.status = f"지원금을 고르지 못했어요: {e}", "error"

    def _yes(self) -> list[dict]:
        return [search.summary(s) for s in self.rows if self.verdicts[s["서비스ID"]]["verdict"] == judge.YES_VERDICT
                and self.verdicts[s["서비스ID"]]["person"] is not None]

    def _judge(self, s: dict, rec: dict) -> None:
        """보정표 기록(rec = {for, lines, places, memo})으로 받는 사람마다 판정해 가장 좋은 것을 쓴다"""
        for_ = rec["for"]
        best, person = None, None
        people = [p for f in for_ for p in judge.candidates(self.profile, f)]
        for p in [p for i, p in enumerate(people) if p not in people[:i]]:   # 가구 · 나 둘 다면 나는 한 번만
            v = judge.judge(judge.context(self.profile, p), rec["lines"])
            rank = (v["verdict"] != judge.YES_VERDICT, len(v["depends"]))
            if best is None or rank < (best["verdict"] != judge.YES_VERDICT, len(best["depends"])):
                best, person = v, p
        if best is None:
            best = {"verdict": judge.NO_VERDICT, "reason": f"{_labels(for_)} 대상 지원금이에요 (고르지 않음).",
                    "perks": [], "depends": [], "income_max": None}
        self._keep(s, best, person, {"for": for_, "lines": rec["lines"], "places": rec["places"], "memo": rec["memo"],
                                      "checked": True})

    def _unchecked(self, s: dict) -> None:
        """보정표에 아직 없는 서비스: 1차 결과 그대로 '해당', 글은 직접 확인할 것(그 밖의 조건).
        누구 대상인지 모르니 고른 사람 중 맨 앞(나 · 자녀 · 부모님 순)에 둔다"""
        groups = options.people(self.profile)
        first = (groups["self"] + groups["child"] + groups["parent"])[:1]
        v = {"verdict": judge.YES_VERDICT, "reason": "아직 보정표로 정리하지 않은 지원금이에요. 지원대상 글을 직접 확인해 주세요.",
             "perks": [], "depends": ["other"], "income_max": None}
        self._keep(s, v, first[0] if first else None,
                   {"for": None, "lines": [], "places": [], "memo": "", "checked": False})

    def _keep(self, s: dict, v: dict, person: dict | None, source: dict) -> None:
        self.sources[s["서비스ID"]] = {**source, "person": person}
        self.verdicts[s["서비스ID"]] = {"verdict": v["verdict"], "reason": v["reason"], "perks": v["perks"],
                                       "depends": v["depends"], "income_max": v["income_max"],
                                       "for": source["for"], "person": person["label"] if person else None}

    def people(self) -> list[str]:
        """결과를 묶는 받는 사람 이름 순서: 고른 사람만, 나 · 자녀들 · 부모님들"""
        groups = options.people(self.profile)
        return [p["label"] for p in groups["self"] + groups["child"] + groups["parent"]]

    def view(self) -> dict:
        """결과. items 는 '해당'만 (시도 · 시군구 것 먼저), counts 는 판정마다 개수,
        depends 는 모르는 조건 종류별 개수(결과 화면 탭), other_target 은 고르지 않은 받는 사람 대상 개수.
        searched: 1차로 거른 수 · corrected: 그중 보정표로 다시 본 수 · unchecked: 보정표에 아직 없는 수.
        item 의 depends: 모르는 조건 종류 · income_fits: 들 수 있는 소득 구간 (소득 필터용) · checked: 보정표로 봤는지"""
        items, counts, other = [], {k: 0 for k in VERDICTS}, 0
        depends = {k: 0 for k in judge.DEPENDS}
        for s in self.rows:
            v = self.verdicts[s["서비스ID"]]
            if v["person"] is None:
                other += 1
                continue
            counts[v["verdict"]] += 1
            if v["verdict"] == judge.YES_VERDICT:
                src = self.sources[s["서비스ID"]]
                items.append({**search.summary(s), "verdict": v["verdict"], "reason": v["reason"],
                              "for": v["for"], "person": v["person"], "places": src["places"], "checked": src["checked"],
                              "depends": v["depends"], "income_fits": judge.income_fits(v["income_max"]),
                              "other": _other(s, src) if "other" in v["depends"] else ""})
                for d in v["depends"]:
                    depends[d] += 1
        items.sort(key=lambda i: not i["is_local"])
        if self.top is None:                            # 고르기 전에는 다 보여 주지 않는다 (TOP 만 보여 줌)
            items = []
        else:                                           # LLM 이 고른 것만, 고른 순서로, 이유를 붙여
            by_id = {i["id"]: i for i in items}
            items = [{**by_id[t["id"]], "reason": t["why"] or by_id[t["id"]]["reason"]} for t in self.top if t["id"] in by_id]
        corrected = sum(1 for src in self.sources.values() if src["checked"])
        return {
            "status": self.status, "error": self.error, "picked": self.top is not None,
            "region": regions.get(self.profile["region"])["name"], "people": self.people(), "other_target": other,
            "searched": len(self.rows), "corrected": corrected, "unchecked": len(self.rows) - corrected,
            "counts": counts, "items": items,
            "depends": {k: n for k, n in depends.items() if n}, "depend_labels": judge.DEPENDS,
        }

    def trace(self, benefit_id: str) -> dict | None:
        """판정 과정: 원문 → 보정표 조건 → 조건마다 충족/불충족/모름 → 최종. 1차에서 빠진 서비스면 None"""
        v = self.verdicts.get(benefit_id)
        s = store.by_id.get(benefit_id)
        if v is None or s is None:
            return None
        src = self.sources[benefit_id]
        person = src["person"]
        return {"id": benefit_id, "name": s.get("서비스명"), "target": s.get("지원대상"), "criteria": s.get("선정기준"),
                "verdict": v["verdict"], "reason": v["reason"], "perks": v["perks"], "depends": v["depends"],
                "checked": src["checked"], "memo": src["memo"], "lines": src["lines"],
                "for": _labels(src["for"]) if src["for"] else None, "person": v["person"],
                "steps": judge.explain(judge.context(self.profile, person), src["lines"]) if person else []}


def _other(s: dict, src: dict) -> str:
    """'그 밖의 조건'이 뭔지: 보정표의 그 밖의 조건 글, 보정표에 없으면 지원대상 글 앞부분"""
    if src["checked"]:
        return " / ".join(line["text"] for line in src["lines"] if not line["conds"])
    text = " ".join((s.get("지원대상") or "").split())
    return f"지원대상 글: {text[:120]}{'…' if len(text) > 120 else ''}" if text else ""


def _situation(profile: dict, people: list[str]) -> str:
    """LLM 에 줄 사용자 상황: 고른 사람 · 지역 · 입력값 (코드는 이름으로)"""
    text = json.dumps({k: v for k, v in profile.items() if v not in (None, [], "")}, ensure_ascii=False)
    names = {**options.SELF_CODES, **options.CHILD_CODES, **options.HOUSE_CODES, **options.INCOME_LABELS}
    for code, name in names.items():
        text = text.replace(f'"{code}"', f'"{name}"')
    return f"지역: {regions.get(profile['region'])['name']}\n찾는 사람: {', '.join(people)}\n입력: {text}"


def _labels(for_: list[str]) -> str:
    return " · ".join(judge.FOR_LABELS[f] for f in for_)


# ---- 작업 보관 ----

_jobs: dict[str, Job] = {}
_tasks: set = set()
_by_key: dict[str, str] = {}


def _clean() -> None:
    """1시간 지난 작업을 지운다"""
    now = time.monotonic()
    for jid in [j for j, job in _jobs.items() if now - job.started > TTL]:
        del _jobs[jid]
    for key in [k for k, jid in _by_key.items() if jid not in _jobs]:
        del _by_key[key]


def start(profile: dict, services: list[dict]) -> tuple[str, Job]:
    """판정하고 (작업 id, 작업) 을 돌려준다. 같은 상황의 작업이 있으면 그것.
    services: 이 지역에서 볼 서비스 (store.load)"""
    _clean()
    key = hashlib.sha256(json.dumps([profile, correct.version()], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    jid = _by_key.get(key)
    if jid in _jobs:
        return jid, _jobs[jid]
    job = Job(profile, services)
    try:
        task = asyncio.get_running_loop().create_task(job.choose())
        _tasks.add(task)                                      # 참조를 잡아 두지 않으면 끝나기 전에 사라질 수 있음
        task.add_done_callback(_tasks.discard)   # 판정은 끝, TOP 고르기는 뒤에서 (화면은 running 동안 1초마다 다시 봄)
    except RuntimeError:                                         # 이벤트 루프 밖(스크립트 · 동기 테스트)이면 고르지 않음
        pass
    jid = uuid.uuid4().hex[:12]
    _jobs[jid], _by_key[key] = job, jid
    return jid, job


def get(job_id: str) -> Job | None:
    """작업 id 로 찾는다. 없거나 1시간 지났으면 None"""
    return _jobs.get(job_id)
