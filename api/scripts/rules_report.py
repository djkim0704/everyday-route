"""정규식 룰 보고서 (JUDGE_MODE=rules · LLM 실패 때 쓰는 뽑기): 다음에 어떤 룰을 더할지 찾는다. AI 를 부르지 않는다.

  1. 뽑기 범위: 세 구 범위 서비스 중 조건을 하나라도 뽑은 비율, 조건 종류별 개수
  2. 못 뽑은 서비스: 조회수 순 (룰로 못 바꾼 글이 무엇인지)
  3. 빠뜨림: AI 기준(bench/baseline.json)은 해당 · 아마 해당인데 룰은 해당 안 됨 → 어떤 조건 · 줄 때문인지

사용 (프로젝트 폴더에서):
  python3 api/scripts/rules_report.py               전부
  python3 api/scripts/rules_report.py --top 30      목록 길이
  python3 api/scripts/rules_report.py --part miss   한 부분만 (scope | unmatched | miss)
"""
import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api.app import extract, judge, selectors, store  # noqa: E402


_cache: dict[str, list] = {}


def _ex(s: dict) -> list:
    """정규식 뽑기 (한 번 뽑은 건 다시 씀)"""
    if s["서비스ID"] not in _cache:
        _cache[s["서비스ID"]] = extract.extract(s)
    return _cache[s["서비스ID"]]


def scope_services() -> list[dict]:
    """세 구 사용자가 받을 수 있는 범위 (지역 · 사용자구분만 거른 것)"""
    return [s for s in store.services
            if any(selectors._region_ok(s, g) for g in selectors.DISTRICTS) and selectors._user_type_ok(s)]


def report_scope(scope: list[dict]) -> None:
    has = [s for s in scope if any(l["conds"] or l.get("open") for l in _ex(s))]
    print(f"■ 뽑기 범위: {len(has)}/{len(scope)} ({100 * len(has) // len(scope)}%) 서비스에서 조건을 뽑음")
    by = collections.Counter(t for s in scope for t in {c["type"] for l in _ex(s) for c in l["conds"]})
    print("  " + " · ".join(f"{t} {n}" for t, n in by.most_common()))


def report_unmatched(scope: list[dict], top: int) -> None:
    none = [s for s in scope if not any(l["conds"] or l.get("open") for l in _ex(s))]
    none.sort(key=lambda s: -(s.get("조회수") or 0))
    print(f"\n■ 못 뽑은 서비스 {len(none)}개 (조회수 순 {top}개)")
    for s in none[:top]:
        text = " ".join(((s.get("지원대상") or "") + " / " + (s.get("선정기준") or "")).split())
        print(f"  - {s['서비스명']} [{s.get('소관기관명')}]\n      {text[:110]}")


def report_miss(top: int) -> None:
    base_path = ROOT / "bench" / "baseline.json"
    if not base_path.exists():
        print("\n■ 빠뜨림: bench/baseline.json 이 없어 건너뜀")
        return
    base = {c["id"]: c for c in json.loads(base_path.read_text())["cases"]}
    cases = json.loads((ROOT / "bench" / "cases.json").read_text())
    why, examples = collections.Counter(), collections.defaultdict(list)
    for case in cases:
        me, ai = case["profile"], base.get(case["id"], {}).get("verdicts", {})
        for s in selectors._first_filter(me, store.services, store.conditions):
            lines = _ex(s)
            if ai.get(s["서비스ID"], [None])[0] not in ("해당", "아마 해당") or judge.judge(me, lines)["verdict"] != "해당 안 됨":
                continue
            for l in lines:
                if l["preferential"] or l.get("open") or not l["conds"]:
                    continue
                res = [(c, judge.check(c, me)[0]) for c in l["conds"]]
                if judge._combine([r for _, r in res], l["mode"]) == judge.NO:
                    c = next(c for c, r in res if r == judge.NO)
                    key = f"{c['type']}.{c.get('value', '')} ({l['mode']})"
                    why[key] += 1
                    if len(examples[key]) < 3:
                        examples[key].append(f"{s['서비스명']} | {l['text'][:90]}")
                    break
    print(f"\n■ 빠뜨림 {sum(why.values())}개 (AI 기준 해당·아마 해당 → 룰 해당 안 됨), 조건별")
    for key, n in why.most_common(top):
        print(f"  {n:3} {key}")
        for e in examples[key]:
            print(f"        {e}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--top", type=int, default=15)
    p.add_argument("--part", choices=["scope", "unmatched", "miss"])
    args = p.parse_args()
    store.load()
    scope = scope_services()
    if args.part in (None, "scope"):
        report_scope(scope)
    if args.part in (None, "unmatched"):
        report_unmatched(scope, args.top)
    if args.part in (None, "miss"):
        report_miss(args.top)


if __name__ == "__main__":
    main()
