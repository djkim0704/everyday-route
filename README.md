# 지원금 찾기

사는 곳(시도 · 시군구)과 내 상황을 넣으면 정부 · 시도 · 시군구 공공서비스 중 받을 수 있는 것을 골라 준다.

## 구조 (ui → api)
```
api/                FastAPI (8001)
  app/              서버가 돌 때 쓰는 것
    main.py           주소만 (받고 → options · jobs · detail · places 부르고 → 돌려주기)
    options.py        입력 트리(필수: 사는 곳 · 받는 사람 하나(나·자녀·부모님) · 나이 · 나의 성별 / 사는 집 / 하는 일 · 해당하면 · 배우자 · 자녀 · 임신·출산: 기본 없음 / 선택: 소득, 안 채우면 모름), 상황 검사,
                      상황 → 받는 사람별 정보 · 우리 집 코드(1인가구 · 한부모 · 다자녀 · 무주택은 계산)
    regions.py        지역 표(regions.json, 시도 16 · 시군구 227 · 시도 교육청의 정부24 소관기관코드): 드롭다운 · 지역 코드 → 이름 · 기관 코드
    search.py         1차 거르기: 지역(소관기관코드) · 사용자구분 · 지원유형(현금 · 융자 · 장학금) · 지원조건 코드 (나이 코드는 고른 사람 중 한 명이라도 맞으면 통과, AI 없음)
    jobs.py           판정 작업: 1차로 거른 서비스 중 보정표에 있는 것은 judge 로 다시 판정(2차), 없는 것은 숨김(unchecked 개수만), 작업 보관 (메모리, 같은 상황 · 같은 보정표면 1시간 재사용)
    correct.py        2차 거르기 보정표: rules/corrections.csv(구글 시트 '보정' 탭을 내려받은 것, 사람이 글을 읽고 정리) → 판정할 줄 (나이는 그리고, 대상 · 가구 · 소득은 또는)
    judge.py          판정할 줄을 코드로 판정: 서비스의 받는 사람(for)마다, 조건마다 충족/불충족/모름 → 해당 · 해당 안 됨 (모름은 거르지 않고 depends 로 남겨 결과 탭으로)
    detail.py         지원금 하나의 상세 (서류 · 신청 주소 · 문의처 · 법령)
    places.py         카카오 로컬 검색: 지도에서 가까운 신청 기관 찾기 · 자주 가는 길의 장소 등록
    transit.py        카카오 대중교통 경로·지도 좌표 조회 · 한국 시각에 맞춰 심야 버스 거르기
    schedule.py       말로 적은 일정 읽기 (로컬 Codex 시연용)
    store.py          서비스 데이터: 고른 지역(기관 코드) + 전국(중앙부처 · 공공기관) 서비스와 지원조건 코드를 정부24 API 로 그때 받아 메모리에 하루 보관, 상세는 열 때 하나씩, sheet_rows 용 전국 전체(load_all). 실패하면 502
    rules/corrections.csv 보정표 (구글 시트에서 내려받아 덮어씀)
  scripts/          사람이 직접 돌리는 명령: sheet_rows(보정표에 넣을 다음 서비스 N개 CSV) · bench(예시 판정을 기준과 비교) · build_regions(지역 표 다시 만들기)
  tests/            테스트 (AI 안 부름, 데이터 없이)
ui/                 Django (8000), DB 없음
  manage.py
  config/           settings.py · urls.py · wsgi.py
  pages/            views.py(화면 연결) · urls.py · api.py(api 호출 함수)
    templates/        base · index(입력 트리) · results(결과: 목록|지도 탭) · _results_body(판정이 끝난 결과 본문) · detail(상세) · home(지도 첫 화면) · go(장소 관리) · _go_rules(기기 저장·시간대 판정)
    css/              app.css
bench/              cases.json(예시 상황) · baseline.json(기준 결과) · runs/(측정 기록, git 제외)
docs/               설명 그림 png · src/(그림을 만드는 html)
```
주소(main.py)·화면(views.py)은 얇게 두고 일은 하는 일별 파일에 둔다.
흐름: 1차 거르기(정부24 지원조건 코드, 넉넉하게) → 2차 보정표 판정(사람이 정리한 조건으로 judge 판정) → '해당' 전부. 판정은 작업을 만들 때 끝나고, search.run 순서(시도 · 시군구 것 먼저, 그다음 조회수)와 판정 이유(reason)를 그대로 보여 준다. API 응답의 status 는 항상 done, error 는 None 이다.
보정표는 구글 시트 '지원금 정리 시트'의 '보정' 탭(쓰는 값은 '값 목록' 탭). 코드로는 '누구나'인 서비스를 조회수 순으로 넣고, 사람이 원문을 읽고 받는 사람 · 나이 · 대상 · 가구 · 소득 · 신청할 곳을 채운 뒤 '정리함'을 체크한다.
다 채우면 보정 탭을 CSV 로 내려받아 `api/app/rules/corrections.csv` 에 덮어쓴다 (모르는 값이 있으면 api 가 몇 번째 줄인지 알려 주고 멈춘다). 다음 서비스는 `api/scripts/sheet_rows.py --count 100 --out 다음.csv` 로 뽑아 시트에 행 추가.

