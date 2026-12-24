# 지원금 찾기

사는 곳(시도 · 시군구) · 내 상황 → 정부 · 시도 · 시군구 공공서비스 중 받을 수 있는 것. 지역은 정부24 소관기관코드(`api/app/regions.json`). 구조와 주소는 README.md.

- api(FastAPI 8001): `api/app/main.py` 주소만. 고를 것·입력 검사 `options.py`, 1차 거르기 `search.py`, 2차 보정표 `correct.py`, 판정 `judge.py`, 판정 작업 `jobs.py`(메모리), 상세 `detail.py`, 장소 검색 `places.py`, 대중교통 경로 `transit.py`, 말로 적은 일정 `schedule.py`
- 흐름: 1차 거르기(정부24 지원조건 코드, 넉넉하게) → 2차 보정표 판정(사람이 원문을 읽고 정리한 조건을 `judge.py` 가 판정) → '해당' 전부. 판정은 작업을 만들 때 끝나고, search.run 순서(시도 · 시군구 것 먼저, 그다음 조회수)와 판정 이유(reason)를 그대로 보여 준다.
- 보정표: 구글 시트 '지원금 정리 시트'의 '보정' 탭(쓰는 값은 '값 목록' 탭)을 CSV 로 내려받아 `api/app/rules/corrections.csv` 에 덮어쓴다. '정리함'을 체크한 줄만, 서비스ID 가 같은 서비스에만 쓴다. '뺌'은 결과에서 아예 빼고(특정 직업 · 다른 지역 등), '남김'은 지원유형이 현금 · 융자 · 장학금이 아니어도 살린다 (1차는 이 세 유형만 남김). 보정표에 없는(정리함 체크 전) 서비스는 결과에 안 보인다(unchecked 개수만). 시트에 넣을 다음 서비스는 `api/scripts/sheet_rows.py`
- 판정을 바꿀 때는 judge.py 를 고친다 (기준 값도 judge.py 상수). 보정표에 모르는 값이 있으면 건너뛰지 않고 멈춘다 (몇 번째 줄인지 알려 줌)
- ui(Django 8000, DB 없음): `ui/pages/views.py` 는 api 를 부르고 템플릿에 넘기기만. `/` 지도 · `/go` 장소 관리(기기에 저장) · `/benefits` 지원금 입력
- 실행 중 LLM은 `/go`의 말로 등록만 쓴다. 이 컴퓨터의 Codex 로그인으로 시연하는 기능이며 Docker·배포에서는 동작하지 않는다. 앱을 열 때는 LLM을 부르지 않는다.
- 키 · 설정은 `.env` 를 실행할 때 환경변수로 넣는다 (`./dev.sh` · `uv run --env-file .env` · compose `env_file`). 코드는 `os.environ` 만 읽고 `.env` 를 직접 열지 않는다
- 에러는 `{"error": "메시지"}`. api 주소는 `/api`·버전 접두어 없이 GET·POST 만

## 폴더 규칙
파일은 "누가, 언제 쓰나"로 둔다. 새 파일도 이 표에 맞는 곳에 넣고, 맞는 곳이 없으면 먼저 물어본다.

| 위치 | 넣는 것 |
|---|---|
| 프로젝트 최상위 | `api/` `ui/` `bench/` `docs/` 와 실행·설정 파일(README · CLAUDE.md · Dockerfile · compose · dev.sh · requirements)만. 기획 메모·시안 같은 지난 문서는 두지 않고 지운다 |
| `api/` 최상위 | `__init__.py` 만 |
| `api/app/` | 서버가 돌 때 불러오거나 읽는 것: 코드, `rules/`, 지역 표 `regions.json`(build_regions 가 만듦), 보정표 `rules/corrections.csv`(시트에서 내려받음). 파일 하나 = 하는 일 하나. 한 가지 일을 두 파일로 쪼개지 않고, 한 곳에서만 쓰는 몇십 줄짜리 도우미는 쓰는 파일 안에 둔다 |
| `api/scripts/` | 사람이 직접 돌리는 명령 (sheet_rows · bench · build_regions 등). 서버가 import 하지 않는다 |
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
| 보정표 · 판정 기준 바꾸기, 빠뜨림 줄이기 | `rules` |
| 커밋 | `commit` |

## 커밋
`종류/내용` 한 줄 (feat · fix · refactor · docs · chore). Claude 공동 작성자를 넣지 않는다. 자세한 건 commit 스킬.

## 테스트
`uv run --no-project --with-requirements requirements.txt python -m unittest discover -s api/tests -t .` (AI 를 부르지 않음, 데이터 없이 돈다. 시스템 python 에는 fastapi · httpx 가 없어 uv 로 의존성을 넣는다). CI(`.github/workflows/ci.yml`)는 requirements 를 설치하고 같은 테스트를 돌린다.
