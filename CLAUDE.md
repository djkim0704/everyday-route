# 지원금 찾기

사는 곳(시도 · 시군구) · 내 상황 → 정부 · 시도 · 시군구 공공서비스 중 받을 수 있는 것. 지역은 정부24 소관기관코드(`api/app/regions.json`). 구조와 주소는 README.md.

- api(FastAPI 8001): `api/app/main.py` 주소만. 고를 것·입력 검사 `options.py`, 1차 거르기 `search.py`, 판정 작업 `jobs.py`(메모리), 상세 `detail.py`
- 흐름: 1차 거르기(코드, 넉넉하게) → LLM 이 미리 정리해 둔 조건으로 `judge.py` 가 판정. 사용자가 찾을 때 LLM 을 부르지 않는다
- 정리: `api/scripts/prepare.py` 가 전국 서비스를 조회수 순 앞에서부터 N개씩 LLM(`ai.extract`, `claude -p` Haiku)으로 `api/app/rules/extract.json` 기준대로 조건 · 줄마다 이유를 뽑고 → `verify.py` 가 코드로 검토(근거 구절 · 숫자 · 정부24 코드) → 로컬 저장소(`cache.py`, `api/app/extracted.jsonl`, git 제외)에 쌓는다. 검토 결과는 판정을 바꾸지 않고, 검토표(`--export` CSV → 구글 시트)를 보며 extract.json 을 고치는 데 쓴다. 정리 안 된 서비스는 결과에 없고 개수(pending)만
- LLM 은 판정하지 않는다. 판정을 프롬프트로 조정하지 않고 judge.py 를 고친다 (기준 값도 judge.py 상수)
- prepare 에서 LLM 호출이 실패하거나 서비스를 빠뜨리면 다시 묻지 않고 멈춘다 (정리한 것은 남고, 다시 돌리면 그다음부터). 다른 방법으로 대신하기는 넣지 않는다
- ui(Django 8000, DB 없음): `ui/pages/views.py` 는 api 를 부르고 템플릿에 넘기기만. 결과는 정리된 조건으로 바로 나온다
- 키 · 설정은 `.env` 를 실행할 때 환경변수로 넣는다 (`./dev.sh` · `uv run --env-file .env` · compose `env_file`). 코드는 `os.environ` 만 읽고 `.env` 를 직접 열지 않는다
- 에러는 `{"error": "메시지"}`. api 주소는 `/api`·버전 접두어 없이 GET·POST 만

## 폴더 규칙
파일은 "누가, 언제 쓰나"로 둔다. 새 파일도 이 표에 맞는 곳에 넣고, 맞는 곳이 없으면 먼저 물어본다.

| 위치 | 넣는 것 |
|---|---|
| 프로젝트 최상위 | `api/` `ui/` `bench/` `docs/` 와 실행·설정 파일(README · CLAUDE.md · Dockerfile · compose · dev.sh · requirements)만. 기획 메모·시안 같은 지난 문서는 두지 않고 지운다 |
| `api/` 최상위 | `__init__.py` 만 |
| `api/app/` | 서버가 돌 때 불러오거나 읽는 것: 코드, `rules/`, 지역 표 `regions.json`(build_regions 가 만듦), 정리된 조건 `extracted.jsonl`(prepare 가 만듦, 로컬만 · git 제외). 파일 하나 = 하는 일 하나. 한 가지 일을 두 파일로 쪼개지 않고, 한 곳에서만 쓰는 몇십 줄짜리 도우미는 쓰는 파일 안에 둔다 |
| `api/scripts/` | 사람이 직접 돌리는 명령 (prepare · bench · build_regions 등). 서버가 import 하지 않는다 |
| `api/tests/` | 테스트 |
| `ui/` 최상위 | `manage.py` 와 폴더만 |
| `ui/config/` | Django 설정 |
| `ui/pages/` | 화면 코드 · `templates/` · `css/` |
| `bench/` | `cases.json` · `baseline.json` (측정 기록 `runs/` 는 git 제외) |
| `docs/` | 설명 그림 png 와 그 원본 `src/` |

## 작업할 때는 스킬 먼저
아래 일은 명령을 바로 치지 말고 해당 스킬을 먼저 연다 (`.claude/skills/`).

| 일 | 스킬 |
|---|---|
| 서버 띄우기·끄기·재시작·로그 | `local-up` (`./dev.sh`) |
| 예시 판정을 기준 결과와 비교, 기준 결과 | `bench` |
| 룰 추가 · 판정 기준 바꾸기, 못 뽑은 것 · 빠뜨림 줄이기 | `rules` |
| 커밋 | `commit` |

## 커밋
`종류/내용` 한 줄 (feat · fix · refactor · docs · chore). Claude 공동 작성자를 넣지 않는다. 자세한 건 commit 스킬.

## 테스트
`python3 -m unittest discover -s api/tests -t .` (AI 를 부르지 않음, 데이터 없이 돈다). CI(`.github/workflows/ci.yml`)도 같은 것을 돌린다.
