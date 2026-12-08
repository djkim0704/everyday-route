---
name: rules
description: 뽑기 기준(api/app/rules/extract.json)과 판정 코드(api/app/judge.py)를 고치거나 늘린다. "룰 추가", "이 서비스 판정이 이상해", "못 뽑은 거 줄이자", "빠뜨림 줄이자", 판정 기준(우대 · 소득 경계 · 기타만 남았을 때)을 바꿀 때 사용한다. AI 를 부르지 않는다.
---

# rules

LLM 은 조건만 뽑아 JSON 으로 돌려주고(기준 extract.json, 결과는 data/extract_cache.db 에 해시로 저장) 판정은 judge.py 코드가 한다. 판정을 말(프롬프트)로 조정하지 않는다.
- **judge.py 만 고치면** 저장된 조건으로 바로 다시 판정된다 (LLM 다시 안 부름)
- **extract.json 의 llm · conditions(종류 · fields · words)를 고치면** 뽑기 버전 해시가 바뀌어 다음 판정 때 다시 뽑는다 (시간 · 비용 듦, 바꾸기 전에 알릴 것)
- `api/app/rules/extract.json`: 글 → 조건. 줄 나누기(line_marks), 또는/그리고(or_marks · and_words), 누구나(open), 포함(include), 우대(preferential), 조건 종류별 patterns(정규식) · words(단어)
- `api/app/judge.py`: 조건 → 충족/불충족/모름. 위쪽 상수: 구간(INCOME_RANGE 등), 해당 항목 코드(CODES), 고를 수 없는 집단(NOT_EXPRESSIBLE), 추가 질문 답(EXTRA), 최종 판정(OPEN_ONLY 등)
- `api/app/extract.py`: LLM 결과 다듬기 · 정규식 예비 뽑기

## 순서
1. 무엇을 고칠지 찾기: bench 결과의 빠뜨림 · 확인 필요 서비스를 저장된 조건(data/extract_cache.db)과 같이 본다. 정규식 쪽은 `python3 api/scripts/rules_report.py`
2. JSON 고치기. **룰을 더하면 examples 도 같이 적는다** (테스트가 그대로 검사)
3. `python3 -m unittest discover -s api/tests -t .`
4. `python3 api/scripts/bench.py --label <이름>` (저장된 조건이면 몇 초) → 화면 표시 일치 · 빠뜨림이 전보다 나빠지지 않았는지. 정규식만 볼 땐 `--mode rules`
5. `./dev.sh restart api` (룰은 서버 시작 때 읽는다)
6. commit 스킬로 커밋 (`feat/룰: …`)

## 보고
바꾼 룰, 빠뜨림 · 화면 표시 일치 · 확인 필요 개수가 전과 비교해 어떻게 바뀌었는지만.
