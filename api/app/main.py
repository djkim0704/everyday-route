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

from api.app import jobs, places, selectors, store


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


class Profile(BaseModel):
    """화면에서 보내는 내 상황"""
    district: Literal["광진구", "송파구", "강동구"]
    age: int = Field(ge=0, le=120)
    sex: Literal["M", "F"] | None = None
    income: str | None = None
    codes: list[str] = []
    extra: dict[str, str] = {}   # 추가 질문의 답 {질문 key: 선택 key} (selectors.QUESTIONS)


class ResultsIn(Profile):
    """POST /results 본문: 상황 + (추가 질문에 답했으면) 이전 작업 id"""
    base_job: str | None = None


@app.get("/options")
def options():
    """입력 화면에서 고를 수 있는 항목"""
    return selectors.filter_list()


@app.post("/find")
def find(p: Profile):
    """AI 없이 조건 코드로만 거른 목록"""
    return selectors.benefit_search(profile=p.model_dump())


@app.post("/results")
async def results(p: ResultsIn):
    """조건으로 거른 뒤 AI 판단을 시작한다. 바로 job_id 와 지금 상태를 돌려준다 (같은 상황이면 1시간 동안 같은 작업).
    base_job(끝난 작업)을 주면 그 작업에서 '아마 해당'·'확인 필요'만 다시 판단한다 (추가 질문에 답한 뒤)"""
    job_id, job = jobs.start(p.model_dump(exclude={"base_job"}), base_job=p.base_job)
    return {"job_id": job_id, **job.view()}


@app.get("/results/jobs/{job_id}")
def result_job(job_id: str):
    """판단 작업의 지금까지 결과와 진행 상태 (status: running | done | failed)"""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "판단 작업을 찾을 수 없습니다 (1시간이 지났거나 api 를 다시 켰어요)")
    return {"job_id": job_id, **job.view()}


@app.get("/results/jobs/{job_id}/map")
def result_map(job_id: str, lat: float | None = None, lng: float | None = None):
    """지도: 내 위치(lat · lng, 없으면 구청) 근처에서 결과 지원금을 신청할 곳을 종류마다 가장 가까운 곳 하나씩"""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "판단 작업을 찾을 수 없습니다 (1시간이 지났거나 api 를 다시 켰어요)")
    try:
        return places.map_get(job.view()["items"], job.profile["district"], lat, lng)
    except places.NoKey as e:
        return _error(503, str(e))
    except Exception:  # noqa: BLE001 — 카카오 검색 오류
        return _error(502, "주변 기관을 찾지 못했어요 (카카오 검색 오류)")


@app.get("/results/jobs/{job_id}/{benefit_id}")
def result_trace(job_id: str, benefit_id: str):
    """판정 과정: 원문 → 뽑은 조건(저장됨 · LLM · 정규식, 글 해시) → 조건마다 충족/불충족/모름 → 최종 판정"""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "판단 작업을 찾을 수 없습니다 (1시간이 지났거나 api 를 다시 켰어요)")
    t = selectors.trace_get(job, benefit_id)
    if t is None:
        raise HTTPException(404, "이 작업에서 판정한 지원금이 아닙니다 (아직 판정 중일 수 있어요)")
    return t


@app.get("/results/{benefit_id}")
def result(benefit_id: str):
    """지원금 하나의 상세"""
    b = selectors.benefit_get(benefit_id=benefit_id)
    if b is None:
        raise HTTPException(404, "지원금을 찾을 수 없습니다")
    return b
