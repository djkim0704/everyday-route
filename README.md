# 지원금 찾기

내 상황을 넣으면 정부·서울시·자치구(광진·송파·강동) 공공서비스 중 받을 수 있는 것을 골라 준다.

## 구조 (ui → api)
```
api/                FastAPI (8001)
  app/              서버가 돌 때 쓰는 것
    main.py           주소만 (받고 → options · jobs · detail · places 부르고 → 돌려주기)
    options.py        입력 트리(사는 곳 → 받는 사람 나·자녀·부모님 → 사람마다 → 우리 집) · 추가 질문, 상황 검사,
                      상황 → 받는 사람별 정보 · 우리 집 코드(1인가구 · 한부모 · 다자녀 · 무주택은 계산)
    search.py         1차 거르기: 지역 · 사용자구분 · 지원조건 코드 (나이 코드는 고른 사람 중 한 명이라도 맞으면 통과, AI 없음)
    jobs.py           판정 작업: 저장된 조건 찾기 → 없는 것만 LLM 뽑기 → judge 로 판정, 작업 보관 (메모리, 같은 상황은 1시간 재사용)
    ai.py             LLM 조건 뽑기: extract.json 읽기 → 프롬프트 → claude -p (Haiku) → 결과 다듬기(normalize)
    judge.py          뽑은 조건 JSON 을 코드로 판정: 서비스의 받는 사람(for)마다, 조건마다 충족/불충족/모름 → 해당 · 아마 해당 · 확인 필요 · 해당 안 됨
    cache.py          LLM 이 뽑은 조건 저장소 data/extract_cache.db (키 = 뽑기 버전 + 지원대상 + 선정기준 해시)
    detail.py         지원금 하나의 상세 (서류 · 신청 주소 · 문의처 · 법령)
    places.py         지도: 내 위치 근처 신청할 곳(주민센터 · 구청 · 보건소 …)을 카카오 로컬 검색으로 찾기
    store.py          data/app.db 읽기
    rules/extract.json LLM 에게 주는 뽑기 기준 (조건 종류 · 값 · 뽑기 규칙 · 신청할 곳 종류)
    migrations/       표 모양 SQL (001_services · 002_places · 003_details), build_db.py 가 번호 순서로 적용
  scripts/          사람이 직접 돌리는 명령: fetch_all(공공서비스 받기) · fetch_places(신청 장소 받기)
                    build_db(DB 만들기) · bench(판정 시간·비용 재기)
  tests/            테스트 (AI 안 부름, 데이터 없이)
ui/                 Django (8000), DB 없음
  manage.py
  config/           settings.py · urls.py · wsgi.py
  pages/            views.py(화면 연결) · urls.py · api.py(api 호출 함수)
    templates/        base · index(입력 트리) · results(결과: 목록|지도 탭) · _results_body(결과 본문, 판단 중 1초마다 다시 그림) · detail(상세)
    css/              app.css
bench/              cases.json(예시 상황) · baseline.json(기준 결과) · runs/(측정 기록, git 제외)
docs/               설명 그림 png · src/(그림을 만드는 html)
data/
  raw/              공공서비스 API 원본 JSON
    places/         신청 장소 원본 CSV · places.json · geocode.json(OSM 좌표 저장)
  app.db            api 가 읽는 SQLite
```
주소(main.py)·화면(views.py)은 얇게 두고 일은 하는 일별 파일에 둔다. LLM 이 실패하면 다른 방법으로 대신하지 않고 에러를 낸다 (`GET /results/jobs/{id}` 502).

## 주소
| 화면 (ui, 8000) | 부르는 api (8001) | 하는 일 |
|---|---|---|
| `/` 입력 (트리) | `GET /options` | 고를 수 있는 구 · 받는 사람 · 사람마다 묻는 것 · 우리 집 · 소득 구간 |
| `/results` 결과 (목록 \| 지도 탭, `?view=map`) | `POST /results` | 조건으로 거른 뒤 저장된 조건으로 바로 판정하고, 저장 안 된 서비스만 LLM 뽑기를 시작해 `job_id`·지금 상태 (같은 상황이면 1시간 동안 같은 작업) |
| `/results/part?job=` 결과 본문 (판단 중 1초마다) | `GET /results/jobs/{job_id}` | 지금까지 판단한 결과 · 진행(`status` running\|done\|failed, `judged`/`searched`, `done_calls`/`llm_calls`) · 측정(`first_seconds`, `seconds`, `cost_usd`, `tokens_in`·`tokens_out`) |
| `/results?view=map` 지도 탭 · `/results/map?job=&lat=&lng=` | `GET /results/jobs/{job_id}/map?lat=&lng=` | 내 위치(없으면 구청) 근처에서 결과 지원금을 신청할 곳을 종류마다 가장 가까운 곳 하나씩 + 지원금 목록 · 온라인만 · 곳 모름 |
| `/results/{id}?job=` 상세 위 판정 과정 | `GET /results/jobs/{job_id}/{benefit_id}` | 원문 → 뽑은 조건(저장됨 · LLM, 글 해시) → 조건마다 충족/불충족/모름 → 최종 |
| `/results/refine` 추가 질문 답 (POST) | `POST /results` + `extra`·`base_job` | 판단이 끝나면 `questions`(많이 빠진 정보 3개)를 묻고, 답(`income` 또는 `extra`)과 이전 작업 `base_job` 을 주면 '아마 해당'·'확인 필요'만 다시 판단 (`rechecked`) |
| `/results/{id}` 상세 | `GET /results/{id}` | 지원금 하나의 상세 + 서류(`docs` · `docs_self` · `docs_official`) · `apply_url` · `contact` · 근거(`laws` · `local_laws`) |

