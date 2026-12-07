"""공공서비스 API에서 전체 목록 · 지원조건 · 상세(구비서류 · 신청 사이트 · 법령 · 자치법규)를 받아 data/raw/ 에 저장한다.

사용: python api/scripts/fetch_all.py   (프로젝트 폴더에서, DATA_GO_KR_KEY 는 환경변수나 .env)
"""
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"


def load_key():
    """공공데이터포털 키: 환경변수 DATA_GO_KR_KEY, 없으면 .env"""
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key and (ROOT / ".env").exists():
        for line in open(ROOT / ".env"):
            if line.startswith("DATA_GO_KR_KEY="):
                key = line.split("=", 1)[1].strip().strip("\"'")
    if not key:
        raise SystemExit("DATA_GO_KR_KEY 가 없습니다 (.env 확인)")
    return key


def get(key, ep, page, per):
    """엔드포인트 한 쪽 (1,000개씩)"""
    q = urllib.parse.urlencode({"serviceKey": key, "page": page, "perPage": per})
    with urllib.request.urlopen(f"https://api.odcloud.kr/api/gov24/v3/{ep}?{q}", timeout=90) as r:
        return json.load(r)


if __name__ == "__main__":
    key = load_key()
    RAW.mkdir(parents=True, exist_ok=True)
    for ep in ["serviceList", "supportConditions", "serviceDetail"]:
        rows, page, t = [], 1, time.time()
        while True:
            d = get(key, ep, page, 1000)
            rows += d["data"]
            if len(rows) >= d["totalCount"] or not d["data"]:
                break
            page += 1
        json.dump(rows, open(RAW / f"{ep}.json", "w"), ensure_ascii=False)
        print(f"{ep}: {len(rows)}개, {page}번 호출, {time.time() - t:.1f}초")
