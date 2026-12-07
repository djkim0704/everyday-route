"""예시 상황 3개로 조건 거르기(benefit_search)를 실행해 본다. AI 는 부르지 않는다.

사용: python api/scripts/try_search.py   (프로젝트 폴더에서)
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api import selectors, store  # noqa: E402

EXAMPLES = [
    ("광진구 · 28세 남 · 1인가구 · 구직 중 · 무주택 · 최근 전입 · 중위소득 50% 이하",
     {"district": "광진구", "age": 28, "sex": "M", "income": "JA0201",
      "codes": ["JA0404", "JA0412", "JA0413", "JA0327"]}),
    ("송파구 · 33세 여 · 임신 중 · 직장인 · 무주택 · 중위소득 101~200%",
     {"district": "송파구", "age": 33, "sex": "F", "income": "JA0204", "codes": ["JA0302", "JA0326", "JA0412"]}),
    ("강동구 · 72세 여 · 1인가구 · 중위소득 50% 이하",
     {"district": "강동구", "age": 72, "sex": "F", "income": "JA0201", "codes": ["JA0404"]}),
]

if __name__ == "__main__":
    store.load()
    for label, profile in EXAMPLES:
        r = selectors.benefit_search(profile=profile)
        print(f"\n■ {label}\n  {r['total']}개 (그중 서울시·자치구 {r['local_total']}개)")
        for i in [i for i in r["items"] if i["is_local"]][:5]:
            print(f"   · [{i['org']}] {i['name']}")
