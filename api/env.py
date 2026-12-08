"""설정 값 읽기: 환경변수가 먼저, 없으면 프로젝트 폴더의 .env (값은 화면 · 로그에 내지 않는다)"""
import os
from functools import lru_cache
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


@lru_cache(maxsize=1)
def _file() -> dict[str, str]:
    out: dict[str, str] = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def get(name: str) -> str | None:
    return os.environ.get(name) or _file().get(name) or None
