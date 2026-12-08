"""판정 작업: 거른 서비스의 조건을 LLM 으로 뽑고(저장해 다시 씀) judge.py 로 판정한다. 작업은 메모리에만 두고 id 로 찾는다.

1. 1차 거르기(search.run) 뒤 서비스마다 글 해시로 저장소(cache)를 찾는다 → 있으면 바로 판정
2. 없는 것만(글이 같은 것은 하나로) 첫 묶음 FIRST_CHUNK 개, 나머지 EXTRACT_CHUNK 개씩 ai.extract 에 보내고
   PARALLEL 개까지 앞 묶음부터 동시에 돌린다. 받은 조건은 다듬어(ai.normalize) 저장하고 판정한다
   판정은 서비스의 받는 사람(for)에 맞는 사람마다 하고 가장 좋은 판정을 쓴다 (자녀 둘이면 둘 다 보고 맞는 아이 기준,
   둘 다 해당이면 모르는 조건(depends)이 적은 쪽).
   고르지 않은 받는 사람의 서비스(예: 자녀를 안 골랐는데 자녀 대상)는 결과에 안 보인다 (other_target 개수만)
3. 묶음 호출이 실패하거나 LLM 이 서비스를 빠뜨리면 작업은 failed (다시 묻거나 다른 방법으로 대신하지 않는다)

같은 상황(profile)으로 1시간 안에 다시 오면 새로 판정하지 않고 같은 작업을 돌려준다 (failed 는 새로).
"""
import asyncio
import hashlib
import json
import os
import time
import uuid

from api.app import ai, cache, judge, options, regions, search, store

FIRST_CHUNK = int(os.environ.get("JUDGE_FIRST_CHUNK", "5"))   # 첫 결과를 빨리 띄우려고 첫 묶음만 작게
EXTRACT_CHUNK = int(os.environ.get("EXTRACT_CHUNK", "5"))
PARALLEL = int(os.environ.get("JUDGE_PARALLEL", "12"))
VERDICTS = (judge.YES_VERDICT, judge.NO_VERDICT)   # 화면(items · 지도)에는 해당만
TTL = 60 * 60


def split(rows: list, first: int, size: int) -> list[list]:
    """앞 first 개를 첫 묶음으로, 나머지는 size 개씩 나눈다"""
    if not rows:
        return []
    head, rest = ([rows[:first]], rows[first:]) if first else ([], rows)
    return head + [rest[i:i + size] for i in range(0, len(rest), size)]


