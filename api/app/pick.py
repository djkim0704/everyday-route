"""LLM(Haiku)으로 거르고 남은 지원금 중 이 사람에게 꼭 필요한 것을 TOP 개까지 고른다 (순서 · 한 줄 이유).
판정은 하지 않는다 (judge.py 가 한다). 이 맥의 Claude 로그인으로 `claude -p` 를 부른다 (키 없음).
실패하면 PickError (대신 아무거나 보여 주지 않는다)."""
import asyncio
import json
import os

MODEL = os.environ.get("LLM_MODEL", "haiku")
TOP = 30
TIMEOUT = 180
TEXT_CUT = 160   # 서비스마다 지원내용 글자 수 (프롬프트 크기)

SYSTEM = f"""너는 한국 공공 지원금 상담사다. 사용자 상황과, 지역 · 조건으로 이미 거른 지원금 목록을 받는다.
이 사람에게 꼭 필요한 지원금을 최대 {TOP}개 골라 중요한 순서로 돌려준다.

고르는 기준 (위가 먼저):
1. 이 사람 상황(나이 · 가족 · 하는 일 · 소득 · 사는 집 · 해당하는 것)에 딱 맞는 것
2. 받는 돈 · 혜택이 크거나 생활에 바로 도움이 되는 것 (현금 · 바우처 · 감면 > 교육 · 상담 · 행사)
3. 내 시군구 · 시도 것은 같은 값이면 전국 것보다 먼저
빼는 것: 사업자 · 기관 · 특정 직업 대상, 이미 끝난 사업, 이 사람과 상관없는 것, 거의 같은 것의 중복.

지켜야 할 것:
- id 는 목록에 있는 것만 그대로 쓴다. 지어내지 않는다.
- why 는 이 사람에게 왜 필요한지 한국어 한 문장(40자 안팎). 받을 수 있다고 단정하지 않는다.
- 맞는 게 적으면 적게 골라도 된다."""

SCHEMA = json.dumps({
    "type": "object", "required": ["picks"],
    "properties": {"picks": {"type": "array", "maxItems": TOP, "items": {
        "type": "object", "required": ["id", "why"],
        "properties": {"id": {"type": "string"}, "why": {"type": "string"}}}}},
}, ensure_ascii=False)


class PickError(RuntimeError):
    """LLM 고르기 실패"""


def prompt(situation: str, items: list[dict]) -> str:
    rows = [f"{i['id']} | {i['name']} | {i['org']} | {' '.join((i.get('content') or '').split())[:TEXT_CUT]}" for i in items]
    return f"사용자 상황:\n{situation}\n\n지원금 목록 (id | 이름 | 기관 | 지원내용):\n" + "\n".join(rows)


def keep(picks: list[dict], items: list[dict]) -> list[dict]:
    """목록에 있는 id 만, 중복 없이, TOP 개까지"""
    known, out = {i["id"] for i in items}, []
    for p in picks:
        if p.get("id") in known and p["id"] not in {o["id"] for o in out}:
            out.append({"id": p["id"], "why": str(p.get("why") or "").strip()})
    return out[:TOP]


async def top(situation: str, items: list[dict]) -> list[dict]:
    """[{id, why}] 중요한 순서. items: 판정이 '해당'인 목록 (search.summary 꼴)"""
    if not items:
        return []
    proc = await asyncio.create_subprocess_exec(
        "claude", "-p", "--model", MODEL, "--effort", "low", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
        "--system-prompt", SYSTEM, "--output-format", "json", "--json-schema", SCHEMA,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(prompt(situation, items).encode()), TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        raise PickError("지원금 고르기가 너무 오래 걸려요") from None
    try:
        data = json.loads(out)
    except ValueError:
        data = {}
    if proc.returncode != 0 or data.get("is_error"):
        # 사용 한도 같은 오류는 stderr 가 아니라 stdout JSON 의 result 에 온다
        raise PickError(str(data.get("result") or err.decode().strip() or f"claude exit {proc.returncode}")[:300])
    result = data.get("structured_output")
    if result is None:
        try:
            result = json.loads(data.get("result") or "")
        except ValueError:
            raise PickError("지원금 고르기 결과를 못 읽었어요") from None
    return keep(result.get("picks") or [], items)
