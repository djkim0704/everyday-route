"""AI 판단 하네스: 예시 상황(bench/cases.json)으로 판단을 돌려 시간·호출·비용·토큰을 재고, 기준 결과와 판정을 비교한다.

사용 (프로젝트 폴더에서):
  python api/scripts/bench.py --save-baseline            지금 설정으로 돌려 기준 결과(bench/baseline.json)로 저장
  python api/scripts/bench.py --chunk 30 --label c30      설정을 바꿔 돌리고 기준과 비교
  python api/scripts/bench.py --cases songpa-33-pregnant  예시 일부만
  python api/scripts/bench.py --label x                    LLM 뽑기 + 룰 판정 (저장된 조건은 다시 씀)
  python api/scripts/bench.py --cache refresh --label x    저장된 것을 안 읽고 새로 뽑기 (시간 · 비용 재기)
  python api/scripts/bench.py --mode rules --label r1       정규식 뽑기 + 룰 판정 (AI 안 부름, 몇 초)
  python api/scripts/bench.py --mode ai --label a1          예전 AI 바로 판정

설정: --first(첫 묶음 크기) --chunk(묶음 크기) --parallel(동시 실행 수) --model --effort. 안 주면 api 기본값.
예시는 하나씩 차례로 돌린다 (동시에 돌리면 서로 시간에 끼어들어서).
결과는 실행마다 bench/runs/<시각>_<label>.json 에 남는다 (git 에는 안 올림).
기준 결과는 AI 판정 그대로라 같은 설정으로 다시 돌려도 100% 같지는 않다 (Haiku 도 판정이 조금씩 흔들림).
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
from api.app import ai, selectors, store  # noqa: E402

BENCH = ROOT / "bench"
POSITIVE = {"해당", "아마 해당"}


def _config(args) -> dict:
    """이번 실행의 설정 (안 준 값은 api 기본값으로 채워 기록)"""
    if args.mode == "rules":
        return {"mode": "rules"}
    chunk = args.chunk or (selectors.EXTRACT_CHUNK if args.mode == "llm" else selectors.JUDGE_CHUNK)
    first = args.first if args.first is not None else (chunk if args.mode == "llm" else selectors.FIRST_CHUNK)
    return {"mode": args.mode, "cache": args.cache, "first": first,
            "chunk": chunk, "parallel": args.parallel or selectors.JUDGE_PARALLEL,
            "model": args.model or ai.MODEL, "effort": args.effort or ai.EFFORT}


async def run_case(case: dict, cfg: dict) -> dict:
    """예시 하나를 판단하고 측정 값과 판정(id → [판정, 이유])을 돌려준다"""
    if cfg["mode"] == "rules":
        job = selectors.RuleJudging(case["profile"])
    elif cfg["mode"] == "llm":
        job = selectors.ExtractJudging(case["profile"], cache_mode=cfg["cache"], first=cfg["first"], size=cfg["chunk"],
                                       parallel=cfg["parallel"], model=cfg["model"], effort=cfg["effort"])
    else:
        job = selectors.Judging(case["profile"], first=cfg["first"], size=cfg["chunk"],
                                parallel=cfg["parallel"], model=cfg["model"], effort=cfg["effort"])
    await job.run()
    v = job.view()
    metrics = {k: v.get(k) for k in ("status", "cache_hits", "fallback", "searched", "llm_calls", "failed_calls", "retries", "omitted",
                                 "first_seconds", "seconds",
                                 "cost_usd", "tokens_in", "tokens_out", "counts")}
    return {"id": case["id"], "label": case["label"], **metrics, "errors": job.errors,
            "verdicts": {sid: [x["verdict"], x["reason"]] for sid, x in job.verdicts.items()}}


def compare(now: dict, base: dict) -> dict:
    """같은 예시의 판정을 기준과 비교한다. 1차 거르기가 바뀌면 겹치는 서비스만 비교.
    어느 쪽이든 판단을 못 받은 서비스(실패한 묶음)는 판정이 아니라서 빼고 no_result 로 센다"""
    a, b = now["verdicts"], base["verdicts"]
    shared = [sid for sid in a if sid in b]
    common = [sid for sid in shared if a[sid][1] != selectors.NO_RESULT and b[sid][1] != selectors.NO_RESULT]
    same = sum(1 for sid in common if a[sid][0] == b[sid][0])
    missed = [sid for sid in common if b[sid][0] in POSITIVE and a[sid][0] == "해당 안 됨"]
    shown = sum(1 for sid in common if (a[sid][0] != "해당 안 됨") == (b[sid][0] != "해당 안 됨"))
    gained = [sid for sid in common if b[sid][0] == "해당 안 됨" and a[sid][0] in POSITIVE]
    return {"common": len(common), "agree": round(100 * same / len(common), 1) if common else None,
            "shown_agree": round(100 * shown / len(common), 1) if common else None,
            "missed": missed, "gained": gained, "no_result": len(shared) - len(common),
            "only_now": len(set(a) - set(b)), "only_base": len(set(b) - set(a))}


def _name(sid: str) -> str:
    s = store.by_id.get(sid) or {}
    return f"[{s.get('소관기관명')}] {s.get('서비스명')}"


def report(results: list[dict], base: dict | None) -> None:
    """측정 표와 기준 비교를 출력한다"""
    head = f"{'예시':<32} {'거름':>4} {'호출':>5} {'첫 결과':>7} {'전체':>6} {'비용':>8} {'입력tok':>8} {'출력tok':>8}  해당/아마/확인/안됨"
    print(head + "\n" + "-" * len(head))
    for r in results:
        c = r["counts"]
        calls = f"{r['llm_calls']}" + (f"!{r['failed_calls']}" if r["failed_calls"] else "")
        first = "-" if r["first_seconds"] is None else f"{r['first_seconds']}s"
        print(f"{r['id']:<32} {r['searched']:>4} {calls:>5} {first:>7} {r['seconds']:>5}s "
              f"${r['cost_usd']:<7} {r['tokens_in']:>8} {r['tokens_out']:>8}  "
              f"{c['해당']}/{c['아마 해당']}/{c['확인 필요']}/{c['해당 안 됨']}")
    total = lambda k: round(sum(r[k] for r in results), 4)  # noqa: E731
    print(f"{'합계':<32} {'':>4} {'':>5} {'':>7} {total('seconds'):>5}s ${total('cost_usd'):<7} "
          f"{total('tokens_in'):>8} {total('tokens_out'):>8}")
    for r in results:
        if r.get("cache_hits") is not None:
            print(f"  · {r['id']} 저장된 조건 {r['cache_hits']}개 · 새로 뽑음 {r['searched'] - r['cache_hits'] - (r.get('fallback') or 0)}개"
                  + (f" · 글자 규칙으로 대신 {r['fallback']}개" if r.get("fallback") else ""))
        if r.get("retries"):
            print(f"  · {r['id']} AI 가 서비스를 빠뜨려 다시 물음 {r['retries']}번, 끝내 못 받음 {r.get('omitted', 0)}개")
        for e in r["errors"][:3]:
            print(f"  ! {r['id']} 실패한 호출: {e[:200]}")
    if not base:
        return
    print("\n기준과 비교 (빠뜨림 = 기준 해당·아마 해당 → 지금 해당 안 됨)")
    by_id = {c["id"]: c for c in base["cases"]}
    for r in results:
        if r["id"] not in by_id:
            print(f"  {r['id']}: 기준에 없음")
            continue
        d = compare(r, by_id[r["id"]])
        extra = f", 1차 거르기 차이 지금만 {d['only_now']} · 기준만 {d['only_base']}" if d["only_now"] or d["only_base"] else ""
        if d["no_result"]:
            extra += f", 판단 못 받음 {d['no_result']}개는 비교에서 뺌"
        print(f"  {r['id']}: 일치 {d['agree']}% · 화면 표시 일치 {d['shown_agree']}% ({d['common']}개), "
              f"빠뜨림 {len(d['missed'])}, 새로 해당 {len(d['gained'])}{extra}")
        for sid in d["missed"][:5]:
            print(f"     - 빠뜨림 {_name(sid)}")
        for sid in d["gained"][:3]:
            print(f"     + 새로 해당 {_name(sid)}")


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", help="돌릴 예시 id (쉼표로), 안 주면 전부")
    p.add_argument("--mode", choices=["llm", "rules", "ai"], default="llm",
                   help="llm: LLM 조건 뽑기 + 룰 판정(기본) · rules: 정규식 뽑기 + 룰 판정 (AI 안 부름) · ai: AI 가 바로 판정(예전)")
    p.add_argument("--cache", choices=["use", "refresh"], default="use",
                   help="llm 모드: use 저장된 조건을 씀 · refresh 저장된 것을 안 읽고 새로 뽑아 덮어씀 (뽑기 시간 · 비용을 잴 때)")
    p.add_argument("--first", type=int)
    p.add_argument("--chunk", type=int)
    p.add_argument("--parallel", type=int)
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--label", default="run")
    p.add_argument("--baseline", default=str(BENCH / "baseline.json"))
    p.add_argument("--save-baseline", action="store_true", help="이번 결과를 기준 결과로 저장 (비교는 안 함)")
    args = p.parse_args()

    store.load()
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