class Job:
    """판정 한 번. 묶음이 끝날 때마다 결과가 쌓이고 view() 로 지금까지 결과를 본다.
    cache_mode: use(기본) · refresh(저장된 것을 안 읽고 새로 뽑아 덮어씀, bench 용)"""

    def __init__(self, profile: dict, services: list[dict], *, cache_mode: str = "use", first: int | None = None,
                 size: int | None = None, parallel: int | None = None, model: str | None = None,
                 effort: str | None = None):
        options.check(profile)
        self.profile = profile
        self.rows = search.run(profile, services, store.conditions)   # services: store.load(지역) 이 받아 둔 것
        self.parallel = parallel or PARALLEL
        self.model, self.effort = model, effort
        self.version = ai.extract_version()
        self.verdicts: dict[str, dict] = {}
        self.sources: dict[str, dict] = {}   # 서비스ID → {source, hash, for, lines, places, person} (판정 과정 보기용)
        self.errors: list[str] = []
        self.done_calls = self.cache_hits = 0
        self.cost = 0.0
        self.tokens_in = self.tokens_out = 0
        self.status = "running"
        self.started = time.monotonic()
        self.first_at: float | None = None
        self.finished_at: float | None = None

        self.keys = {s["서비스ID"]: cache.key(s, self.version) for s in self.rows}
        found = cache.get_many(set(self.keys.values())) if cache_mode == "use" else {}
        self.waiting: dict[str, list[dict]] = {}      # 해시 → 그 글을 쓰는 서비스들 (뽑기를 기다림)
        for s in self.rows:
            k = self.keys[s["서비스ID"]]
            if k in found:
                self._judge(s, found[k], "saved")
                self.cache_hits += 1
            else:
                self.waiting.setdefault(k, []).append(s)
        size = size or EXTRACT_CHUNK
        self.chunks = split([group[0] for group in self.waiting.values()], FIRST_CHUNK if first is None else first, size)
        if self.cache_hits:
            self.first_at = time.monotonic()           # 저장된 조건으로 판정한 결과는 바로 보인다
        if not self.chunks:
            self.first_at = self.finished_at = time.monotonic()
            self.status = "done"

    def _judge(self, s: dict, data: dict, source: str) -> None:
        """뽑은 것(data = {for, lines, places})으로 받는 사람마다 판정해 가장 좋은 것을 쓰고 출처를 적어 둔다"""
        k = self.keys[s["서비스ID"]]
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
        self.sources[s["서비스ID"]] = {"source": source, "hash": k, "for": for_, "lines": data["lines"],
                                      "places": data["places"], "person": person}
        self.verdicts[s["서비스ID"]] = {"verdict": best["verdict"], "reason": best["reason"], "perks": best["perks"],
                                       "depends": best["depends"], "income_max": best["income_max"],
                                       "for": for_, "person": person["label"] if person else None}

    async def _ask(self, chunk: list[dict]) -> None:
        """묶음 하나를 뽑아 저장하고 판정한다. 답에 빠진 서비스가 있으면 RuntimeError"""
        out = await ai.extract([{"id": s["서비스ID"], "target": s.get("지원대상"), "criteria": s.get("선정기준"),
                                 "apply": s.get("신청방법"), "receive": s.get("접수기관"), "org": s.get("소관기관명")}
                                for s in chunk], model=self.model, effort=self.effort)
        self.cost += out["cost_usd"]
        self.tokens_in += out["tokens_in"]
        self.tokens_out += out["tokens_out"]
        by_id = {s["서비스ID"]: s for s in chunk}
        for r in out["results"]:
            s = by_id.pop(r.get("id"), None)
            if s is None:
                continue
            data = {"for": ai.normalize_for(r.get("for")), "lines": ai.normalize(r.get("lines")),
                    "places": ai.normalize_places(r.get("places"))}
            k = self.keys[s["서비스ID"]]
            cache.put(k, s["서비스ID"], self.version, data)
            for same in self.waiting[k]:
                self._judge(same, data, "llm")
        if by_id:
            raise RuntimeError(f"조건 뽑기 결과에서 {len(by_id)}개가 빠졌어요")

    async def run(self) -> None:
        """저장소에 없던 글만 뽑는다. 끝나면 status done, 묶음이 하나라도 실패하면 failed"""
        if self.status == "done":
            return
        sem = asyncio.Semaphore(self.parallel)   # 기다리는 순서대로 들어가서 앞 묶음이 먼저 돈다

        async def one(chunk):
            async with sem:
                try:
                    await self._ask(chunk)
                except Exception as e:  # noqa: BLE001 — 묶음 하나가 실패해도 나머지는 끝까지 돌린다
                    self.errors.append(str(e))
                self.done_calls += 1
                if self.first_at is None:
                    self.first_at = time.monotonic()

        await asyncio.gather(*(one(c) for c in self.chunks))
        self.finished_at = time.monotonic()
        self.status = "failed" if self.errors else "done"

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
        now = self.finished_at or time.monotonic()
        return {
            "status": self.status,
            "error": f"조건 뽑기에 실패했어요: {self.errors[0]}" if self.status == "failed" else None,
            "region": regions.get(self.profile["region"])["name"], "people": self.people(), "other_target": other,
            "searched": len(self.rows), "judged": len(self.verdicts), "counts": counts, "items": items,
            "depends": {k: n for k, n in depends.items() if n}, "depend_labels": judge.DEPENDS,
            "cache_hits": self.cache_hits, "llm_calls": len(self.chunks), "done_calls": self.done_calls,
            "first_seconds": round(self.first_at - self.started, 1) if self.first_at else None,
            "seconds": round(now - self.started, 1),
            "cost_usd": round(self.cost, 4), "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
        }

    def trace(self, benefit_id: str) -> dict | None:
        """판정 과정: 원문 → 뽑은 조건(저장됨 · LLM, 글 해시) → 조건마다 충족/불충족/모름 → 최종. 판정 안 한 서비스면 None"""
        v = self.verdicts.get(benefit_id)
        s = store.by_id.get(benefit_id)
        if v is None or s is None:
            return None
        src = self.sources[benefit_id]
        return {"id": benefit_id, "name": s.get("서비스명"), "target": s.get("지원대상"), "criteria": s.get("선정기준"),
                "verdict": v["verdict"], "reason": v["reason"], "perks": v["perks"], "depends": v["depends"],
                "source": src["source"], "hash": src["hash"][:12], "lines": src["lines"],
                "for": judge.FOR_LABELS[src["for"]], "person": v["person"],
                "steps": judge.explain(judge.context(self.profile, src["person"]), src["lines"]) if src["person"] else []}


# ---- 작업 보관 ----

_jobs: dict[str, Job] = {}
_by_key: dict[str, str] = {}
_tasks: set[asyncio.Task] = set()   # 돌고 있는 작업이 가비지 컬렉션되지 않게 잡아 둔다


def _clean() -> None:
    """1시간 지난 작업을 지운다"""
    now = time.monotonic()
    for jid in [j for j, job in _jobs.items() if now - job.started > TTL]:
        del _jobs[jid]
    for key in [k for k, jid in _by_key.items() if jid not in _jobs]:
        del _by_key[key]


def start(profile: dict, services: list[dict]) -> tuple[str, Job]:
    """판정을 시작하고 (작업 id, 작업) 을 돌려준다. 같은 상황의 작업이 있으면 그것 (실패한 것은 새로).
    services: 이 지역에서 볼 서비스 (store.load)"""
    _clean()
    key = hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    jid = _by_key.get(key)
    if jid in _jobs and _jobs[jid].status != "failed":
        return jid, _jobs[jid]
    job = Job(profile, services)
    jid = uuid.uuid4().hex[:12]
    _jobs[jid], _by_key[key] = job, jid
    if job.status == "running":           # 저장된 조건만으로 다 판정했으면 돌릴 게 없다
        task = asyncio.create_task(job.run())
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return jid, job


def get(job_id: str) -> Job | None:
    """작업 id 로 찾는다. 없거나 1시간 지났으면 None"""
    return _jobs.get(job_id)
