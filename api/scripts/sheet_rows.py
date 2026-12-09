"""보정표에 넣을 다음 서비스 N개를 CSV 로 뽑는다 (구글 시트 '보정' 탭에 가져오기 → 사람이 조건을 채움).

고르는 것: 전국 서비스 중 개인 · 가구 대상 현금 · 융자 · 장학금이고 정부24 지원조건 코드가 대상 · 가구를 제한하지 않는 것('코드로는 누구나'),
조회수 많은 것부터, api/app/rules/corrections.csv 에 이미 있는 서비스ID 와 원문(지원대상 · 선정기준)이 같은 것은 뺀다.
원문은 시트에서 읽기 좋게 400자까지만 (전체는 정부24 링크).

사용 (프로젝트 폴더에서, 정부24 키가 필요):
  uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/sheet_rows.py --count 100 --out 다음.csv
시트에서: 파일 → 가져오기 → 업로드 → '현재 시트에 행 추가'. 다 채우면 보정 탭을 CSV 로 내려받아 corrections.csv 에 덮어쓴다.
"""
import argparse
import asyncio
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api.app import correct, search, store  # noqa: E402

CUT = 400


def code_open(codes: dict) -> bool:
    """지원조건 코드가 대상 · 가구를 제한하지 않음 (코드가 없거나 '해당사항없음'이 Y) — 글로만 조건을 알 수 있는 서비스"""
    for group, none in ((search.GROUP_TARGET, search.TARGET_NONE), (search.GROUP_HOUSE, search.HOUSE_NONE)):
        if any(codes.get(k) == "Y" for k in group) and codes.get(none) != "Y":
            return False
    return True


def _text(t: str | None) -> str:
    t = re.sub(r"[ \t]+", " ", re.sub(r"\r\n?", "\n", (t or "").strip()))
    return t if len(t) <= CUT else t[:CUT] + " …"


def _known() -> set[str]:
    """corrections.csv 에 이미 있는 서비스ID (정리함 체크와 상관없이)"""
    if not correct.PATH.exists():
        return set()
    with correct.PATH.open(encoding="utf-8-sig", newline="") as f:
        return {(r.get("서비스ID") or "").strip() for r in csv.DictReader(f)}


async def pick(count: int) -> list[list]:
    services = await store.load_all()
    ids = _known()
    texts = {(store.by_id[i].get("지원대상"), store.by_id[i].get("선정기준")) for i in ids if i in store.by_id}
    rows = []
    for s in sorted(services, key=lambda s: -int(s.get("조회수") or 0)):
        text = (s.get("지원대상"), s.get("선정기준"))
        if (s["서비스ID"] in ids or text in texts or not search._user_type_ok(s) or not search._cash_ok(s)
                or not code_open(store.conditions.get(s["서비스ID"]) or {})):
            continue
        texts.add(text)
        rows.append([s["서비스ID"], s.get("서비스명"), s.get("소관기관명") or "", int(s.get("조회수") or 0),
                     _text(s.get("지원대상")), _text(s.get("선정기준")) or "-",
                     f"https://www.gov.kr/portal/rcvfvrSvc/dtlEx/{s['서비스ID']}"] + [""] * 10)
        if len(rows) == count:
            break
    return rows


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--count", type=int, default=100)
    p.add_argument("--out", required=True, help="쓸 CSV 파일")
    args = p.parse_args()
    rows = asyncio.run(pick(args.count))
    with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    print(f"{len(rows)}개 → {args.out} (첫 줄 없이 바로 행, 시트에 '행 추가'로 가져오기)")


if __name__ == "__main__":
    main()
