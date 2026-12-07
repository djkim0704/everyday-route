# 지원금 찾기

내 상황 → 정부·서울시·자치구(광진·송파·강동) 공공서비스 중 받을 수 있는 것. 구조와 주소는 README.md.

- api(FastAPI 8001): `main.py` 주소만, 로직은 `selectors.py`, 판단 작업은 `jobs.py`(메모리)
- 판정은 기본이 **룰** (`JUDGE_MODE=rules`): `api/rules/extract.json` 으로 조건을 뽑고(`extract.py`) `api/rules/judge.json` 으로 판정(`judge.py`). 판정을 프롬프트로 조정하지 않는다. 예전 AI 판정(`ai.py`, `claude -p` Haiku)은 `JUDGE_MODE=ai`
- ui(Django 8000, DB 없음): `pages/views.py` 는 api 를 부르고 템플릿에 넘기기만. 결과 화면은 판단 중 `/results/part` 를 1초마다 다시 그린다
- 에러는 `{"error": "메시지"}`. api 주소는 `/api`·버전 접두어 없이 GET·POST 만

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
`python3 -m unittest discover -s tests` (AI 를 부르지 않음, 데이터 없이 돈다. 룰 JSON 의 examples 도 여기서 검사). CI(`.github/workflows/ci.yml`)도 같은 것을 돌린다.
