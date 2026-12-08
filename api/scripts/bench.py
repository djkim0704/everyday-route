"""판정 하네스: 예시 상황(bench/cases.json)으로 판정을 돌려 시간·호출·비용·토큰을 재고, 기준 결과와 판정을 비교한다.

사용 (프로젝트 폴더에서):
  python api/scripts/bench.py --save-baseline            지금 설정으로 돌려 기준 결과(bench/baseline.json)로 저장
  python api/scripts/bench.py --chunk 30 --label c30      설정을 바꿔 돌리고 기준과 비교
  python api/scripts/bench.py --cases songpa-33-pregnant  예시 일부만
  python api/scripts/bench.py --label x                    저장된 조건은 다시 쓰고 없는 것만 뽑기
  python api/scripts/bench.py --cache refresh --label x    저장된 것을 안 읽고 새로 뽑기 (시간 · 비용 재기)

설정: --first(첫 묶음 크기) --chunk(묶음 크기) --parallel(동시 실행 수) --model --effort. 안 주면 api 기본값.
예시는 하나씩 차례로 돌린다 (동시에 돌리면 서로 시간에 끼어들어서).
결과는 실행마다 bench/runs/<시각>_<label>.json 에 남는다 (git 에는 안 올림).
기준 결과는 LLM 이 뽑은 조건으로 판정한 것이라 새로 뽑으면 100% 같지는 않다 (Haiku 뽑기가 조금씩 흔들림).
사람이 확인한 정답으로 바꾸려면 baseline.json 의 verdicts 를 고치면 된다.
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
from api.app import ai, jobs, store  # noqa: E402

BENCH = ROOT / "bench"
POSITIVE = {"해당"}   # 화면에 보이는 판정 (judge.YES_VERDICT)


def _config(args) -> dict:
    """이번 실행의 설정 (안 준 값은 api 기본값으로 채워 기록)"""
    chunk = args.chunk or jobs.EXTRACT_CHUNK
    return {"cache": args.cache, "first": args.first if args.first is not None else jobs.FIRST_CHUNK,
            "chunk": chunk, "parallel": args.parallel or jobs.PARALLEL,
            "model": args.model or ai.MODEL, "effort": args.effort or ai.EFFORT}


async def run_case(case: dict, cfg: dict) -> dict:
    """예시 하나를 판정하고 측정 값과 판정(id → [판정, 이유])을 돌려준다"""
    job = jobs.Job(case["profile"], await store.load(case["profile"]["region"]), cache_mode=cfg["cache"], first=cfg["first"], size=cfg["chunk"],
                   parallel=cfg["parallel"], model=cfg["model"], effort=cfg["effort"])
    await job.run()
    v = job.view()
    metrics = {k: v.get(k) for k in ("status", "cache_hits", "searched", "llm_calls", "first_seconds", "seconds",
                                     "cost_usd", "tokens_in", "tokens_out", "counts")}
    return {"id": case["id"], "label": case["label"], **metrics, "errors": job.errors,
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
    head = f"{'예시':<32} {'거름':>4} {'호출':>5} {'첫 결과':>7} {'전체':>6} {'비용':>8} {'입력tok':>8} {'출력tok':>8}  해당/안됨"
    print(head + "\n" + "-" * len(head))
    for r in results:
        c = r["counts"]
        calls = f"{r['llm_calls']}" + (f"!{len(r['errors'])}" if r["errors"] else "")
        first = "-" if r["first_seconds"] is None else f"{r['first_seconds']}s"
        print(f"{r['id']:<32} {r['searched']:>4} {calls:>5} {first:>7} {r['seconds']:>5}s "
              f"${r['cost_usd']:<7} {r['tokens_in']:>8} {r['tokens_out']:>8}  "
              f"{c['해당']}/{c['해당 안 됨']}")
    total = lambda k: round(sum(r[k] for r in results), 4)  # noqa: E731
    print(f"{'합계':<32} {'':>4} {'':>5} {'':>7} {total('seconds'):>5}s ${total('cost_usd'):<7} "
          f"{total('tokens_in'):>8} {total('tokens_out'):>8}")
    for r in results:
        print(f"  · {r['id']} 저장된 조건 {r['cache_hits']}개 · 새로 판정 {len(r['verdicts']) - r['cache_hits']}개")
        for e in r["errors"][:3]:
            print(f"  ! {r['id']} 실패한 호출: {e[:200]}")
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
    p.add_argument("--cache", choices=["use", "refresh"], default="use",
                   help="use 저장된 조건을 씀 · refresh 저장된 것을 안 읽고 새로 뽑아 덮어씀 (뽑기 시간 · 비용을 잴 때)")
    p.add_argument("--first", type=int)
    p.add_argument("--chunk", type=int)
    p.add_argument("--parallel", type=int)
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--label", default="run")
    p.add_argument("--baseline", default=str(BENCH / "baseline.json"))
    p.add_argument("--save-baseline", action="store_true", help="이번 결과를 기준 결과로 저장 (비교는 안 함)")
    args = p.parse_args()

    cases = json.loads((BENCH / "cases.json").read_text())
    if args.cases:
        want = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in want]
    cfg = _config(args)
    print(f"설정 {cfg}, 예시 {len(cases)}개\n")

    started = time.monotonic()
    results = []
    for c in cases:
        results.append(await run_case(c, cfg))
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
