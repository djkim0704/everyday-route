"""AI: `claude -p`(Haiku) 로 서비스 글에서 조건만 뽑는다. 기준은 api/app/rules/extract.json, 판정은 api/app/judge.py 가 한다.

컨테이너 안에서는 맥 키체인 로그인을 못 쓰므로 CLAUDE_CODE_OAUTH_TOKEN(`claude setup-token` 으로 발급)을 쓴다.
"""
import asyncio
import hashlib
import json
import os

from api.app import extract as _rules

MODEL = os.environ.get("LLM_MODEL", "haiku")
EFFORT = os.environ.get("LLM_EFFORT", "low")
TIMEOUT = 180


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


# 시스템 프롬프트와 스키마는 extract.json 에서 만든다

def _extract_system() -> str:
    r = _rules.rules()
    kinds = []
    for t, c in r["conditions"].items():
        fields = " · ".join(f"{f}: {d}" for f, d in c["fields"].items())
        words = " · ".join(f"{v}({', '.join(w['words'])})" for v, w in c.get("words", {}).items())
        kinds.append(f"- {t} ({c['label']}): {fields}" + (f"\n    value 값: {words}" if words else ""))
    places = " · ".join(f"{k}({v['label']})" for k, v in r["places"]["values"].items())
    rules = "\n".join(f"- {x}" for x in r["llm"]["rules"])
    return ("너는 한국 공공서비스 글에서 신청 자격 조건을 뽑는 도구다. 자격을 판단하지 말고 조건만 구조로 옮긴다.\n\n"
            f"규칙:\n{rules}\n\n조건 종류 (type):\n" + "\n".join(kinds) + f"\n\n신청할 곳 종류 (places): {places}")


def _extract_schema() -> str:
    conds = _rules.rules()["conditions"]
    values = sorted({v for c in conds.values() for v in c.get("words", {})})
    cond = {"type": "object", "properties": {
        "type": {"type": "string", "enum": list(conds)}, "value": {"type": "string", "enum": values},
        "min": {"type": "integer"}, "max": {"type": "integer"}, "max_won": {"type": "integer"},
        "min_months": {"type": "integer"}, "area": {"type": "string"}}, "required": ["type"]}
    line = {"type": "object", "properties": {
        "text": {"type": "string"}, "mode": {"type": "string", "enum": ["any", "all"]},
        "preferential": {"type": "boolean"}, "open": {"type": "boolean"},
        "conds": {"type": "array", "items": cond}}, "required": ["text", "mode", "preferential", "open", "conds"]}
    return json.dumps({"type": "object", "properties": {"services": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "string"}, "lines": {"type": "array", "items": line},
                                         "places": {"type": "array", "items": {"type": "string", "enum": list(_rules.rules()["places"]["values"])}}},
        "required": ["id", "lines", "places"]}}}, "required": ["services"]}, ensure_ascii=False)


def extract_version() -> str:
    """LLM 이 보는 것(시스템 프롬프트 · 스키마 · 모델)의 해시. 이게 바뀌면 저장된 뽑기 결과는 다시 뽑는다"""
    return hashlib.sha256((_extract_system() + _extract_schema() + MODEL).encode()).hexdigest()[:12]


async def extract(services: list[dict], *, model: str | None = None, effort: str | None = None) -> dict:
    """서비스 묶음의 지원대상 · 선정기준 글에서 조건을 뽑는다 (판정은 안 함).
    services: [{id, target, criteria, apply, receive, org}]
    돌려주는 값: {results: [{id, lines, places}], cost_usd, tokens_in, tokens_out} — 다듬기 전 그대로"""
    prompt = "\n".join(f"- id: {s['id']}\n  지원대상: {s.get('target') or '-'}\n  선정기준: {s.get('criteria') or '-'}"
                        f"\n  신청방법: {s.get('apply') or '-'}\n  접수기관: {s.get('receive') or '-'}\n  소관기관: {s.get('org') or '-'}"
                        for s in services)
    data = await _run(_extract_system(), _extract_schema(), prompt, model, effort)
    return {"results": (data.get("structured_output") or {}).get("services", []), **_usage(data)}
