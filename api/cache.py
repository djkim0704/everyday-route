"""LLM 이 뽑은 조건 저장소 (data/extract_cache.db, sqlite). api 를 다시 켜도, DB 를 다시 만들어도 남는다.

키 = sha256(뽑기 버전 + 지원대상 · 선정기준 · 신청방법 · 접수기관 · 소관기관명). 값 = {lines, places}. 그래서
  - 글이 같은 서비스는 한 번만 뽑는다 (서비스가 달라도 글이 같으면 같은 결과)
  - 서비스 글이 바뀌면 키가 바뀌어 그 서비스만 다시 뽑는다
  - extract.json 의 뽑기 기준이나 모델이 바뀌면(ai.extract_version) 모두 다시 뽑는다
"""
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

PATH = Path(os.environ.get("EXTRACT_CACHE") or Path(__file__).resolve().parent.parent / "data" / "extract_cache.db")


def _con() -> sqlite3.Connection:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(PATH)
    con.execute("CREATE TABLE IF NOT EXISTS extractions (hash TEXT PRIMARY KEY, service_id TEXT, version TEXT,"
                " lines TEXT NOT NULL, created_at REAL)")
    return con


def key(service: dict, version: str) -> str:
    """서비스 글 + 뽑기 버전 → 해시"""
    fields = ("지원대상", "선정기준", "신청방법", "접수기관", "소관기관명")
    text = "\n".join([version] + [service.get(f) or "" for f in fields])
    return hashlib.sha256(text.encode()).hexdigest()


def get_many(keys: set[str]) -> dict[str, dict]:
    """저장된 것만 {해시: {lines, places}}"""
    if not keys:
        return {}
    con, out, ks = _con(), {}, list(keys)
    for i in range(0, len(ks), 500):
        part = ks[i:i + 500]
        q = f"SELECT hash, lines FROM extractions WHERE hash IN ({','.join('?' * len(part))})"
        out.update({h: json.loads(lines) for h, lines in con.execute(q, part)})
    con.close()
    return out


def put(k: str, service_id: str, version: str, data: dict) -> None:
    con = _con()
    with con:
        con.execute("INSERT OR REPLACE INTO extractions VALUES (?, ?, ?, ?, ?)",
                    (k, service_id, version, json.dumps(data, ensure_ascii=False), time.time()))
    con.close()


def stats() -> dict:
    con = _con()
    n, versions = con.execute("SELECT COUNT(*), COUNT(DISTINCT version) FROM extractions").fetchone()
    con.close()
    return {"saved": n, "versions": versions}
