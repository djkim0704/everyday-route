"""LLM 이 뽑은 조건 저장소 (메모리). api 를 다시 켜면 사라진다 — 시스템이 다 되면 Redis 로 바꿔 시험한다.

키 = sha256(뽑기 버전 + 지원대상 · 선정기준 · 신청방법 · 접수기관 · 소관기관명). 값 = {for, lines, places}. 그래서
  - 글이 같은 서비스는 한 번만 뽑는다 (서비스가 달라도 글이 같으면 같은 결과)
  - 서비스 글이 바뀌면 키가 바뀌어 그 서비스만 다시 뽑는다
  - extract.json 의 뽑기 기준이나 모델이 바뀌면(ai.extract_version) 모두 다시 뽑는다
"""
import hashlib

_saved: dict[str, dict] = {}   # 해시 → 뽑은 것


def key(service: dict, version: str) -> str:
    """서비스 글 + 뽑기 버전 → 해시"""
    fields = ("지원대상", "선정기준", "신청방법", "접수기관", "소관기관명")
    text = "\n".join([version] + [service.get(f) or "" for f in fields])
    return hashlib.sha256(text.encode()).hexdigest()


def get_many(keys: set[str]) -> dict[str, dict]:
    """저장된 것만 {해시: 뽑은 것}"""
    return {k: _saved[k] for k in keys if k in _saved}


def put(k: str, service_id: str, version: str, data: dict) -> None:
    _saved[k] = data


def stats() -> dict:
    return {"saved": len(_saved)}


def clear() -> None:
    """모두 지운다 (테스트용)"""
    _saved.clear()
