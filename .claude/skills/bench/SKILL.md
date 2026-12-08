---
name: bench
description: 판정 하네스(api/scripts/bench.py)로 예시 상황(bench/cases.json)을 1차 거르기 → 정리된 조건으로 판정해 1차 수 · 판정 수 · 정리 안 된 수를 보고 기준 결과(bench/baseline.json)와 판정을 비교한다. "벤치 돌려", "기준 다시 만들어", 뽑기 기준 · judge.py 판정 · 1차 거르기(search.py) · 입력을 고친 뒤 결과가 달라졌는지 확인할 때 사용한다.
---

# bench

LLM 을 부르지 않는다. 판정은 로컬 저장소(api/app/extracted.jsonl)에 정리된 조건으로만 하고, 정리는 `api/scripts/prepare.py` 가 한다 (시간 · 비용은 prepare 가 출력).

## 명령 (프로젝트 폴더에서, 키는 .env 로)
```
uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/bench.py --label <짧은 이름> [--cases id1,id2]
uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/bench.py --save-baseline --label baseline   # 사용자가 원할 때만
```
- 예시는 `bench/cases.json` (지역은 시군구 코드, 광진 3 · 송파 1 · 강동 2). 예시를 더하면 기준에 없어 비교가 "기준에 없음"으로 나온다 → 기준 다시 만들기를 제안.
- 실행마다 `bench/runs/<시각>_<label>.json` (git 에 안 올림).

## 결과 읽기
- 표: 예시마다 1차로 거른 수 · 판정한 수 · 정리 안 된 수 · 해당/해당 안 됨. 정리 안 된 수가 크면 판정이 덜 된 것이니 prepare 를 더 돌릴지 사용자에게 묻는다.
- 기준 비교: **일치 %**, **빠뜨림**(기준 해당 → 지금 해당 안 됨, 가장 중요), 새로 해당. 1차 거르기가 바뀌면 둘 다 있는 서비스만 비교한다.
- 뽑기 버전(extract.json)이 바뀌면 정리한 것이 무효라 판정 수가 0에 가까워진다 → prepare 를 다시 돌린 뒤 비교.

## 보고
표를 그대로 붙이지 말고 기준 대비 바뀐 것만: 1차 수 · 판정 수 변화, 일치율, 빠뜨림 개수와 예시 이름 몇 개.
