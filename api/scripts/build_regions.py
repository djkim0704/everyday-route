"""지역 표(api/app/regions.json)를 정부24 공공서비스 목록에서 만든다. 시도 · 시군구가 바뀌었을 때(통합 · 이름 변경) 다시 돌린다.

사용 (프로젝트 폴더에서):  uv run --no-project --with httpx --env-file .env python api/scripts/build_regions.py

serviceList 전체(약 1만 개, 1000개씩 11번)를 받아 소관기관유형이 광역시도 · 교육청 · 시군구인 기관의 코드와 이름을 모은다.
시군구 이름은 '서울특별시 광진구'처럼 시도 이름으로 시작하므로 그것으로 시도에 묶고, 교육청은 '<시도>교육청' 이름으로 붙인다.
세종 · 제주처럼 시군구 코드가 없는 시도는 시군구 목록이 비어 있다 (시도 자체를 고른다).
산하 기관(지방공기업 · 출연기관)은 자기가 속한 시도 · 시군구의 코드를 쓰므로 따로 적지 않는다.
"""
import json
import os
import sys
from pathlib import Path

import httpx

URL = "https://api.odcloud.kr/api/gov24/v3/serviceList"
OUT = Path(__file__).resolve().parents[2] / "api" / "app" / "regions.json"
# 드롭다운 시도 순서 (흔히 쓰는 순서, 이름 앞부분으로 맞춤). 여기 없는 새 시도는 맨 뒤에 이름 순으로
ORDER = ["서울", "부산", "대구", "인천", "광주", "전남광주", "대전", "울산", "세종", "경기", "강원", "충청북", "충청남",
         "전북", "전라북", "전라남", "경상북", "경상남", "제주"]


def _rank(name: str) -> tuple[int, str]:
    hits = [i for i, w in enumerate(ORDER) if name.startswith(w)]
    return (max(hits, key=lambda i: len(ORDER[i])) if hits else len(ORDER), name)


def fetch_all() -> list[dict]:
    rows, page = [], 1
    with httpx.Client(timeout=30) as c:
        while True:
            r = c.get(URL, params={"serviceKey": os.environ["DATA_GO_KR_KEY"], "page": page, "perPage": 1000})
            r.raise_for_status()
            d = r.json()
            rows += d["data"]
            if not d["data"] or len(rows) >= d["totalCount"]:
                return rows
            page += 1


def build(rows: list[dict]) -> list[dict]:
    """[{code, name, edu, sigungu: [{code, name}]}] 시도는 ORDER 순, 시군구는 코드 순"""
    orgs = {kind: {} for kind in ("광역시도", "교육청", "시군구")}
    for r in rows:
        if r["소관기관유형"] in orgs:
            orgs[r["소관기관유형"]][r["소관기관코드"]] = r["소관기관명"]
    edu = {name: code for code, name in orgs["교육청"].items()}
    out = []
    for code, name in sorted(orgs["광역시도"].items(), key=lambda x: _rank(x[1])):
        sigungu = [{"code": c, "name": n.removeprefix(name + " ")}
                   for c, n in sorted(orgs["시군구"].items()) if n.startswith(name + " ")]
        out.append({"code": code, "name": name, "edu": edu.get(name + "교육청"), "sigungu": sigungu})
    placed = sum(len(s["sigungu"]) for s in out)
    if placed != len(orgs["시군구"]):
        left = sorted(n for n in orgs["시군구"].values() if not any(n.startswith(s["name"] + " ") for s in out))
        sys.exit(f"시도에 묶이지 않은 시군구: {left}")
    return out


def main() -> None:
    sido = build(fetch_all())
    lines = []
    for x in sido:
        gu = ",\n".join("   " + json.dumps(g, ensure_ascii=False) for g in x["sigungu"])
        head = json.dumps({k: x[k] for k in ("code", "name", "edu")}, ensure_ascii=False)[:-1]
        lines.append(f'  {head}, "sigungu": [' + (f"\n{gu}]" if gu else "]") + "}")
    OUT.write_text('{"_설명": "정부24 소관기관코드로 만든 지역 표. api/scripts/build_regions.py 가 만든다 (손으로 고치지 않음)",\n'
                   ' "sido": [\n' + ",\n".join(lines) + "\n]}\n", encoding="utf-8")
    print(f"{OUT.name}: 시도 {len(sido)} · 시군구 {sum(len(s['sigungu']) for s in sido)} · "
          f"교육청 없는 시도 {[s['name'] for s in sido if not s['edu']]} · 시군구 없는 시도 {[s['name'] for s in sido if not s['sigungu']]}")


if __name__ == "__main__":
    main()
