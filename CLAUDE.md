# 자주 가는 길

- API(FastAPI 8001)는 `api/app/main.py`에 주소만 둔다. 장소 검색은 `places.py`, 대중교통 경로는 `transit.py`, 도보 경로는 `walk.py` (`POST /routes/walk`), 서울 지하철 도착은 `arrivals.py`, 말로 적은 일정 읽기는 `schedule.py`에서 한다.
- UI(Django 8000, DB 없음)는 `ui/pages/views.py`에서 API를 부르고 템플릿에 넘긴다. `/`는 지도, `/go`는 장소·일정 관리다.
- 실행 중 LLM은 `/go`의 말로 등록에만 쓴다. 이 컴퓨터의 Codex 로그인으로 시연하는 기능이며 Docker·배포에서는 동작하지 않는다. 앱을 열 때는 LLM을 부르지 않는다.
- 키·설정은 실행할 때 환경변수로 넣는다(`./dev.sh`의 `uv run --env-file .env` 또는 Compose의 `env_file`). 코드는 `os.environ`에서 읽는다.
- API는 `/api`·버전 접두어 없이 GET·POST를 쓴다. 오류는 `{"error": "메시지"}`로 응답한다.

## 폴더 규칙

파일은 쓰는 곳에 둔다. 표에 맞는 곳이 없으면 먼저 물어본다.

| 위치 | 넣는 것 |
|---|---|
| 프로젝트 최상위 | `api/` · `ui/` · `docs/`와 실행·설정·안내 파일 |
| `api/` 최상위 | `__init__.py`만 |
| `api/app/` | API 서버가 쓰는 코드. 파일 하나에 한 가지 일을 둔다 |
| `api/tests/` | API 테스트 |
| `ui/` 최상위 | `manage.py`와 폴더 |
| `ui/config/` | Django 설정 |
| `ui/pages/` | 화면 코드 · `templates/` · `css/` |
| `docs/` | 개발 안내(`DEVELOPMENT.md`)와 README 사진(`images/`) |

## 작업할 때는 스킬 먼저

| 일 | 스킬 (`.claude/skills/`) |
|---|---|
| 서버 띄우기·끄기·재시작·로그 | `local-up` (`./dev.sh`) |
| 커밋 | `commit` |

커밋 메시지는 `종류/내용` 한 줄로 쓴다(feat · fix · refactor · docs · chore). Claude 공동 작성자를 넣지 않는다.

## 테스트

`uv run --no-project --with-requirements requirements.txt python -m unittest discover -s api/tests -t .`

CI(`.github/workflows/ci.yml`)에서 같은 테스트와 Django 설정 검사를 실행한다.
