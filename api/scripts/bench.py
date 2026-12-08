"""판정 하네스: 예시 상황(bench/cases.json)을 1차 거르기 → 정리된 조건(저장소)으로 판정하고, 기준 결과와 판정을 비교한다.
LLM 을 부르지 않는다 (조건 정리는 api/scripts/prepare.py). 아직 정리 안 된 서비스는 pending 개수로 나온다.

사용 (프로젝트 폴더에서):
  python api/scripts/bench.py --label x                    돌리고 기준과 비교
  python api/scripts/bench.py --save-baseline            기준 결과(bench/baseline.json)로 저장
  python api/scripts/bench.py --cases songpa-33-pregnant  예시 일부만

결과는 실행마다 bench/runs/<시각>_<label>.json 에 남는다 (git 에는 안 올림).
기준 결과는 정리된 조건으로 판정한 것이다. 사람이 확인한 정답으로 바꾸려면 baseline.json 의 verdicts 를 고치면 된다.
"""
import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api.app import ai, cache, jobs, store  # noqa: E402

BENCH = ROOT / "bench"
POSITIVE = {"해당"}   # 화면에 보이는 판정 (judge.YES_VERDICT)


def _config() -> dict:
    """이번 실행의 설정: 뽑기 버전 · 저장소 크기"""
    return {"extract_version": ai.extract_version(), "saved": cache.stats()["saved"]}


async def run_case(case: dict) -> dict:
    """예시 하나를 판정하고 개수와 판정(id → [판정, 이유])을 돌려준다"""
    services = await store.load(case["profile"]["region"])
    started = time.monotonic()
    job = jobs.Job(case["profile"], services)
    v = job.view()
    return {"id": case["id"], "label": case["label"], "seconds": round(time.monotonic() - started, 2),
            **{k: v[k] for k in ("searched", "judged", "pending", "counts")},
            "verdicts": {sid: [x["verdict"], x["reason"]] for sid, x in job.verdicts.items()}}


def compare(now: dict, base: dict) -> dict:
    """같은 예시의 판정을 기준과 비교한다. 1차 거르기가 바뀌었거나 실패로 판정이 빠졌으면 둘 다 있는 서비스만 비교"""
    a, b = now["verdicts"], base["verdicts"]
    common = [sid for sid in a if sid in b]
    same = sum(1 for sid in common if a[sid][0] == b[sid][0])
    missed = [sid for sid in common if b[sid][0] in POSITIVE and a[sid][0] not in POSITIVE]
    shown = sum(1 for sid in common if (a[sid][0] in POSITIVE) == (b[sid][0] in POSITIVE))
    gained = [sid for sid in common if b[sid][0] not in POSITIVE and a[sid][0] in POSITIVE]
    return {"common": len(common), "agree": round(100 * same / len(common), 1) if common else None,
            "shown_agree": round(100 * shown / len(common), 1) if common else None,
            "missed": missed, "gained": gained,
            "only_now": len(set(a) - set(b)), "only_base": len(set(b) - set(a))}


def _name(sid: str) -> str:
    s = store.by_id.get(sid) or {}
    return f"[{s.get('소관기관명')}] {s.get('서비스명')}"


def report(results: list[dict], base: dict | None) -> None:
    """측정 표와 기준 비교를 출력한다"""
    head = f"{'예시':<32} {'1차':>5} {'판정':>5} {'정리 안 됨':>9} {'시간':>6}  해당/안됨"
    print(head + "\n" + "-" * len(head))
    for r in results:
        c = r["counts"]
        print(f"{r['id']:<32} {r['searched']:>5} {r['judged']:>5} {r['pending']:>9} {r['seconds']:>5}s  "
              f"{c['해당']}/{c['해당 안 됨']}")
    if not base:
        return
    print("\n기준과 비교 (빠뜨림 = 기준 해당 → 지금 해당 아님)")
    by_id = {c["id"]: c for c in base["cases"]}
    for r in results:
        if r["id"] not in by_id:
            print(f"  {r['id']}: 기준에 없음")
            continue
        d = compare(r, by_id[r["id"]])
        extra = f", 1차 거르기 차이 지금만 {d['only_now']} · 기준만 {d['only_base']}" if d["only_now"] or d["only_base"] else ""
        print(f"  {r['id']}: 일치 {d['agree']}% · 화면 표시 일치 {d['shown_agree']}% ({d['common']}개), "
              f"빠뜨림 {len(d['missed'])}, 새로 해당 {len(d['gained'])}{extra}")
        for sid in d["missed"][:5]:
            print(f"     - 빠뜨림 {_name(sid)}")
        for sid in d["gained"][:3]:
            print(f"     + 새로 해당 {_name(sid)}")


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", help="돌릴 예시 id (쉼표로), 안 주면 전부")
    p.add_argument("--label", default="run")
    p.add_argument("--baseline", default=str(BENCH / "baseline.json"))
    p.add_argument("--save-baseline", action="store_true", help="이번 결과를 기준 결과로 저장 (비교는 안 함)")
    args = p.parse_args()

    cases = json.loads((BENCH / "cases.json").read_text())
    if args.cases:
        want = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in want]
    cfg = _config()
    print(f"설정 {cfg}, 예시 {len(cases)}개\n")

    started = time.monotonic()
    results = []
    for c in cases:
        results.append(await run_case(c))
        print(f"  {c['id']} 끝 ({results[-1]['seconds']}초)", flush=True)
    print(f"\n전부 {round(time.monotonic() - started, 1)}초\n")

    base_path = Path(args.baseline)
    base = None if args.save_baseline or not base_path.exists() else json.loads(base_path.read_text())
    report(results, base)

    out = {"at": datetime.now().isoformat(timespec="seconds"), "label": args.label, "config": cfg, "cases": results}
    runs = BENCH / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    run_path = runs / f"{datetime.now():%Y%m%d-%H%M%S}_{args.label}.json"
    run_path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"\n저장 {run_path.relative_to(ROOT)}")
    if args.save_baseline:
        base_path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
        print(f"기준 결과로 저장 {base_path.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
