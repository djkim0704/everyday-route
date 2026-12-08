"""LLM 조건 뽑기: 기준(api/app/rules/extract.json) 읽기 → 프롬프트 · 스키마 만들기 → `claude -p`(Haiku) 부르기 → 결과 다듬기.
판정은 하지 않는다 (api/app/judge.py 가 한다).

서비스마다 for = 혜택 받는 사람 (self · child · parent · household, extract.json people.for).
뽑은 줄 하나 = '그리고' 하나:
  {"text": 원문 근거 구절, "reason": 이렇게 옮긴 이유, "mode": "any" | "all", "open": bool, "preferential": bool,
   "conds": [{"type", "value" 또는 min·max 등}]}
  - mode any: 줄 안 조건 중 하나만 맞으면 됨, all: 모두 맞아야 함 · open: 누구나 대상인 줄
  - conds 가 빈 줄은 조건으로 못 바꾼 글 (판정에서 '기타')
  - 사람 조건(age · disability …)의 who: applicant 면 신청하는 보호자 기준 (없으면 받는 사람 기준)

컨테이너 안에서는 맥 키체인 로그인을 못 쓰므로 CLAUDE_CODE_OAUTH_TOKEN(`claude setup-token` 으로 발급)을 쓴다.
"""
import asyncio
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

MODEL = os.environ.get("LLM_MODEL", "haiku")
EFFORT = os.environ.get("LLM_EFFORT", "low")
TIMEOUT = 180
RULES_PATH = Path(__file__).resolve().parent / "rules" / "extract.json"


@lru_cache(maxsize=1)
def rules() -> dict:
    """뽑기 기준 extract.json"""
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


async def _run(system: str, schema: str, prompt: str, model: str | None, effort: str | None) -> dict:
    """`claude -p`(도구 없음)를 한 번 부르고 stdout JSON 을 돌려준다.
    TIMEOUT 을 넘기거나, 종료 코드가 0이 아니거나, is_error 면 RuntimeError"""
    proc = await asyncio.create_subprocess_exec(
        "claude", "-p", "--model", model or MODEL, "--effort", effort or EFFORT, "--tools", "", "--strict-mcp-config",
        "--no-session-persistence", "--system-prompt", system,
        "--output-format", "json", "--json-schema", schema,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(prompt.encode()), TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("claude -p 시간 초과")
    try:
        data = json.loads(out)
    except ValueError:
        data = {}
    if proc.returncode != 0 or data.get("is_error"):
        # 사용 한도 같은 오류는 stderr 가 아니라 stdout JSON 의 result 에 온다
        msg = data.get("result") or err.decode().strip() or f"claude exit {proc.returncode}"
        raise RuntimeError(str(msg)[:300])
    return data


def _usage(data: dict) -> dict:
    usage = data.get("usage") or {}
    return {"cost_usd": data.get("total_cost_usd") or 0,
            "tokens_in": sum(usage.get(k) or 0 for k in
                             ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
            "tokens_out": usage.get("output_tokens") or 0}


# 시스템 프롬프트와 스키마는 extract.json 에서 만든다 (여기 들어가는 글이 바뀌면 extract_version 이 바뀌어 다시 뽑는다)

def _extract_system() -> str:
    r = rules()
    kinds = []
    for t, c in r["conditions"].items():
        fields = " · ".join(f"{f}: {d}" for f, d in c["fields"].items())
        words = " · ".join(f"{v}({', '.join(w['words'])})" for v, w in c.get("words", {}).items())
        kinds.append(f"- {t} ({c['label']}): {fields}" + (f"\n    value 값: {words}" if words else ""))
    places = " · ".join(f"{k}({v['label']})" for k, v in r["places"]["values"].items())
    pp = r["people"]
    who = (" · ".join(f"{k}({v})" for k, v in pp["for"].items()), " · ".join(f"{k}({v})" for k, v in pp["who"].items()))
    llm_rules = "\n".join(f"- {x}" for x in r["llm"]["rules"])
    return ("너는 한국 공공서비스 글에서 신청 자격 조건을 뽑는 도구다. 자격을 판단하지 말고 조건만 구조로 옮긴다.\n\n"
            f"규칙:\n{llm_rules}\n\n조건 종류 (type):\n" + "\n".join(kinds) + f"\n\n신청할 곳 종류 (places): {places}"
            f"\n\n받는 사람 (people.for): {who[0]}\n사람 조건의 기준 (who, {' · '.join(pp['person_types'])} 에만): {who[1]}")


def _extract_schema() -> str:
    conds = rules()["conditions"]
    values = sorted({v for c in conds.values() for v in c.get("words", {})})
    cond = {"type": "object", "properties": {
        "type": {"type": "string", "enum": list(conds)}, "value": {"type": "string", "enum": values},
        "min": {"type": "integer"}, "max": {"type": "integer"}, "max_won": {"type": "integer"},
        "min_months": {"type": "integer"}, "area": {"type": "string"},
        "who": {"type": "string", "enum": list(rules()["people"]["who"])}}, "required": ["type"]}
    line = {"type": "object", "properties": {
        "text": {"type": "string"}, "reason": {"type": "string"}, "mode": {"type": "string", "enum": ["any", "all"]},
        "preferential": {"type": "boolean"}, "open": {"type": "boolean"},
        "conds": {"type": "array", "items": cond}}, "required": ["text", "reason", "mode", "preferential", "open", "conds"]}
    return json.dumps({"type": "object", "properties": {"services": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "string"},
                                         "for": {"type": "string", "enum": list(rules()["people"]["for"])},
                                         "lines": {"type": "array", "items": line},
                                         "places": {"type": "array", "items": {"type": "string", "enum": list(rules()["places"]["values"])}}},
        "required": ["id", "for", "lines", "places"]}}}, "required": ["services"]}, ensure_ascii=False)


