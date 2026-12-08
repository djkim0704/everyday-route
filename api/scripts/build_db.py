"""data/raw/ 원본으로 data/app.db(SQLite)를 새로 만든다.

1. 임시 파일에 api/app/migrations/*.sql 을 번호 순서대로 적용 (schema_version 에 기록)
2. 원본으로 표 채우기: services · conditions · details (serviceList.json, supportConditions.json, serviceDetail.json)
                      places (places/places.json ← fetch_places.py)
3. 확인: 개수, 좌표가 서울 동쪽 범위 안인지. 하나라도 실패하면 기존 app.db 는 그대로 둔다.
4. 통과하면 app.db 로 바꿔치기

사용: python api/scripts/build_db.py   (프로젝트 폴더에서)
"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RAW = DATA / "raw"
MIGRATIONS = ROOT / "api" / "app" / "migrations"
DB_PATH = DATA / "app.db"

# 광진 · 송파 · 강동 + 담당 지사가 있는 성동구까지 들어가는 범위 (위도, 경도)
LAT_RANGE, LNG_RANGE = (37.46, 37.60), (127.02, 127.20)


def migrate(con):
    con.execute("CREATE TABLE schema_version (version TEXT PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    for f in sorted(MIGRATIONS.glob("*.sql")):
        con.executescript(f.read_text(encoding="utf-8"))
        con.execute("INSERT INTO schema_version (version) VALUES (?)", (f.stem,))
        print(f"  적용 {f.name}")


def fill(con):
    services = json.load(open(RAW / "serviceList.json", encoding="utf-8"))
    conds = json.load(open(RAW / "supportConditions.json", encoding="utf-8"))
    con.executemany(
        "INSERT INTO services VALUES (?,?,?,?,?,?,?,?)",
        [(s["서비스ID"], s.get("서비스명"), s.get("소관기관명"), s.get("소관기관유형"), s.get("소관기관코드"),
          s.get("사용자구분"), s.get("수정일시"), json.dumps(s, ensure_ascii=False)) for s in services],
    )
    con.executemany("INSERT INTO conditions VALUES (?,?)",
                    [(c["서비스ID"], json.dumps(c, ensure_ascii=False)) for c in conds])

    detail_file = RAW / "serviceDetail.json"
    if not detail_file.exists():
        raise SystemExit(f"{detail_file} 가 없습니다. 먼저 python api/scripts/fetch_all.py")
    details = json.load(open(detail_file, encoding="utf-8"))
    clean = lambda v: (v or "").strip() or None  # noqa: E731
    con.executemany(
        "INSERT INTO details VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(d["서비스ID"], clean(d.get("구비서류")), clean(d.get("본인확인필요구비서류")), clean(d.get("공무원확인구비서류")),
          clean(d.get("온라인신청사이트URL")), clean(d.get("문의처")), clean(d.get("법령")), clean(d.get("자치법규")),
          clean(d.get("행정규칙")), json.dumps(d, ensure_ascii=False)) for d in details],
    )

    places_file = RAW / "places" / "places.json"
    if not places_file.exists():
        raise SystemExit(f"{places_file} 가 없습니다. 먼저 python api/scripts/fetch_places.py")
    places = json.load(open(places_file, encoding="utf-8"))
    con.executemany(
        """INSERT INTO places (kind, district, dong, name, address, phone, area, lat, lng, accuracy, source)
           VALUES (:kind, :district, :dong, :name, :address, :phone, :area, :lat, :lng, :accuracy, :source)""",
        places,
    )


def check(con):
    errors = []
    n_services = con.execute("SELECT count(*) FROM services").fetchone()[0]
    n_conds = con.execute("SELECT count(*) FROM conditions").fetchone()[0]
    n_details = con.execute("SELECT count(*) FROM details").fetchone()[0]
    if n_services < 1000 or n_conds < 1000 or n_details < 1000:
        errors.append(f"공공서비스가 너무 적음: services {n_services}, conditions {n_conds}, details {n_details}")

    out = con.execute(
        "SELECT name, lat, lng FROM places WHERE lat NOT BETWEEN ? AND ? OR lng NOT BETWEEN ? AND ?",
        (*LAT_RANGE, *LNG_RANGE)).fetchall()
    errors += [f"좌표가 범위 밖: {n} ({lat}, {lng})" for n, lat, lng in out]

    need = {("주민센터", "광진구"): 15, ("주민센터", "강동구"): 19, ("주민센터", "송파구"): 27}
    for d in ("광진구", "송파구", "강동구"):
        need[("구청", d)] = need[("보건소", d)] = 1
    got = dict(((k, d), n) for k, d, n in con.execute("SELECT kind, district, count(*) FROM places GROUP BY kind, district"))
    errors += [f"{d} {k}: {n}곳이어야 하는데 {got.get((k, d), 0)}곳" for (k, d), n in need.items() if got.get((k, d), 0) != n]
    for kind in ("고용센터", "건보지사", "연금지사"):
        for d in ("광진구", "송파구", "강동구"):
            if not con.execute("SELECT 1 FROM places WHERE kind = ? AND area LIKE ?", (kind, f"%{d}%")).fetchone():
                errors.append(f"{d} 담당 {kind} 없음")

    print(f"  services {n_services}, conditions {n_conds}, details {n_details}")
    print("  places:")
    for kind, d, n, street in con.execute(
            "SELECT kind, district, count(*), sum(accuracy = 'street') FROM places GROUP BY kind, district ORDER BY kind, district"):
        print(f"    {kind:5s} {d:4s} {n:3d}곳" + (f"  (그중 근처 좌표 {street}곳)" if street else ""))
    return errors


def main():
    tmp = DB_PATH.with_suffix(".db.tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        migrate(con)
        fill(con)
        con.commit()
        errors = check(con)
    finally:
        con.close()
    if errors:
        tmp.unlink(missing_ok=True)
        print("\n확인 실패 — 기존 app.db 를 그대로 둡니다:")
        for e in errors:
            print("  -", e)
        sys.exit(1)
    tmp.replace(DB_PATH)
    print(f"{DB_PATH} 완료")


if __name__ == "__main__":
    main()
