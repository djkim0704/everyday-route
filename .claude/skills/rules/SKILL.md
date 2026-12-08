---
name: rules
description: 2차 거르기 보정표(구글 시트 → api/app/rules/corrections.csv, api/app/correct.py)와 판정 코드(api/app/judge.py)를 고치거나 늘린다. "룰 추가", "이 서비스 판정이 이상해", "보정표 값 추가", "빠뜨림 줄이자", 판정 기준(우대 · 소득 경계 · 그 밖의 조건)을 바꿀 때 사용한다. AI 를 부르지 않는다.
---

# rules

2차 거르기는 사람이 원문을 읽고 정리한 보정표로 한다. 판정은 judge.py 코드가 한다. LLM 은 쓰지 않는다.
- **보정표 내용**은 구글 시트 '지원금 정리 시트'의 '보정' 탭에서 고친다. 다 고치면 그 탭을 CSV 로 내려받아 `api/app/rules/corrections.csv` 에 덮어쓴다 (api 는 파일이 바뀌면 다음 판정부터 다시 읽는다, 재시작 필요 없음)
- **보정표 칸 · 값**(받는 사람 · 대상 · 가구 이름 · 신청할 곳)을 늘리면 `api/app/correct.py`(FOR · NAMES)와 시트의 '값 목록' 탭을 같이 고친다. 새 이름은 judge.py 가 아는 조건이어야 한다 (`test_correct.test_every_name_is_judged`)
- `api/app/correct.py`: 시트 한 줄 → 판정할 줄 (나이는 그리고, 대상 · 가구 · 소득은 하나의 또는 줄, 그 밖의 조건은 거르지 않는 글 줄). 모르는 값이면 BadRow 로 멈춘다
- `api/app/judge.py`: 조건 → 충족/불충족/모름. 위쪽 상수: 구간(INCOME_RANGE 등), 사람 · 우리 집 코드(PERSON_CODES · HOUSE_CODES), 고를 수 없는 집단(NOT_EXPRESSIBLE), 모르는 조건 종류 → 결과 탭(DEPENDS), 최종 판정(YES_VERDICT · NO_VERDICT)
- `api/app/places.py` LABELS: 신청할 곳 이름 (보정표의 '신청할 곳' 칸)

## 순서
1. 무엇을 고칠지 찾기: bench 결과의 빠뜨림 서비스를 판정 과정(상세 화면 · GET /results/jobs/{id}/{benefit_id})과 시트의 그 줄을 같이 본다.
2. 시트를 고치거나(내용), correct.py · judge.py 를 고친다(규칙). 코드를 고치면 `api/tests/test_correct.py` · `test_judge.py` 에 그 경우를 더한다
3. `python3 -m unittest discover -s api/tests -t .`
4. bench 스킬로 비교 → 화면 표시 일치 · 빠뜨림이 전보다 나빠지지 않았는지
5. 코드를 고쳤으면 `./dev.sh restart api`
6. commit 스킬로 커밋 (`feat/룰: …`, 보정표만 바꿨으면 `chore/보정표: …`)

## 보고
바꾼 룰 · 보정표 줄 수, 빠뜨림 · 화면 표시 일치 · '그 밖의 조건' 개수가 전과 비교해 어떻게 바뀌었는지만.
