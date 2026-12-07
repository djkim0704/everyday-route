"""data/app.db 를 읽어 메모리에 올려 둔다. (서비스 1만여 개라 통째로 둬도 가볍다)"""
import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "app.db"

services: list[dict] = []          # 공공서비스 목록 (API 원본 그대로)
by_id: dict[str, dict] = {}        # 서비스ID → 서비스
conditions: dict[str, dict] = {}   # 서비스ID → 지원조건 코드


def load():
    """app.db 의 서비스·지원조건을 읽어 services, by_id, conditions 를 채운다 (서버 시작 때 한 번)"""
    con = sqlite3.connect(DB_PATH)
    services[:] = [json.loads(r[0]) for r in con.execute("SELECT raw FROM services")]
    conditions.clear()
    conditions.update({cid: json.loads(raw) for cid, raw in con.execute("SELECT id, raw FROM conditions")})
    con.close()
    by_id.clear()
    by_id.update({s["서비스ID"]: s for s in services})
