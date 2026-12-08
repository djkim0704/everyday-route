"""정리된 서비스 저장소: LLM 이 뽑은 조건 + 이유 + 코드 검토를 로컬 파일(api/app/extracted.jsonl, git 제외)에 쌓는다.
채우는 것은 api/scripts/prepare.py (앞에서부터 N개씩), api 는 읽기만 한다. 파일이 바뀌면(prepare 가 더 쌓으면) 다시 읽는다.

키 = sha256(뽑기 버전 + 지원대상 · 선정기준 · 신청방법 · 접수기관 · 소관기관명). 그래서
  - 글이 같은 서비스는 한 번만 뽑는다 (서비스가 달라도 글이 같으면 같은 결과)
  - 서비스 글이 바뀌면 키가 바뀌어 그 서비스만 다시 뽑는다
  - extract.json 의 뽑기 기준이나 모델이 바뀌면(ai.extract_version) 모두 다시 뽑는다
줄 하나 = 기록 하나: {key, id, name, version, at, data: {for, lines, places}, issues: [verify.check]}. 같은 키는 뒤 줄이 이긴다.
"""
import hashlib
import json
from pathlib import Path

PATH = Path(__file__).resolve().parent / "extracted.jsonl"

_saved: dict[str, dict] = {}   # 해시 → 기록
_seen: tuple | None = None     # 마지막으로 읽은 파일의 (경로, 크기, 수정 시각)


def key(service: dict, version: str) -> str:
    """서비스 글 + 뽑기 버전 → 해시"""
    fields = ("지원대상", "선정기준", "신청방법", "접수기관", "소관기관명")
    text = "\n".join([version] + [service.get(f) or "" for f in fields])
    return hashlib.sha256(text.encode()).hexdigest()


def _load() -> None:
    """파일이 바뀌었으면 다시 읽는다"""
    global _seen
    stat = PATH.stat() if PATH.exists() else None
    now = (str(PATH), stat.st_size, stat.st_mtime_ns) if stat else (str(PATH), 0, 0)
    if now == _seen:
        return
    _saved.clear()
    if stat:
        with PATH.open(encoding="utf-8") as f:
            for row in f:
                if row.strip():
                    rec = json.loads(row)
                    _saved[rec["key"]] = rec
    _seen = now


def get_many(keys: set[str]) -> dict[str, dict]:
    """저장된 것만 {해시: 기록}"""
    _load()
    return {k: _saved[k] for k in keys if k in _saved}


def put(record: dict) -> None:
    """기록 하나를 파일 끝에 붙인다 (prepare 가 부른다)"""
    _load()
    PATH.parent.mkdir(parents=True, exist_ok=True)
    global _seen
    with PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    _saved[record["key"]] = record
    stat = PATH.stat()
    _seen = (str(PATH), stat.st_size, stat.st_mtime_ns)   # 내가 붙인 것은 다시 읽지 않는다


def records() -> list[dict]:
    """저장된 기록 전부 (검토표용)"""
    _load()
    return list(_saved.values())


def stats() -> dict:
    _load()
    return {"saved": len(_saved), "path": str(PATH)}


def clear() -> None:
    """모두 지운다 (테스트용: PATH 를 임시 파일로 바꾼 뒤에만 쓴다)"""
    global _seen
    PATH.unlink(missing_ok=True)
    _saved.clear()
    _seen = None
