# 지원금 찾기

내 상황 → 정부·서울시·자치구(광진·송파·강동) 공공서비스 중 받을 수 있는 것. 구조와 주소는 README.md.

- api(FastAPI 8001): `api/app/main.py` 주소만. 고를 것·입력 검사 `options.py`, 1차 거르기 `search.py`, 판정 작업 `jobs.py`(메모리), 상세 `detail.py`
- 판정 흐름: 거른 서비스마다 글 해시로 `data/extract_cache.db` 를 찾고, 없는 것만 LLM(`ai.extract`, `claude -p` Haiku)이 `api/app/rules/extract.json` 기준대로 조건을 뽑아 저장 → 뽑은 조건 JSON 을 `judge.py` 코드가 판정 (기준 값도 judge.py 상수). LLM 은 판정하지 않는다. 판정을 프롬프트로 조정하지 않고 judge.py 를 고친다
- LLM 호출이 실패하거나 서비스를 빠뜨리면 작업은 failed → `GET /results/jobs/{id}` 가 502 `{"error"}`. 다시 묻기 · 다른 방법으로 대신하기는 넣지 않는다
- ui(Django 8000, DB 없음): `ui/pages/views.py` 는 api 를 부르고 템플릿에 넘기기만. 결과 화면은 판단 중 `/results/part` 를 1초마다 다시 그린다
- 키 · 설정은 `.env` 를 실행할 때 환경변수로 넣는다 (`./dev.sh` · `uv run --env-file .env` · compose `env_file`). 코드는 `os.environ` 만 읽고 `.env` 를 직접 열지 않는다
- 에러는 `{"error": "메시지"}`. api 주소는 `/api`·버전 접두어 없이 GET·POST 만

## 폴더 규칙
파일은 "누가, 언제 쓰나"로 둔다. 새 파일도 이 표에 맞는 곳에 넣고, 맞는 곳이 없으면 먼저 물어본다.

| 위치 | 넣는 것 |
|---|---|
| 프로젝트 최상위 | `api/` `ui/` `bench/` `docs/` `data/` 와 실행·설정 파일(README · CLAUDE.md · Dockerfile · compose · dev.sh · requirements)만. 기획 메모·시안 같은 지난 문서는 두지 않고 지운다 |
| `api/` 최상위 | `__init__.py` 만 |
| `api/app/` | 서버가 돌 때 불러오거나 읽는 것: 코드, `rules/`, `migrations/`. 파일 하나 = 하는 일 하나. 한 가지 일을 두 파일로 쪼개지 않고, 한 곳에서만 쓰는 몇십 줄짜리 도우미는 쓰는 파일 안에 둔다 |
| `api/scripts/` | 사람이 직접 돌리는 명령 (데이터 받기 · DB 만들기 · bench 등). 서버가 import 하지 않는다 |
| `api/tests/` | 테스트 |
| `ui/` 최상위 | `manage.py` 와 폴더만 |
| `ui/config/` | Django 설정 |
| `ui/pages/` | 화면 코드 · `templates/` · `css/` |
| `bench/` | `cases.json` · `baseline.json` (측정 기록 `runs/` 는 git 제외) |
| `docs/` | 설명 그림 png 와 그 원본 `src/` |
| `data/` | 스크립트로 만드는 원본 · DB (git 제외) |

## 작업할 때는 스킬 먼저
아래 일은 명령을 바로 치지 말고 해당 스킬을 먼저 연다 (`.claude/skills/`).

| 일 | 스킬 |
|---|---|
| 서버 띄우기·끄기·재시작·로그 | `local-up` (`./dev.sh`) |
| 판단 시간·비용 재기, 설정 비교, 기준 결과 | `bench` |
| 룰 추가 · 판정 기준 바꾸기, 못 뽑은 것 · 빠뜨림 줄이기 | `rules` |
| 데이터 다시 받기, DB 다시 만들기, migration | `data-refresh` |
| 커밋 | `commit` |

## 커밋
`종류/내용` 한 줄 (feat · fix · refactor · docs · chore). Claude 공동 작성자를 넣지 않는다. 자세한 건 commit 스킬.

## 테스트
`python3 -m unittest discover -s api/tests -t .` (AI 를 부르지 않음, 데이터 없이 돈다). CI(`.github/workflows/ci.yml`)도 같은 것을 돌린다.
