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
    search.py         1차 거르기: 지역(소관기관코드) · 사용자구분 · 지원조건 코드 (나이 코드는 고른 사람 중 한 명이라도 맞으면 통과, AI 없음)
    jobs.py           판정 작업: 1차로 거른 서비스를 정리된 조건(cache)으로 judge 판정 (LLM 안 부름, 정리 안 된 것은 pending 개수), 작업 보관 (메모리, 같은 상황은 1시간 재사용)
    ai.py             LLM 조건 뽑기: extract.json 읽기 → 프롬프트 → claude -p (Haiku) → 결과 다듬기(normalize, 버린 값 기록). prepare 스크립트만 부른다
    verify.py         뽑은 조건 코드 검토: 근거 구절이 원문에 있는지 · 숫자 · 정부24 코드(나이 · 소득 · 대상)와 맞는지 → issues (판정은 안 바꿈, 뽑기 기준을 고칠 때 봄)
    judge.py          뽑은 조건 JSON 을 코드로 판정: 서비스의 받는 사람(for)마다, 조건마다 충족/불충족/모름 → 해당 · 해당 안 됨 (모름은 거르지 않고 depends 로 남겨 결과 탭으로)
    cache.py          정리된 서비스 저장소: api/app/extracted.jsonl (로컬, git 제외, 키 = 뽑기 버전 + 서비스 글 해시, 조건 · 이유 · 검토). prepare 가 쌓고 api 는 읽기만
    detail.py         지원금 하나의 상세 (서류 · 신청 주소 · 문의처 · 법령)
    places.py         지도: 내 위치 근처 신청할 곳(주민센터 · 시군구청 · 보건소 …)을 카카오 로컬 검색으로 찾기
    store.py          서비스 데이터: 고른 지역(기관 코드) + 전국(중앙부처 · 공공기관) 서비스와 지원조건 코드를 정부24 API 로 그때 받아 메모리에 하루 보관, 상세는 열 때 하나씩, prepare 용 전국 전체(load_all). 실패하면 502
    rules/extract.json LLM 에게 주는 뽑기 기준 (조건 종류 · 값 · 뽑기 규칙 · 신청할 곳 종류)
  scripts/          사람이 직접 돌리는 명령: prepare(전국 서비스를 조회수 순 앞에서부터 N개씩 LLM 정리 · 검토 · 저장, --status · --export 검토표 CSV) · bench(예시 판정을 기준과 비교) · build_regions(지역 표 다시 만들기)
  tests/            테스트 (AI 안 부름, 데이터 없이)
ui/                 Django (8000), DB 없음
  manage.py
  config/           settings.py · urls.py · wsgi.py
  pages/            views.py(화면 연결) · urls.py · api.py(api 호출 함수)
    templates/        base · index(입력 트리) · results(결과: 목록|지도 탭) · _results_body(결과 본문, 판단 중 1초마다 다시 그림) · detail(상세)
    css/              app.css
