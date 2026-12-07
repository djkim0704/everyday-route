"""AI 판단: `claude -p`(Haiku)로 서비스 자격을 판단한다.

컨테이너 안에서는 맥 키체인 로그인을 못 쓰므로 CLAUDE_CODE_OAUTH_TOKEN(`claude setup-token` 으로 발급)을 쓴다.
"""
import asyncio
import json
import os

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


async def judge(profile_text: str, services: list[dict], *, model: str | None = None, effort: str | None = None) -> dict:
    """서비스 묶음 하나를 `claude -p`(Haiku, 도구 없음)로 판단한다.

    출력은 SCHEMA(JSON 스키마)로 고정한다. TIMEOUT(180초)을 넘기거나, 종료 코드가 0이 아니거나,
    is_error 면 RuntimeError.

    model·effort 를 주면 기본값(LLM_MODEL·LLM_EFFORT) 대신 쓴다 (bench 비교용).
    돌려주는 값: {results: [{id, verdict, reason, missing}], cost_usd, tokens_in, tokens_out}
    """
    proc = await asyncio.create_subprocess_exec(
        "claude", "-p", "--model", model or MODEL, "--effort", effort or EFFORT, "--tools", "", "--strict-mcp-config",
        "--no-session-persistence", "--system-prompt", SYSTEM,
        "--output-format", "json", "--json-schema", SCHEMA,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(_prompt(profile_text, services).encode()), TIMEOUT)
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
    usage = data.get("usage") or {}
    return {"results": (data.get("structured_output") or {}).get("results", []),
            "cost_usd": data.get("total_cost_usd") or 0,
            "tokens_in": sum(usage.get(k) or 0 for k in
                             ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
            "tokens_out": usage.get("output_tokens") or 0}
