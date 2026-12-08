---
name: rules
description: 뽑기 기준(api/app/rules/extract.json)과 판정 코드(api/app/judge.py)를 고치거나 늘린다. "룰 추가", "이 서비스 판정이 이상해", "못 뽑은 거 줄이자", "빠뜨림 줄이자", 판정 기준(우대 · 소득 경계 · 기타만 남았을 때)을 바꿀 때 사용한다. AI 를 부르지 않는다.
---

# rules

LLM 은 조건과 줄마다 이유만 뽑아 JSON 으로 돌려주고(기준 extract.json), verify.py 가 코드로 검토해 로컬 저장소(cache.py, api/app/extracted.jsonl)에 쌓는다 — 채우는 건 api/scripts/prepare.py. 판정은 judge.py 코드가 한다. 판정을 말(프롬프트)로 조정하지 않는다.
- **judge.py 만 고치면** 저장된 조건으로 바로 다시 판정된다 (LLM 다시 안 부름)
- **extract.json 의 llm · conditions(종류 · fields · words)를 고치면** 뽑기 버전 해시가 바뀌어 정리한 것이 모두 무효가 되고 prepare 를 처음부터 다시 돌려야 한다 (전국 약 9,600개 · 약 $6 · 1시간, 바꾸기 전에 알릴 것. 고친 것은 먼저 --count 100 으로 검토표를 비교)
- `api/app/verify.py`: 뽑은 조건 검토 (근거 없음 · 숫자 다름 · 코드와 다름 · 버린 값 · 못 바꾼 줄). 판정은 안 바꾼다
- `api/app/rules/extract.json`: LLM 에게 주는 뽑기 기준. 뽑기 규칙(llm.rules), 조건 종류별 fields · words, 신청할 곳 종류(places)
- `api/app/judge.py`: 조건 → 충족/불충족/모름. 위쪽 상수: 구간(INCOME_RANGE 등), 해당 항목 코드(CODES), 고를 수 없는 집단(NOT_EXPRESSIBLE), 모르는 조건 종류 → 결과 탭(DEPENDS), 최종 판정(YES_VERDICT · NO_VERDICT)
- `api/app/ai.py`: extract.json 으로 프롬프트를 만들어 뽑고, 결과를 다듬는다 (extract.json 에 없는 값은 버림)

## 순서
1. 무엇을 고칠지 찾기: 검토표(`prepare.py --status` 로 종류별 개수, `--export x.csv` 로 서비스마다 원문 · 뽑은 줄 · 이유 · 검토)에서 많이 걸린 종류와 그 이유를 보고, bench 결과의 빠뜨림 서비스를 판정 과정(상세 화면 · GET /results/jobs/{id}/{benefit_id})과 같이 본다.
2. judge.py 나 extract.json 고치기. judge.py 를 고치면 `api/tests/test_judge.py` 에 그 경우를 더한다
3. `python3 -m unittest discover -s api/tests -t .`
4. `python3 api/scripts/bench.py --label <이름>` (저장된 조건이면 몇 초) → 화면 표시 일치 · 빠뜨림이 전보다 나빠지지 않았는지
5. `./dev.sh restart api` (룰은 서버 시작 때 읽는다)
6. commit 스킬로 커밋 (`feat/룰: …`)

## 보고
바꾼 룰, 빠뜨림 · 화면 표시 일치 · '그 밖의 조건' 개수가 전과 비교해 어떻게 바뀌었는지만.
