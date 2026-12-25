# 자주 가는 길

자주 가는 곳과 출발 시각을 등록해 두면 출발할 때 지도에서 대중교통 경로를 볼 수 있는 웹 앱이다.

- 요일 반복 또는 날짜 하루로 일정을 등록한다. 한국 시각으로 등록한 출발 시각의 앞뒤 30분에는 해당 경로를 자동으로 찾는다.
- 지도에서 목적지를 바로 검색할 수 있다. 현재 위치를 받지 못하면 출발지도 검색한다. 전체 · 버스만 · 지하철만 중에서 경로를 골라 볼 수 있다.
- 등록 화면에서 문장으로 일정을 읽어 폼을 채울 수 있다. 장소와 시각을 확인한 뒤 저장한다.

## 주소

| 화면 | UI (Django, 8000) | API (FastAPI, 8001) | 바깥 서비스 |
|---|---|---|---|
| 지도 첫 화면 | GET `/` | — | 브라우저 위치 · 카카오 지도 JS SDK |
| 장소 등록 · 관리 | GET `/go` | — | 브라우저 기기 저장 |
| 장소 이름 검색 | GET `/go/places?q=` | GET `/places?q=` | 카카오 로컬 키워드 검색 (최대 10개) |
| 대중교통 경로 조회 | POST `/go/route` | POST `/routes` | 카카오맵 대중교통 경로 (전체 · 버스만 · 지하철만 각각 빠른 3개, 중복 제외 최대 9개) |
| 도보 경로 조회 | POST `/go/walk` | POST `/routes/walk` | 카카오맵 도보 경로 |
| 지하철 첫 열차 도착 | POST `/go/arrivals` | POST `/arrivals` | 서울시 지하철 실시간 도착정보 (OA-12764) |
| 말로 적은 일정 읽기 | POST `/go/parse` | POST `/schedules/parse` | 로컬 Codex CLI → OpenAI |

API 오류는 `{"error": "메시지"}`로 응답한다. API 상태 확인은 GET `/openapi.json`을 쓴다.

```text
앱 열기  → 이 기기의 일정 확인 → 출발 전후 30분에 해당하면 등록 경로 조회
검색     → 목적지 선택 → 현재 위치 또는 고른 출발지 → 경로 조회
말로 등록 → 문장 읽기 → 폼 채우기 → 사용자가 확인하고 저장
```

- 등록한 장소·일정과 최근 찾은 목적지 최대 5개는 브라우저 `localStorage`에 저장된다. 화면을 열 때는 현재 위치를 지도 표시에 쓰고, 현재 위치가 출발지일 때는 경로 조회의 POST 본문으로 보낸다. 현재 위치는 저장하지 않는다.
- 말로 등록에서 ‘읽기’를 누르면 적은 문장을 OpenAI에 보낸다. 이 기능은 이 컴퓨터의 Codex 로그인을 사용하는 시연용이며 Docker·배포 환경에서는 동작하지 않는다. 앱을 열 때는 LLM을 부르지 않는다.
- 첫 탈것이 지하철이고 이용할 수 있는 서울시 정보가 있으면 첫 열차 도착을 반영한다. 버스와 이후 구간은 예상 시간이다. 장소 검색 결과는 서버 메모리에서 24시간 재사용한다.

## 폴더

- `api/app/`에 FastAPI 주소(`main.py`), 장소 검색(`places.py`), 대중교통 경로(`transit.py`), 도보 경로(`walk.py`), 서울 지하철 도착(`arrivals.py`), 일정 읽기(`schedule.py`)를 둔다.
- `api/tests/`에 외부 호출을 흉내 내는 테스트를 둔다.
- `ui/config/`에 Django 설정을 둔다. `ui/pages/`에서 API를 연결하고 지도·등록 화면을 렌더링한다.

## 실행

`.env`에 `KAKAO_REST_KEY`(장소 검색·대중교통 경로·도보 경로)와 `KAKAO_JS_KEY`(지도 화면)를 설정한다. 지하철 실시간에는 선택 사항인 `SEOUL_SUBWAY_KEY`를 쓴다. 없으면 서울역만 샘플 키로 조회한다. 지도 JS 키에는 카카오 콘솔에서 사용하는 Web 도메인(예: `http://localhost:8000`)을 등록한다.

```sh
./dev.sh up
# Docker로 실행할 때
docker compose up --build
```

화면은 http://127.0.0.1:8000, API 문서는 http://127.0.0.1:8001/docs에서 연다. 로컬 상태·로그는 `./dev.sh status`, `./dev.sh logs api` 또는 `./dev.sh logs ui`로 확인한다.

## 테스트

```sh
uv run --no-project --with-requirements requirements.txt python -m unittest discover -s api/tests -t .
(cd ui && uv run --no-project --with-requirements ../requirements.txt python manage.py check)
bash -n dev.sh
```

CI에서 문법 검사, unittest, Django 설정 검사, 스킬 형식 검사를 실행한다. 테스트에서는 카카오나 Codex에 실제로 요청하지 않는다.

이전 버전(지원금 찾기)은 태그 `benefits-final`