def extract_version() -> str:
    """LLM 이 보는 것(시스템 프롬프트 · 스키마 · 모델)의 해시. 이게 바뀌면 저장된 뽑기 결과는 다시 뽑는다"""
    return hashlib.sha256((_extract_system() + _extract_schema() + MODEL).encode()).hexdigest()[:12]


async def extract(services: list[dict], *, model: str | None = None, effort: str | None = None) -> dict:
    """서비스 묶음의 지원대상 · 선정기준 글에서 조건을 뽑는다 (판정은 안 함).
    services: [{id, target, criteria, apply, receive, org}]
    돌려주는 값: {results: [{id, for, lines, places}], cost_usd, tokens_in, tokens_out} — 다듬기 전 그대로"""
    prompt = "\n".join(f"- id: {s['id']}\n  지원대상: {s.get('target') or '-'}\n  선정기준: {s.get('criteria') or '-'}"
                        f"\n  신청방법: {s.get('apply') or '-'}\n  접수기관: {s.get('receive') or '-'}\n  소관기관: {s.get('org') or '-'}"
                        for s in services)
    data = await _run(_extract_system(), _extract_schema(), prompt, model, effort)
    return {"results": (data.get("structured_output") or {}).get("services", []), **_usage(data)}


# 받은 결과 다듬기


def normalize(lines: list, dropped: list[str] | None = None) -> list[dict]:
    """LLM 이 뽑은 줄을 다듬는다. extract.json 에 없는 종류 · 값 · 필드는 버리고,
    필드가 하나도 안 남은 조건도 버린다 (그 줄은 conds 가 비면 판정에서 '기타'). 버린 것은 dropped 에 적는다 (검토용).
    who 는 사람 조건에서 applicant 일 때만 남긴다 (없으면 받는 사람 기준)"""
    conds_rules = rules()["conditions"]
    person_types = set(rules()["people"]["person_types"])
    dropped = [] if dropped is None else dropped
    out = []
    for line in lines if isinstance(lines, list) else []:
        if not isinstance(line, dict):
            dropped.append(f"줄 모양이 아님: {str(line)[:60]}")
            continue
        conds = []
        for c in line.get("conds") or []:
            spec = conds_rules.get(c.get("type")) if isinstance(c, dict) else None
            if not spec:
                dropped.append(f"없는 조건 종류: {str(c)[:60]}")
                continue
            kept = {"type": c["type"]}
            for f in spec["fields"]:
                v = c.get(f)
                if f == "value":
                    if v in spec.get("words", {}):
                        kept[f] = v
                    elif v is not None:
                        dropped.append(f"{c['type']} 에 없는 값: {v}")
                elif f == "area":
                    if isinstance(v, str) and v.strip():
                        kept[f] = v.strip()
                elif isinstance(v, (int, float)) and not isinstance(v, bool):
                    kept[f] = int(v)
            if len(kept) > 1 and c["type"] in person_types and c.get("who") == "applicant":
                kept["who"] = "applicant"
            if len(kept) == 1:
                dropped.append(f"값 없는 조건: {str(c)[:60]}")
            elif kept not in conds:
                conds.append(kept)
        out.append({"text": str(line.get("text") or "")[:80], "reason": str(line.get("reason") or "")[:200],
                    "mode": "all" if line.get("mode") == "all" else "any",
                    "open": bool(line.get("open")), "preferential": bool(line.get("preferential")), "conds": conds})
    return out


def normalize_places(places) -> list[str]:
    """LLM 이 고른 신청할 곳 종류를 extract.json places 에 있는 것만 남긴다 (없으면 other)"""
    known = rules()["places"]["values"]
    out = list(dict.fromkeys(p for p in places or [] if isinstance(p, str) and p in known))
    return out or ["other"]


def normalize_for(value) -> str:
    """LLM 이 고른 받는 사람을 extract.json people.for 에 있는 것만 (없으면 self)"""
    return value if value in rules()["people"]["for"] else "self"
