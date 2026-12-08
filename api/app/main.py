"""지원금 찾기 api (FastAPI) — 주소만 둔다. 실제 일은 options · jobs · detail · places.

에러는 {"error": "메시지"} + 4xx/5xx.
실행: uvicorn api.app.main:app --port 8001 --reload   (프로젝트 폴더에서, 보통 ./dev.sh up)
"""
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.app import detail, jobs, options, places, store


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


@app.exception_handler(options.BadProfile)
async def _bad_profile(request: Request, exc: options.BadProfile):
    """목록에 없는 조건 코드·소득 구간 → 400"""
    return _error(400, str(exc))


class Me(BaseModel):
    """나 (받는 사람에 '나'를 골랐을 때)"""
    age: int = Field(ge=0, le=120)
    sex: Literal["M", "F"] | None = None
    work: str | None = None      # options.WORK
    codes: list[str] = []        # options.SELF_CODES


class Child(BaseModel):
    age: int | None = Field(default=None, ge=0, le=40)   # None = 태어날 아이
    disabled: bool = False


class Parent(BaseModel):
    age: int = Field(ge=30, le=120)
    together: bool = False       # 같이 사는지
    disabled: bool = False
    care: bool = False           # 장기요양 등급


class Profile(BaseModel):
    """화면에서 보내는 내 상황 (입력 트리: 사는 곳 → 받는 사람 → 고른 사람마다 → 우리 집). 자세한 건 options.py"""
    district: Literal["광진구", "송파구", "강동구"]
    targets: list[Literal["self", "child", "parent"]] = Field(min_length=1)
    me: Me | None = None
    children: list[Child] = Field(default=[], max_length=8)
    parents: list[Parent] = Field(default=[], max_length=4)
    spouse: bool | None = None
    kids: str | None = None       # 자녀를 안 골랐을 때 자녀 수 (options.KIDS)
    pregnancy: str | None = None  # options.PREGNANCY
    income: str | None = None
    codes: list[str] = []         # 우리 집 해당 (options.HOUSE_CODES)
    extra: dict[str, str] = {}    # 집 · 추가 질문의 답 {질문 key: 선택 key} (options.QUESTIONS)


class ResultsIn(Profile):
    """POST /results 본문: 상황 + (추가 질문에 답했으면) 이전 작업 id"""
    base_job: str | None = None


@app.get("/options")
def options_get():
    """입력 화면에서 고를 수 있는 항목"""
    return options.filter_list()


def _job(job_id: str) -> jobs.Job:
    """작업 id 로 찾는다. 없으면 404"""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "판단 작업을 찾을 수 없습니다 (1시간이 지났거나 api 를 다시 켰어요)")
    return job


@app.post("/results")
async def results(p: ResultsIn):
    """조건으로 거른 뒤 판정을 시작한다. 바로 job_id 와 지금 상태를 돌려준다 (같은 상황이면 1시간 동안 같은 작업).
    base_job(이전 작업)을 주면 추가 질문에 답한 뒤 다시 판정한 것으로 표시한다"""
    job_id, job = jobs.start(p.model_dump(exclude={"base_job"}), recheck=bool(p.base_job and jobs.get(p.base_job)))
    return {"job_id": job_id, **job.view()}


@app.get("/results/jobs/{job_id}")
def result_job(job_id: str):
    """판단 작업의 지금까지 결과와 진행 상태 (status: running | done). 조건 뽑기에 실패했으면 502"""
    job = _job(job_id)
    if job.status == "failed":
        return _error(502, job.view()["error"])
    return {"job_id": job_id, **job.view()}


@app.get("/results/jobs/{job_id}/map")
def result_map(job_id: str, lat: float | None = None, lng: float | None = None):
    """지도: 내 위치(lat · lng, 없으면 구청) 근처에서 결과 지원금을 신청할 곳을 종류마다 가장 가까운 곳 하나씩"""
    job = _job(job_id)
    try:
        return places.map_get(job.view()["items"], job.profile["district"], lat, lng)
    except places.NoKey as e:
        return _error(503, str(e))
    except Exception:  # noqa: BLE001 — 카카오 검색 오류
        return _error(502, "주변 기관을 찾지 못했어요 (카카오 검색 오류)")


@app.get("/results/jobs/{job_id}/{benefit_id}")
def result_trace(job_id: str, benefit_id: str):
    """판정 과정: 원문 → 뽑은 조건(저장됨 · LLM, 글 해시) → 조건마다 충족/불충족/모름 → 최종 판정"""
    t = _job(job_id).trace(benefit_id)
    if t is None:
        raise HTTPException(404, "이 작업에서 판정한 지원금이 아닙니다 (아직 판정 중일 수 있어요)")
    return t


@app.get("/results/{benefit_id}")
def result(benefit_id: str):
    """지원금 하나의 상세"""
    b = detail.get(benefit_id=benefit_id)
    if b is None:
        raise HTTPException(404, "지원금을 찾을 수 없습니다")
    return b