에러는 `{"error": "메시지"}` + 4xx/5xx.

## 처음 세팅
1. `.env`
   ```
   DATA_GO_KR_KEY=공공데이터포털 인증키
   KAKAO_REST_KEY=카카오 REST API 키 (지금은 안 씀, 결과 저장 불가라 실시간 검색용)
   CLAUDE_CODE_OAUTH_TOKEN=claude setup-token 으로 받은 토큰
   ```
2. 데이터
   ```
   docker compose run --rm api python api/scripts/fetch_all.py
   docker compose run --rm api python api/scripts/fetch_places.py
   docker compose run --rm api python api/scripts/build_db.py
   ```
   build_db.py 는 매번 app.db 를 새로 만든다 (migrations 적용 → 원본으로 채우기 → 개수·좌표 확인 → 통과하면 교체).
   표를 바꾸려면 `api/app/migrations/003_….sql` 을 추가하고 다시 실행.

## 개발 workflow
- Claude Code 스킬 (`.claude/skills/`, 안내는 `CLAUDE.md`): `local-up`(./dev.sh 로 띄우기·끄기) · `bench`(하네스) · `data-refresh`(데이터·DB 다시 만들기) · `commit`(커밋 규칙) · `rules`(뽑기 기준 · 판정 고치기)
- 로컬 실행: `./dev.sh up | down | restart | status | logs [api|ui]`
- 테스트: `python3 -m unittest discover -s api/tests -t .` (가짜 AI 로, 데이터 없이)
- CI: `.github/workflows/ci.yml` 푸시·PR 마다 문법 · 테스트 · Django check · 스킬 형식 (모델 안 부름)
- 커밋: `종류/내용` 한 줄 (feat · fix · refactor · docs · chore)

## 데이터 출처
| 표 | 출처 |
|---|---|
| services · conditions · details | 행정안전부 공공서비스(혜택) 정보 API (gov24: serviceList · supportConditions · serviceDetail) |
| places 주민센터 | 공공데이터포털 광진구·강동구·송파구 동주민센터 현황 (좌표 포함) |
| places 고용센터 · 건보지사 · 연금지사 | 공공데이터포털 고용복지플러스센터 · 건보 지사 · 연금 지사 현황 (주소) |
| places 구청 · 보건소, 지사 좌표 | © OpenStreetMap contributors (ODbL), Nominatim |

`places.accuracy`: `building` 은 그 건물, `street` 는 같은 도로까지만 맞은 근처 좌표 (강동구청 · 광진 건보지사 · 송파 연금지사).

## 실행
```
docker compose up --build
```
화면 http://127.0.0.1:8000 · API 문서 http://127.0.0.1:8001/docs

### Docker 없이 (맥, 토큰 없이 claude 로그인 그대로)
```
./dev.sh up      # 아래 두 줄을 백그라운드로 (.env 를 --env-file 로 넣음)
uv run --no-project --with-requirements requirements.txt --env-file .env uvicorn api.app.main:app --port 8001 --reload
cd ui && API_BASE=http://127.0.0.1:8001 uv run --no-project --with-requirements ../requirements.txt --env-file ../.env python manage.py runserver 8000
```

키 (.env, 실행할 때 환경변수로 들어감 · 코드는 os.environ 만 읽음): `DATA_GO_KR_KEY`(데이터) · `KAKAO_REST_KEY`(주변 기관 검색, api) · `KAKAO_JS_KEY`(지도 화면, ui · 카카오 콘솔 Web 도메인에 http://localhost:8000 등록). 저장소 위치 `EXTRACT_CACHE`. AI 설정: `LLM_MODEL`(기본 haiku), `LLM_EFFORT`(low), `JUDGE_FIRST_CHUNK`(5, 첫 결과를 빨리 띄우려고 첫 묶음만 작게), `EXTRACT_CHUNK`(5), `JUDGE_PARALLEL`(동시에 돌릴 claude -p 수, 12)

결과 화면 위 점선 상자는 측정 바다: 판단 진행, 첫 결과까지 · 전체 시간, AI 호출 수, 비용, 토큰. 예시(송파구 33세 임신 중 380개): 첫 결과 7.2초, 전체 42.9초, 호출 20번, $0.07.
