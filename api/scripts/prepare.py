"""서비스 정리: 전국 서비스를 앞에서부터(조회수 많은 순) N개씩 LLM 으로 조건과 이유를 뽑고, 코드로 검토해 저장소에 쌓는다.
api 는 판정할 때 이 저장소(api/app/extracted.jsonl)만 읽는다 (LLM 을 부르지 않음).

사용 (프로젝트 폴더에서, 키는 .env 로):
  python api/scripts/prepare.py                  다음 100개 정리
  python api/scripts/prepare.py --count 500      다음 500개
  python api/scripts/prepare.py --status         정리된 수 · 남은 수 · 검토 결과 개수만
  python api/scripts/prepare.py --export x.csv   검토표 CSV (서비스마다 원문 · 뽑은 줄 · 이유 · 검토 결과)

글이 같은 서비스는 한 번만 뽑는다. extract.json 을 고치면(뽑기 버전이 바뀜) 처음부터 다시 정리한다.
호출이 실패하거나 LLM 이 서비스를 빠뜨리면 다시 묻지 않고 멈춘다. 그때까지 정리한 것은 남으니 다시 돌리면 그다음부터 한다.
"""
import argparse
import asyncio
import collections
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api.app import ai, cache, judge, search, store, verify  # noqa: E402

CHUNK = 5        # LLM 한 번에 보내는 서비스 수
PARALLEL = 8     # 동시에 부르는 수


async def queue() -> tuple[list[dict], dict[str, list[dict]]]:
    """정리할 순서: 개인 · 가구 대상 서비스를 조회수 많은 순으로, 글이 같은 것은 하나로. (대표 서비스들, 키 → 같은 글 서비스들)"""
    services = [s for s in await store.load_all() if search._user_type_ok(s)]
    services.sort(key=lambda s: -(s.get("조회수") or 0))
    version = ai.extract_version()
    groups: dict[str, list[dict]] = {}
    for s in services:
        groups.setdefault(cache.key(s, version), []).append(s)
    return [g[0] for g in groups.values()], groups


def record(s: dict, result: dict, version: str) -> dict:
    """LLM 답 하나 → 다듬고(normalize) 검토(verify)한 저장 기록"""
    dropped: list[str] = []
    lines = ai.normalize(result.get("lines"), dropped)
    return {"key": cache.key(s, version), "id": s["서비스ID"], "name": s.get("서비스명"), "version": version,
            "at": datetime.now().isoformat(timespec="seconds"),
            "source": {"지원대상": s.get("지원대상"), "선정기준": s.get("선정기준")},
            "data": {"for": ai.normalize_for(result.get("for")), "lines": lines,
                     "places": ai.normalize_places(result.get("places"))},
            "issues": verify.check(s, store.conditions.get(s["서비스ID"]), lines, dropped)}


async def prepare(count: int, chunk: int, parallel: int, model: str | None, effort: str | None) -> int:
    reps, _ = await queue()
    version = ai.extract_version()
    saved = cache.get_many({cache.key(s, version) for s in reps})
    todo = [s for s in reps if cache.key(s, version) not in saved][:count]
    print(f"정리 대상 {len(reps)}개 중 정리됨 {len(saved)} · 이번에 {len(todo)}개 (묶음 {chunk} · 동시 {parallel})", flush=True)
    sem = asyncio.Semaphore(parallel)
    totals = collections.Counter()
    errors: list[str] = []
    started = time.monotonic()

    async def one(batch: list[dict]) -> None:
        async with sem:
            if errors:
                return                                   # 실패가 나면 남은 묶음은 보내지 않는다
            try:
                out = await ai.extract([{"id": s["서비스ID"], "target": s.get("지원대상"), "criteria": s.get("선정기준"),
                                         "apply": s.get("신청방법"), "receive": s.get("접수기관"), "org": s.get("소관기관명")}
                                        for s in batch], model=model, effort=effort)
            except Exception as e:  # noqa: BLE001 — 다시 묻지 않고 멈춘다
                errors.append(str(e))
                return
            totals.update(cost=out["cost_usd"], tokens_in=out["tokens_in"], tokens_out=out["tokens_out"], calls=1)
            by_id = {s["서비스ID"]: s for s in batch}
            for r in out["results"]:
                s = by_id.pop(r.get("id"), None)
                if s is not None:
                    cache.put(record(s, r, version))
                    totals["done"] += 1
            if by_id:
                errors.append(f"LLM 답에서 {len(by_id)}개가 빠졌어요: {', '.join(by_id)}")
            print(f"  {totals['done']}/{len(todo)} · {round(time.monotonic() - started)}초 · ${totals['cost']:.3f}", flush=True)

    await asyncio.gather(*(one(todo[i:i + chunk]) for i in range(0, len(todo), chunk)))
    print(f"\n이번에 {totals['done']}개 정리 · 호출 {totals['calls']} · {round(time.monotonic() - started)}초 · "
          f"${totals['cost']:.3f} · 토큰 {totals['tokens_in']}/{totals['tokens_out']}")
    for e in errors[:3]:
        print(f"! 멈춤: {e[:300]}")
    return 1 if errors else 0