## 주소
| 화면 (ui, 8000) | 부르는 api (8001) | 하는 일 |
|---|---|---|
| `/benefits` 지원금 입력 (트리) | `GET /options` | 고를 수 있는 지역(시도 → 시군구) · 받는 사람 · 사람마다 묻는 것 · 우리 집 · 소득 구간 |
| `/results` 결과 (목록 \| 지도 탭 `?view=map`, 모르는 정보별 탭 `?only=`, 소득 구간 필터 `?inc=`) | `POST /results` | 고른 지역 · 전국 서비스를 받아 두고(store, 하루) 코드로 거른 뒤(1차) 보정표로 다시 걸러(2차) `job_id` · 결과(`searched` 1차 수 · `corrected` 보정표로 본 수 · `unchecked` 보정표에 없어 숨긴 수) (같은 상황 · 같은 보정표면 1시간 동안 같은 작업) |
| `/results?view=map` 지도 탭 · `/results/map?job=&lat=&lng=` | `GET /results/jobs/{job_id}/map?lat=&lng=` | 내 위치(없으면 시군구청) 근처에서 결과 지원금을 신청할 곳을 종류마다 가장 가까운 곳 하나씩 + 지원금 목록 · 온라인만 · 곳 모름 |
| `/results/{id}?job=` 상세 위 판정 과정 | `GET /results/jobs/{job_id}/{benefit_id}` | 원문 → 보정표 조건(`checked` 보정표로 봤는지 · `memo`) → 조건마다 충족/불충족/모름 → 최종 |
| `/results/{id}` 상세 | `GET /results/{id}` | 지원금 하나의 상세 + 서류(`docs` · `docs_self` · `docs_official`) · `apply_url` · `contact` · 근거(`laws` · `local_laws`) |
| `/` 지도 첫 화면 | `POST /routes` | 현재 위치 표시 · 등록한 출발 시각 전후 30분에 경로 조회 · 목적지 검색 |
| `/go` 장소 관리 | — | 장소 · 요일 반복 또는 하루 일정 · 출발 시각 등록 및 삭제 (기기에 저장) |
| `/go/places?q=` | `GET /places?q=` | 장소 이름 검색 (최대 5개) |
| `POST /go/route` | `POST /routes` | 출발 · 도착 좌표로 경로 조회 (전체 · 버스만 · 지하철만 각각 빠른 3개, 중복 제외 최대 9개, 실시간 도착 미반영) |
| `POST /go/parse` | `POST /schedules/parse` | 말로 적은 문장을 읽어 등록 폼 채우기 |

에러는 `{"error": "메시지"}` + 4xx/5xx.

