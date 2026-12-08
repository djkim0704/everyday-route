"""조건 뽑기 기준(api/app/rules/extract.json) 읽기와 LLM 결과 다듬기.

LLM 이 뽑은 줄 하나 = '그리고' 하나:
  {"text": 줄 글, "mode": "any" | "all", "open": bool, "preferential": bool, "conds": [{"type", "value" 또는 min·max 등}]}
  - mode any: 줄 안 조건 중 하나만 맞으면 됨, all: 모두 맞아야 함
  - open: 누구나 대상인 줄
  - conds 가 빈 줄은 조건으로 못 바꾼 글 (판정에서 '기타')
"""
import json
from functools import lru_cache
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent / "rules" / "extract.json"


@lru_cache(maxsize=1)
def rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def normalize(lines: list) -> list[dict]:
    """LLM 이 뽑은 줄을 다듬는다. extract.json 에 없는 종류 · 값 · 필드는 버리고,
    필드가 하나도 안 남은 조건도 버린다 (그 줄은 conds 가 비면 판정에서 '기타')"""
    conds_rules = rules()["conditions"]
    out = []
    for line in lines if isinstance(lines, list) else []:
        if not isinstance(line, dict):
            continue
        conds = []
        for c in line.get("conds") or []:
            spec = conds_rules.get(c.get("type")) if isinstance(c, dict) else None
            if not spec:
                continue
            kept = {"type": c["type"]}
            for f in spec["fields"]:
                v = c.get(f)
                if f == "value":
                    if v in spec.get("words", {}):
                        kept[f] = v
                elif f == "area":
                    if isinstance(v, str) and v.strip():
                        kept[f] = v.strip()
                elif isinstance(v, (int, float)) and not isinstance(v, bool):
                    kept[f] = int(v)
            if len(kept) > 1 and kept not in conds:
                conds.append(kept)
        out.append({"text": str(line.get("text") or "")[:80], "mode": "all" if line.get("mode") == "all" else "any",
                    "open": bool(line.get("open")), "preferential": bool(line.get("preferential")), "conds": conds})
    return out


def normalize_places(places) -> list[str]:
    """LLM 이 고른 신청할 곳 종류를 extract.json places 에 있는 것만 남긴다 (없으면 other)"""
    known = rules()["places"]["values"]
    out = list(dict.fromkeys(p for p in places or [] if isinstance(p, str) and p in known))
    return out or ["other"]