async def status() -> None:
    reps, _ = await queue()
    version = ai.extract_version()
    saved = cache.get_many({cache.key(s, version) for s in reps})
    kinds = collections.Counter(i["kind"] for r in saved.values() for i in r["issues"])
    flagged = sum(1 for r in saved.values() if r["issues"])
    print(f"정리 대상 {len(reps)}개 · 정리됨 {len(saved)} · 남음 {len(reps) - len(saved)} (뽑기 버전 {version})")
    print(f"검토에 걸린 서비스 {flagged}개: " + " · ".join(f"{k} {n}" for k, n in kinds.most_common()))


def _line_text(line: dict) -> str:
    conds = " · ".join(judge.describe(c) for c in line["conds"])
    tag = "누구나" if line["open"] else ("우대" if line["preferential"] else (conds or "조건 못 바꿈"))
    return f"[{line['mode']}] {line['text']} → {tag}{' (' + conds + ')' if line['preferential'] and conds else ''}\n   이유: {line['reason']}"


def _issue_text(issue: dict) -> str:
    where = "" if issue["line"] is None else f" (줄 {issue['line'] + 1})"
    return f"{issue['kind']}{where}: {issue['msg']}"


async def export(path: str) -> None:
    """검토표: 정리된 서비스마다 한 줄 (조회수 순). 구글 시트로 올려 검토에 걸린 것을 보고 extract.json 을 고친다"""
    reps, groups = await queue()
    version = ai.extract_version()
    saved = cache.get_many({cache.key(s, version) for s in reps})
    head = ["순서", "서비스ID", "서비스명", "소관기관", "조회수", "같은 글 서비스 수", "코드", "지원대상", "선정기준",
            "받는 사람", "뽑은 줄 · 이유", "검토 개수", "검토 종류", "검토 내용"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(head)
        for n, s in enumerate(reps, 1):
            k = cache.key(s, version)
            if k not in saved:
                continue
            r = saved[k]
            issues = r["issues"]
            w.writerow([n, s["서비스ID"], s.get("서비스명"), s.get("소관기관명"), s.get("조회수"), len(groups[k]),
                        "누구나" if verify.code_open(store.conditions.get(s["서비스ID"]) or {}) else "제한 있음",
                        s.get("지원대상"), s.get("선정기준"), judge.FOR_LABELS[r["data"]["for"]],
                        "\n".join(_line_text(line) for line in r["data"]["lines"]), len(issues),
                        " · ".join(sorted({i["kind"] for i in issues})),
                        "\n".join(_issue_text(i) for i in issues)])
    print(f"{path} 에 {len(saved)}개")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--count", type=int, default=100, help="이번에 정리할 수 (앞에서부터)")
    p.add_argument("--chunk", type=int, default=CHUNK)
    p.add_argument("--parallel", type=int, default=PARALLEL)
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--status", action="store_true")
    p.add_argument("--export", metavar="CSV")
    args = p.parse_args()
    if args.status:
        asyncio.run(status())
    elif args.export:
        asyncio.run(export(args.export))
    else:
        sys.exit(asyncio.run(prepare(args.count, args.chunk, args.parallel, args.model, args.effort)))


if __name__ == "__main__":
    main()