## 처음 세팅
1. `.env`
   ```
   DATA_GO_KR_KEY=공공데이터포털 인증키
   KAKAO_REST_KEY=카카오 REST API 키 (장소 검색 · 대중교통 경로)
   ```
2. 데이터: 서비스 목록은 미리 받아 두지 않는다. 지역을 고르면 그 지역 · 전국 서비스와 지원조건 코드를 정부24 API 로 받아 하루 둔다 (처음 한 번 약 1.5초)
3. 보정표: 시트의 '보정' 탭을 CSV 로 내려받아 `api/app/rules/corrections.csv` 에 둔다. 보정표에 없는 서비스는 1차 결과 그대로 나온다

## 개발 workflow
- Claude Code 스킬 (`.claude/skills/`, 안내는 `CLAUDE.md`): `local-up`(./dev.sh 로 띄우기·끄기) · `bench`(예시 판정 비교) · `commit`(커밋 규칙) · `rules`(보정표 · 판정 고치기)
- 로컬 실행: `./dev.sh up | down | restart | status | logs [api|ui]`
- 테스트: `uv run --no-project --with-requirements requirements.txt python -m unittest discover -s api/tests -t .` (AI 없이, 데이터 없이)
- CI: `.github/workflows/ci.yml` 푸시·PR 마다 문법 · 테스트 · Django check · 스킬 형식 (모델 안 부름)
- 커밋: `종류/내용` 한 줄 (feat · fix · refactor · docs · chore)

## 데이터 출처
| 표 | 출처 |
|---|---|
| 서비스 · 지원조건 · 상세 | 행정안전부 공공서비스(혜택) 정보 API (gov24: serviceList · supportConditions · serviceDetail) |
| 지역 표 (시도 · 시군구 · 교육청 코드) | 같은 API serviceList 의 소관기관코드 (`api/scripts/build_regions.py` 로 만들어 `api/app/regions.json` 에 둠) |
| 자주 가는 길의 경로 | 카카오맵 대중교통 경로 REST API (경로 결과는 보관하지 않음) |
| 지도의 신청할 곳 (주민센터 · 시군구청 · 보건소 …) | 카카오 로컬 키워드 검색 (검색 결과를 프로세스 메모리에 24시간 재사용) |

## 실행

- 현재 위치는 직접 검색한 목적지의 경로를 조회할 때만 POST 본문으로 보내고 저장하지 않는다. 등록한 경로는 등록 출발지를 쓴다.
- 실행 중 LLM은 `/go`에서 사용자가 ‘읽기’를 눌렀을 때만 사용한다. 이 컴퓨터의 Codex 로그인을 사용하는 시연 기능이며 Docker·배포 환경에서는 동작하지 않는다. 앱을 열 때는 LLM을 부르지 않는다.

```
docker compose up --build
```
화면 http://127.0.0.1:8000 · API 문서 http://127.0.0.1:8001/docs

### Docker 없이 (맥)
```
./dev.sh up      # 아래 두 줄을 백그라운드로 (.env 를 --env-file 로 넣음)
uv run --no-project --with-requirements requirements.txt --env-file .env uvicorn api.app.main:app --port 8001 --reload
cd ui && API_BASE=http://127.0.0.1:8001 uv run --no-project --with-requirements ../requirements.txt --env-file ../.env python manage.py runserver 8000
```

키 (.env, 실행할 때 환경변수로 들어감 · 코드는 os.environ 만 읽음): `DATA_GO_KR_KEY`(데이터) · `KAKAO_REST_KEY`(장소·기관 검색과 대중교통 경로, api) · `KAKAO_JS_KEY`(첫 화면과 지원금 지도, ui · 카카오 콘솔 Web 도메인에 http://localhost:8000 등록).

결과 화면 위 점선 상자: 1차로 거른 수 · 보정표로 다시 본 수 · 보정 전 수 (막대는 보정표로 본 비율).
