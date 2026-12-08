"""판정 작업을 백그라운드로 돌리고 id 로 찾는다 (메모리에만, api 를 다시 켜면 사라짐).

같은 상황(profile)으로 1시간 안에 다시 오면 새로 판단하지 않고 같은 작업을 돌려준다.
"""
import asyncio
import hashlib
import os
import json
import time
import uuid

from api.app.selectors import ExtractJudging, Judging, RuleJudging

# llm: LLM 이 조건을 뽑고(저장해 다시 씀) 룰로 판정 (기본) · rules: 정규식 뽑기 + 룰 판정 · ai: AI 가 바로 판정(예전)
MODE = os.environ.get("JUDGE_MODE", "llm")
CLASSES = {"llm": ExtractJudging, "rules": RuleJudging, "ai": Judging}

TTL = 60 * 60

_jobs: dict[str, Judging] = {}
_by_key: dict[str, str] = {}
_tasks: set[asyncio.Task] = set()   # 돌고 있는 작업이 가비지 컬렉션되지 않게 잡아 둔다


def _clean() -> None:
    """1시간 지난 작업을 지운다"""
    now = time.monotonic()
    for jid in [j for j, job in _jobs.items() if now - job.started > TTL]:
        del _jobs[jid]
    for key in [k for k, jid in _by_key.items() if jid not in _jobs]:
        del _by_key[key]


def start(profile: dict, base_job: str | None = None) -> tuple[str, Judging]:
    """판단을 시작하고 (작업 id, 작업) 을 돌려준다. 같은 상황의 작업이 있으면 그것(실패한 것은 새로).
    base_job 이 끝난 작업이면 그 결과에서 불확실한 것만 다시 판단한다 (없거나 안 끝났으면 처음부터)"""
    _clean()
    key = hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    jid = _by_key.get(key)
    if jid in _jobs and _jobs[jid].status != "failed":
        return jid, _jobs[jid]
    base = _jobs.get(base_job) if base_job else None
    job = CLASSES.get(MODE, ExtractJudging)(profile, base=base if base and base.status == "done" else None)
    jid = uuid.uuid4().hex[:12]
    _jobs[jid], _by_key[key] = job, jid
    if isinstance(job, RuleJudging):
        job.run_now()                     # 룰 판정은 바로 끝나서 응답에 결과가 다 들어간다
    if job.status != "running":           # 저장된 조건만으로 다 판정했으면 돌릴 게 없다
        return jid, job
    task = asyncio.create_task(job.run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return jid, job


def get(job_id: str) -> Judging | None:
    """작업 id 로 찾는다. 없거나 1시간 지났으면 None"""
    return _jobs.get(job_id)
