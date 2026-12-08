"""판정 작업: 1차로 거른 서비스를 정리된 조건(저장소 cache, api/scripts/prepare.py 가 채움)으로 judge.py 가 판정한다.
LLM 을 부르지 않는다. 작업은 메모리에만 두고 id 로 찾는다 (상세 · 지도가 같은 결과를 보게).

1. 1차 거르기(search.run): 지역 · 사용자구분 · 지원조건 코드로 넉넉하게 고른다
2. 고른 서비스마다 글 해시로 저장소를 찾는다 → 정리된 것은 판정, 아직 정리 안 된 것은 pending 에 개수만 둔다
   판정은 서비스의 받는 사람(for)에 맞는 사람마다 하고 가장 좋은 판정을 쓴다 (자녀 둘이면 둘 다 보고 맞는 아이 기준,
   둘 다 해당이면 모르는 조건(depends)이 적은 쪽).
   고르지 않은 받는 사람의 서비스(예: 자녀를 안 골랐는데 자녀 대상)는 결과에 안 보인다 (other_target 개수만)

같은 상황(profile)으로 1시간 안에 다시 오면 같은 작업을 돌려준다.
"""
import hashlib
import json
import time
import uuid

from api.app import ai, cache, judge, options, regions, search, store

VERDICTS = (judge.YES_VERDICT, judge.NO_VERDICT)   # 화면(items · 지도)에는 해당만
TTL = 60 * 60


class Job:
    """판정 한 번. 만들 때 바로 판정이 끝난다 (정리된 것만)"""

    def __init__(self, profile: dict, services: list[dict]):
        options.check(profile)
        self.profile = profile
        self.rows = search.run(profile, services, store.conditions)   # services: store.load(지역) 이 받아 둔 것
        self.started = time.monotonic()
        self.verdicts: dict[str, dict] = {}
        self.sources: dict[str, dict] = {}   # 서비스ID → {hash, for, lines, places, issues, person, at} (판정 과정 보기용)
        self.pending: list[str] = []         # 1차는 통과했지만 아직 정리 안 된 서비스ID
        version = ai.extract_version()
        keys = {s["서비스ID"]: cache.key(s, version) for s in self.rows}
        found = cache.get_many(set(keys.values()))
        for s in self.rows:
            rec = found.get(keys[s["서비스ID"]])
            if rec:
                self._judge(s, rec)
            else:
                self.pending.append(s["서비스ID"])
        self.status = "done"

    def _judge(self, s: dict, rec: dict) -> None:
        """정리된 기록(rec = {key, data: {for, lines, places}, issues, at})으로 받는 사람마다 판정해 가장 좋은 것을 쓴다"""
        data = rec["data"]
        for_ = data.get("for", "self")
        best, person = None, None
        for p in judge.candidates(self.profile, for_):
            v = judge.judge(judge.context(self.profile, p), data["lines"])
            rank = (v["verdict"] != judge.YES_VERDICT, len(v["depends"]))
            if best is None or rank < (best["verdict"] != judge.YES_VERDICT, len(best["depends"])):
                best, person = v, p
        if best is None:
            best = {"verdict": judge.NO_VERDICT, "reason": f"{judge.FOR_LABELS[for_]} 대상 지원금이에요 (고르지 않음).",
                    "perks": [], "depends": [], "income_max": None}
        self.sources[s["서비스ID"]] = {"hash": rec["key"], "for": for_, "lines": data["lines"], "places": data["places"],
                                      "issues": rec.get("issues", []), "at": rec.get("at"), "person": person}
        self.verdicts[s["서비스ID"]] = {"verdict": best["verdict"], "reason": best["reason"], "perks": best["perks"],
                                       "depends": best["depends"], "income_max": best["income_max"],
                                       "for": for_, "person": person["label"] if person else None}

    def people(self) -> list[str]:
        """결과를 묶는 받는 사람 이름 순서: 고른 사람만, 나 · 자녀들 · 부모님들"""
        groups = options.people(self.profile)
        return [p["label"] for p in groups["self"] + groups["child"] + groups["parent"]]

    def view(self) -> dict:
        """지금까지 판정한 결과. items 는 '해당'만 (시도 · 시군구 것 먼저), counts 는 판정마다 개수,
        depends 는 모르는 조건 종류별 개수(결과 화면 탭), other_target 은 고르지 않은 받는 사람 대상 개수.
        item 의 depends: 모르는 조건 종류 · income_fits: 들 수 있는 소득 구간 (소득 필터용)"""
        items, counts, other = [], {k: 0 for k in VERDICTS}, 0
        depends = {k: 0 for k in judge.DEPENDS}
        for s in self.rows:
            v = self.verdicts.get(s["서비스ID"])
            if not v:
                continue
            if v["person"] is None:
                other += 1
                continue
            counts[v["verdict"]] += 1
            if v["verdict"] == judge.YES_VERDICT:
                items.append({**search.summary(s), "verdict": v["verdict"], "reason": v["reason"],
                              "for": v["for"], "person": v["person"], "places": self.sources[s["서비스ID"]]["places"],
                              "depends": v["depends"], "income_fits": judge.income_fits(v["income_max"])})
                for d in v["depends"]:
                    depends[d] += 1
        items.sort(key=lambda i: not i["is_local"])
        return {
            "status": self.status, "error": None,
            "region": regions.get(self.profile["region"])["name"], "people": self.people(), "other_target": other,
            "searched": len(self.rows), "judged": len(self.verdicts), "pending": len(self.pending),
            "counts": counts, "items": items,
            "depends": {k: n for k, n in depends.items() if n}, "depend_labels": judge.DEPENDS,
        }

    def trace(self, benefit_id: str) -> dict | None:
        """판정 과정: 원문 → 정리된 조건(이유 · 코드 검토, 글 해시) → 조건마다 충족/불충족/모름 → 최종. 판정 안 한 서비스면 None"""
        v = self.verdicts.get(benefit_id)
        s = store.by_id.get(benefit_id)
        if v is None or s is None:
            return None
        src = self.sources[benefit_id]
        return {"id": benefit_id, "name": s.get("서비스명"), "target": s.get("지원대상"), "criteria": s.get("선정기준"),
                "verdict": v["verdict"], "reason": v["reason"], "perks": v["perks"], "depends": v["depends"],
                "hash": src["hash"][:12], "prepared_at": src["at"], "issues": src["issues"], "lines": src["lines"],
                "for": judge.FOR_LABELS[src["for"]], "person": v["person"],
                "steps": judge.explain(judge.context(self.profile, src["person"]), src["lines"]) if src["person"] else []}


# ---- 작업 보관 ----

_jobs: dict[str, Job] = {}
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
    key = hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    jid = _by_key.get(key)
    if jid in _jobs:
        return jid, _jobs[jid]
    job = Job(profile, services)
    jid = uuid.uuid4().hex[:12]
    _jobs[jid], _by_key[key] = job, jid
    return jid, job


def get(job_id: str) -> Job | None:
    """작업 id 로 찾는다. 없거나 1시간 지났으면 None"""
    return _jobs.get(job_id)