bench/              cases.json(예시 상황) · baseline.json(기준 결과) · runs/(측정 기록, git 제외)
docs/               설명 그림 png · src/(그림을 만드는 html)
```
주소(main.py)·화면(views.py)은 얇게 두고 일은 하는 일별 파일에 둔다.
흐름: 1차 거르기(코드, 넉넉하게) → 정리된 조건(prepare 가 LLM 으로 미리 정리 · 코드 검토)으로 판정. 사용자가 찾을 때 LLM 을 부르지 않는다.
prepare 에서 LLM 호출이 실패하거나 서비스를 빠뜨리면 다시 묻지 않고 멈춘다 (정리한 것은 남음).

## 주소
| 화면 (ui, 8000) | 부르는 api (8001) | 하는 일 |
|---|---|---|
| `/` 입력 (트리) | `GET /options` | 고를 수 있는 지역(시도 → 시군구) · 받는 사람 · 사람마다 묻는 것 · 우리 집 · 소득 구간 |
| `/results` 결과 (목록 \| 지도 탭 `?view=map`, 모르는 정보별 탭 `?only=`, 소득 구간 필터 `?inc=`) | `POST /results` | 고른 지역 · 전국 서비스를 받아 두고(store, 하루) 조건으로 거른 뒤 정리된 조건으로 판정해 `job_id` · 결과(`searched` 1차 수 · `judged` 판정 수 · `pending` 정리 안 된 수) (같은 상황이면 1시간 동안 같은 작업) |
| `/results/part?job=` 결과 본문 | `GET /results/jobs/{job_id}` | 판정 결과 다시 보기 |
| `/results?view=map` 지도 탭 · `/results/map?job=&lat=&lng=` | `GET /results/jobs/{job_id}/map?lat=&lng=` | 내 위치(없으면 시군구청) 근처에서 결과 지원금을 신청할 곳을 종류마다 가장 가까운 곳 하나씩 + 지원금 목록 · 온라인만 · 곳 모름 |
| `/results/{id}?job=` 상세 위 판정 과정 | `GET /results/jobs/{job_id}/{benefit_id}` | 원문 → 정리된 조건(줄마다 이유 · 코드 검토 issues, 글 해시) → 조건마다 충족/불충족/모름 → 최종 |
| `/results/{id}` 상세 | `GET /results/{id}` | 지원금 하나의 상세 + 서류(`docs` · `docs_self` · `docs_official`) · `apply_url` · `contact` · 근거(`laws` · `local_laws`) |

에러는 `{"error": "메시지"}` + 4xx/5xx.

## 처음 세팅
1. `.env`
   ```
   DATA_GO_KR_KEY=공공데이터포털 인증키
   KAKAO_REST_KEY=카카오 REST API 키 (지금은 안 씀, 결과 저장 불가라 실시간 검색용)
   CLAUDE_CODE_OAUTH_TOKEN=claude setup-token 으로 받은 토큰
   ```
2. 데이터: 서비스 목록은 미리 받아 두지 않는다. 지역을 고르면 그 지역 · 전국 서비스와 지원조건 코드를 정부24 API 로 받아 하루 둔다 (처음 한 번 약 1.5초)
3. 조건 정리: `uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/prepare.py --count 100` 을 앞에서부터 원하는 만큼 (전국 약 9,600개, 100개에 약 $0.07). 정리 안 된 서비스는 결과에 안 나온다

## 개발 workflow
- Claude Code 스킬 (`.claude/skills/`, 안내는 `CLAUDE.md`): `local-up`(./dev.sh 로 띄우기·끄기) · `bench`(예시 판정 비교) · `commit`(커밋 규칙) · `rules`(뽑기 기준 · 판정 고치기)
- 로컬 실행: `./dev.sh up | down | restart | status | logs [api|ui]`
- 테스트: `python3 -m unittest discover -s api/tests -t .` (가짜 AI 로, 데이터 없이)
- CI: `.github/workflows/ci.yml` 푸시·PR 마다 문법 · 테스트 · Django check · 스킬 형식 (모델 안 부름)
- 커밋: `종류/내용` 한 줄 (feat · fix · refactor · docs · chore)

## 데이터 출처
| 표 | 출처 |
|---|---|
| 서비스 · 지원조건 · 상세 | 행정안전부 공공서비스(혜택) 정보 API (gov24: serviceList · supportConditions · serviceDetail) |
| 지역 표 (시도 · 시군구 · 교육청 코드) | 같은 API serviceList 의 소관기관코드 (`api/scripts/build_regions.py` 로 만들어 `api/app/regions.json` 에 둠) |
| 지도의 신청할 곳 (주민센터 · 시군구청 · 보건소 …) | 카카오 로컬 키워드 검색 (결과가 올 때 실시간, 저장 안 함) |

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

키 (.env, 실행할 때 환경변수로 들어감 · 코드는 os.environ 만 읽음): `DATA_GO_KR_KEY`(데이터) · `KAKAO_REST_KEY`(주변 기관 검색, api) · `KAKAO_JS_KEY`(지도 화면, ui · 카카오 콘솔 Web 도메인에 http://localhost:8000 등록). AI 설정(prepare 만 씀): `LLM_MODEL`(기본 haiku), `LLM_EFFORT`(low). 묶음 크기 · 동시 실행 수는 prepare 의 `--chunk`(5) · `--parallel`(8)

결과 화면 위 점선 상자는 측정 바다: 판단 진행, 첫 결과까지 · 전체 시간, AI 호출 수, 비용, 토큰. 예시(송파구 33세 임신 중 380개): 첫 결과 7.2초, 전체 42.9초, 호출 20번, $0.07.
