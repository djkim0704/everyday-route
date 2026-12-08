"""AI: `claude -p`(Haiku) 부르기.

  extract(services)  서비스 글에서 조건만 뽑는다 (기본 흐름, 기준은 api/app/rules/extract.json). 판정은 api/app/judge.py 가 한다
  judge(profile, services)  예전 방식: 자격을 바로 판단 (JUDGE_MODE=ai)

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

# 판단에 필요한데 사용자 정보에 없는 항목 (화면이 추가 질문으로 묻는다, selectors.QUESTIONS 와 이름이 같아야 함)
MISSING = ["소득", "주거 형태", "재산", "거주 기간", "일하는 형태", "건강·장애", "가족 관계", "그 밖에"]

SYSTEM = """너는 한국 공공서비스 자격 판단기다. 사용자 정보와 서비스 목록을 받아 서비스마다 사용자가 받을 수 있는지 판단한다.

판단 기준:
- 해당: 서비스의 지원대상·선정기준에 적힌 조건을 사용자 정보가 모두 충족한다.
- 아마 해당: 핵심 조건은 맞지만 사용자 정보로 알 수 없는 조건(재산, 거주 기간, 세부 소득 등)이 남아 있다.
- 확인 필요: 정보가 부족해서 판단하기 어렵다.
- 해당 안 됨: 사용자 정보와 분명히 맞지 않는 조건이 하나라도 있다(나이, 가구 형태, 대상 집단, 지역 등).

규칙:
- 사용자 정보의 '해당 항목'에 없는 상태(예: 1인가구, 장애인, 임산부)는 해당하지 않는 것으로 본다.
- 서비스 글에 적힌 내용만 근거로 삼고 추측으로 조건을 만들지 않는다.
- reason 은 쉬운 한국어 한 문장(60자 이내)으로, 왜 그렇게 판단했는지 핵심 조건을 짚는다.
- missing 은 '아마 해당'·'확인 필요'일 때 판단에 필요한데 사용자 정보에 없는 항목을 목록에서 고른다. '해당'·'해당 안 됨'이면 빈 목록.
- 받은 모든 서비스 id 에 대해 결과를 하나씩 낸다."""

SCHEMA = json.dumps({
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["해당", "아마 해당", "확인 필요", "해당 안 됨"]},
                    "reason": {"type": "string"},
                    "missing": {"type": "array", "items": {"type": "string", "enum": MISSING}},
                },
                "required": ["id", "verdict", "reason", "missing"],
            },
        }
    },
    "required": ["results"],
}, ensure_ascii=False)


def _prompt(profile_text: str, services: list[dict]) -> str:
    """사용자 정보와 서비스 목록을 claude 에 넣을 글 하나로 만든다"""
    lines = [f"[사용자]\n{profile_text}\n", "[서비스 목록]"]
    for s in services:
        lines.append(
            f"- id: {s['id']}\n  이름: {s['name']}\n  지원대상: {s.get('target') or '-'}\n"
            f"  선정기준: {s.get('criteria') or '-'}\n  지원내용: {s.get('content') or '-'}"
        )
    return "\n".join(lines)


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


# ── 조건 뽑기: 시스템 프롬프트와 스키마는 extract.json 에서 만든다 ──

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


# ── 예전 방식: 바로 판정 ──

async def judge(profile_text: str, services: list[dict], *, model: str | None = None, effort: str | None = None) -> dict:
    """서비스 묶음 하나를 `claude -p`(Haiku, 도구 없음)로 판단한다 (JUDGE_MODE=ai).

    출력은 SCHEMA(JSON 스키마)로 고정한다. 실패하면 RuntimeError.
    model·effort 를 주면 기본값(LLM_MODEL·LLM_EFFORT) 대신 쓴다 (bench 비교용).
    돌려주는 값: {results: [{id, verdict, reason, missing}], cost_usd, tokens_in, tokens_out}
    """
    data = await _run(SYSTEM, SCHEMA, _prompt(profile_text, services), model, effort)
    return {"results": (data.get("structured_output") or {}).get("results", []), **_usage(data)}
