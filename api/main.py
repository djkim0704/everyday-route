"""지원금 찾기 api (FastAPI) — 주소만 둔다. 실제 일은 selectors.py.

에러는 {"error": "메시지"} + 4xx/5xx.
실행: uvicorn api.main:app --port 8001 --reload   (프로젝트 폴더에서)
"""
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api import selectors, store


@asynccontextmanager
async def lifespan(app: FastAPI):
    """서버가 뜰 때 data/app.db 를 메모리에 올린다"""
    store.load()
    yield


app = FastAPI(title="지원금 찾기 api", lifespan=lifespan)


def _error(status: int, message: str) -> JSONResponse:
    """에러 응답 {"error": 메시지} 를 만든다"""
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    """HTTPException(404 등) → {"error"}"""
    return _error(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """입력 형식 오류 → 400. 첫 번째 오류의 위치와 이유만 알려 준다"""
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return _error(400, f"{where}: {first.get('msg', '잘못된 요청')}")


@app.exception_handler(selectors.BadProfile)
async def _bad_profile(request: Request, exc: selectors.BadProfile):
    """목록에 없는 조건 코드·소득 구간 → 400"""
    return _error(400, str(exc))


@app.exception_handler(selectors.AiFailed)
async def _ai_failed(request: Request, exc: selectors.AiFailed):
    """AI 판단 호출이 전부 실패 → 502"""
    return _error(502, str(exc))


class Profile(BaseModel):
    """화면에서 보내는 내 상황"""
    district: Literal["광진구", "송파구", "강동구"]
    age: int = Field(ge=0, le=120)
    sex: Literal["M", "F"] | None = None
    income: str | None = None
    codes: list[str] = []


@app.get("/options")
def options():
    """입력 화면에서 고를 수 있는 항목"""
    return selectors.filter_list()


@app.post("/find")
def find(p: Profile):
    """AI 없이 조건 코드로만 거른 목록"""
    return selectors.benefit_search(profile=p.model_dump())


@app.post("/results")
async def results(p: Profile):
    """조건으로 거른 뒤 AI 가 판단한 결과 (40초쯤)"""
    return await selectors.benefit_recommend(profile=p.model_dump())


@app.get("/results/{benefit_id}")
def result(benefit_id: str):
    """지원금 하나의 상세"""
    b = selectors.benefit_get(benefit_id=benefit_id)
    if b is None:
        raise HTTPException(404, "지원금을 찾을 수 없습니다")
    return b
