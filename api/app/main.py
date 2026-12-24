"""지원금 찾기 api (FastAPI) — 주소만 둔다. 실제 일은 options · jobs(search · correct · judge) · detail · places.

에러는 {"error": "메시지"} + 4xx/5xx.
실행: uvicorn api.app.main:app --port 8001 --reload   (프로젝트 폴더에서, 보통 ./dev.sh up)
"""
from datetime import datetime
from typing import Literal

import httpx

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.app import correct, detail, jobs, options, places, regions, schedule, store, transit


app = FastAPI(title="지원금 찾기 api")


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


@app.exception_handler(store.FetchError)
async def _fetch_error(request: Request, exc: store.FetchError):
    """정부24 API 를 받지 못함 → 502 (다른 방법으로 대신하지 않음)"""
    return _error(502, str(exc))


@app.exception_handler(correct.BadRow)
async def _bad_row(request: Request, exc: correct.BadRow):
    """보정표(corrections.csv)에 모르는 값 → 500 (어느 줄인지 알려 줌, 그 줄을 건너뛰지 않음)"""
    return _error(500, str(exc))


@app.exception_handler(store.NoKey)
async def _no_key(request: Request, exc: store.NoKey):
    """DATA_GO_KR_KEY 없음 → 503"""
    return _error(503, str(exc))


class Me(BaseModel):
    """나 (받는 사람에 '나'를 골랐을 때)"""
    age: int = Field(ge=0, le=120)
    sex: Literal["M", "F"]
    work: str = "none"           # options.WORK, 기본 일 안 함
    codes: list[str] = []        # options.SELF_CODES


class Child(BaseModel):
    age: int | None = Field(default=None, ge=0, le=40)   # None = 태어날 아이
    work: str = "none"           # options.WORK, 만 18세 이상만 쓴다
    codes: list[str] = []        # options.CHILD_CODES


class Parent(BaseModel):
    age: int = Field(ge=30, le=120)
    together: bool = False       # 같이 사는지
    work: str = "none"           # options.PARENT_WORK
    codes: list[str] = []        # options.PARENT_CODES


class Profile(BaseModel):
    """화면에서 보내는 내 상황 (입력 트리: 사는 곳 → 받는 사람 → 고른 사람마다 → 우리 집). 자세한 건 options.py"""
    region: str = Field(min_length=7, max_length=7)   # 시군구 코드 (세종 · 제주는 시도 코드), regions.py
    targets: list[Literal["self", "child", "parent"]] = Field(min_length=1)
    me: Me | None = None
    children: list[Child] = Field(default=[], max_length=8)
    parents: list[Parent] = Field(default=[], max_length=4)
    spouse: bool = False          # 기본 없음
    kids: str = "none"            # 자녀를 안 골랐을 때 자녀 수 (options.KIDS), 기본 없음
    pregnancy: str = "none"       # options.PREGNANCY, 기본 없음
    income: str | None = None
    housing: str | None = None    # 사는 집 (options.HOUSING), 필수 (없으면 options.check 가 400)
    codes: list[str] = []         # 우리 집 해당 (options.HOUSE_CODES)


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
async def results(p: Profile):
    """고른 지역의 서비스를 받아 두고(store, 하루 보관) 코드로 거른 뒤(1차) 보정표(correct)로 다시 거른다(2차).
    job_id 와 결과를 돌려준다 (같은 상황이면 1시간 동안 같은 작업). 보정표에 아직 없는 서비스는 숨김(unchecked 개수만)"""
    profile = p.model_dump()
    options.check(profile)
    job_id, job = jobs.start(profile, await store.load(profile["region"]))
    return {"job_id": job_id, **job.view()}


@app.get("/results/jobs/{job_id}")
def result_job(job_id: str):
    """판정 결과 (상세 · 지도에서 다시 볼 때)"""
    return {"job_id": job_id, **_job(job_id).view()}


@app.get("/results/jobs/{job_id}/map")
def result_map(job_id: str, lat: float | None = None, lng: float | None = None):
    """지도: 내 위치(lat · lng, 없으면 시군구청) 근처에서 결과 지원금을 신청할 곳을 종류마다 가장 가까운 곳 하나씩"""
    job = _job(job_id)
    try:
        return places.map_get(job.view()["items"], regions.get(job.profile["region"])["name"], lat, lng)
    except places.NoKey as e:
        return _error(503, str(e))
    except Exception:  # noqa: BLE001 — 카카오 검색 오류
        return _error(502, "주변 기관을 찾지 못했어요 (카카오 검색 오류)")


@app.get("/results/jobs/{job_id}/{benefit_id}")
def result_trace(job_id: str, benefit_id: str):
    """판정 과정: 원문 → 보정표 조건 → 조건마다 충족/불충족/모름 → 최종 판정"""
    t = _job(job_id).trace(benefit_id)
    if t is None:
        raise HTTPException(404, "이 작업에서 판정한 지원금이 아닙니다 (1차 거르기에서 빠졌어요)")
    return t


@app.get("/results/{benefit_id}")
async def result(benefit_id: str):
    """지원금 하나의 상세 (서비스 · 정부24 상세는 받아 둔 것, 없으면 그때 받음)"""
    if not benefit_id.isdigit():
        raise HTTPException(404, "지원금을 찾을 수 없습니다")
    s = await store.service(benefit_id)
    if s is None:
        raise HTTPException(404, "지원금을 찾을 수 없습니다")
    return detail.get(s, await store.detail(benefit_id))


class Point(BaseModel):
    lat: float = Field(strict=True, ge=33, le=39)
    lng: float = Field(strict=True, ge=124, le=132)


class RouteRequest(BaseModel):
    start: Point
    end: Point


@app.get("/places")
def place_search(q: str = Query(min_length=1, max_length=100)):
    """등록할 장소를 이름으로 찾는다."""
    if not q.strip():
        return _error(400, "검색할 장소를 입력해 주세요.")
    try:
        return {"places": places.candidates(q.strip())}
    except places.NoKey:
        return _error(503, "KAKAO_REST_KEY 가 없어요.")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return _error(502, "장소 검색 정보를 받지 못했어요.")


@app.post("/routes")
def route_search(body: RouteRequest):
    """출발·도착 좌표 사이의 대중교통 경로."""
    try:
        return transit.get(body.start.model_dump(), body.end.model_dump(), datetime.now(transit.SEOUL))
    except places.NoKey:
        return _error(503, "KAKAO_REST_KEY 가 없어요.")
    except transit.BadRoute as e:
        return _error(400, str(e))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return _error(502, "대중교통 경로 정보를 받지 못했어요.")

class ScheduleText(BaseModel):
    text: str = Field(min_length=1, max_length=200)


@app.post("/schedules/parse")
def schedule_parse(body: ScheduleText):
    if not body.text.strip():
        return _error(400, "읽을 일정을 적어 주세요.")
    try:
        return schedule.parse(body.text)
    except schedule.ParseError as e:
        return _error(e.status, str(e))
