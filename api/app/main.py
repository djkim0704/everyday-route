"""자주 가는 길의 FastAPI 주소와 공통 오류 응답."""
from datetime import datetime
from typing import Annotated

import httpx

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from starlette.exceptions import HTTPException

from api.app import arrivals, places, schedule, transit, walk


app = FastAPI(title="자주 가는 길")


def _error(status: int, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    """에러 응답 {"error": 메시지} 를 만든다"""
    return JSONResponse({"error": message}, status_code=status, headers=headers)


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    """HTTPException(404 등) → {"error"}"""
    return _error(exc.status_code, str(exc.detail), exc.headers)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """입력 형식 오류 → 400. 첫 번째 오류의 위치와 이유만 알려 준다"""
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return _error(400, f"{where}: {first.get('msg', '잘못된 요청')}")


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


@app.post("/routes/walk")
def walk_search(body: RouteRequest):
    """출발·도착 좌표 사이의 도보 경로."""
    try:
        return walk.get(body.start.model_dump(), body.end.model_dump())
    except places.NoKey:
        return _error(503, "KAKAO_REST_KEY 가 없어요.")
    except transit.BadRoute as e:
        return _error(400, str(e))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return _error(502, "걷는 경로 정보를 받지 못했어요.")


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


ArrivalText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class ArrivalRequest(BaseModel):
    lines: list[ArrivalText] = Field(min_length=1, max_length=8)
    types: list[ArrivalText] = Field(min_length=1, max_length=8)
    stops: list[ArrivalText] = Field(min_length=2, max_length=100)


@app.post("/arrivals")
def arrival_search(body: ArrivalRequest):
    try:
        return {"trains": arrivals.get(body.lines, body.types, body.stops)}
    except arrivals.Unavailable as e:
        return _error(502, str(e))
