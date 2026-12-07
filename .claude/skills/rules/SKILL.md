---
name: rules
description: 룰 판정(api/rules/extract.json · judge.json)을 고치거나 늘린다. "룰 추가", "이 서비스 판정이 이상해", "못 뽑은 거 줄이자", "빠뜨림 줄이자", 판정 기준(우대 · 소득 경계 · 기타만 남았을 때)을 바꿀 때 사용한다. AI 를 부르지 않는다.
---

# rules

판정은 AI 가 아니라 JSON 룰로 한다. 코드는 룰대로만 뽑고 판정한다. 말(프롬프트)로 조정하지 않는다.
- `api/rules/extract.json`: 글 → 조건. 줄 나누기(line_marks), 또는/그리고(or_marks · and_words), 누구나(open), 포함(include), 우대(preferential), 조건 종류별 patterns(정규식) · words(단어)
- `api/rules/judge.json`: 조건 → 충족/불충족/모름. 구간(ranges), 해당 항목 코드(codes), 고를 수 없는 집단(not_expressible), 추가 질문 답(extra), 최종 판정 설정(settings)
- 코드: `api/extract.py` · `api/judge.py`. 새 **종류**의 룰이 필요할 때만 코드를 고친다.

## 순서
1. 무엇을 고칠지 찾기: `python3 api/scripts/rules_report.py` (뽑기 범위 · 못 뽑은 서비스 · AI 기준 대비 빠뜨림 조건별)
2. JSON 고치기. **룰을 더하면 examples 도 같이 적는다** (테스트가 그대로 검사)
3. `python3 -m unittest discover -s tests`
4. `python3 api/scripts/bench.py --mode rules --label <이름>` (몇 초, AI 안 부름) → 화면 표시 일치 · 빠뜨림이 전보다 나빠지지 않았는지
5. `./dev.sh restart api` (룰은 서버 시작 때 읽는다)
6. commit 스킬로 커밋 (`feat/룰: …`)

## 보고
바꾼 룰, 빠뜨림 · 화면 표시 일치 · 확인 필요 개수가 전과 비교해 어떻게 바뀌었는지만.
