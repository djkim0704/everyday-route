"""data/app.db 를 읽어 메모리에 올려 둔다. (서비스 1만여 개라 통째로 둬도 가볍다)"""
import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "app.db"

services: list[dict] = []          # 공공서비스 목록 (API 원본 그대로)
by_id: dict[str, dict] = {}        # 서비스ID → 서비스
conditions: dict[str, dict] = {}   # 서비스ID → 지원조건 코드
details: dict[str, dict] = {}      # 서비스ID → 상세 (docs · docs_self · docs_official · apply_url · contact · laws · local_laws · rules)


def load():
    """app.db 의 서비스·지원조건·상세를 읽어 services, by_id, conditions, details 를 채운다 (서버 시작 때 한 번)"""
    con = sqlite3.connect(DB_PATH)
    services[:] = [json.loads(r[0]) for r in con.execute("SELECT raw FROM services")]
    conditions.clear()
    conditions.update({cid: json.loads(raw) for cid, raw in con.execute("SELECT id, raw FROM conditions")})
    con.row_factory = sqlite3.Row
    details.clear()
    details.update({r["id"]: {k: r[k] for k in r.keys() if k not in ("id", "raw")}
                    for r in con.execute("SELECT * FROM details")})
    con.close()
    by_id.clear()
    by_id.update({s["서비스ID"]: s for s in services})

