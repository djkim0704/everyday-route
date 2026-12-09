---
name: bench
description: 판정 하네스(api/scripts/bench.py)로 예시 상황(bench/cases.json)을 1차 거르기 → 보정표로 2차 거르기 해 1차 수 · 보정표로 본 수 · 보정 전 수를 보고 기준 결과(bench/baseline.json)와 판정을 비교한다. "벤치 돌려", "기준 다시 만들어", 보정표 · judge.py 판정 · 1차 거르기(search.py) · 입력을 고친 뒤 결과가 달라졌는지 확인할 때 사용한다.
---

# bench

LLM 을 부르지 않는다. 2차 거르기는 보정표(api/app/rules/corrections.csv, 구글 시트에서 내려받은 것)로만 한다. 보정표에 없는 서비스는 판정 기록상 1차 결과 그대로 '해당'이지만 화면에는 안 보인다 (보정 전 수만).

## 명령 (프로젝트 폴더에서, 키는 .env 로)
```
uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/bench.py --label <짧은 이름> [--cases id1,id2]
uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/bench.py --save-baseline --label baseline   # 사용자가 원할 때만
```
- 예시는 `bench/cases.json` (지역은 시군구 코드, 광진 3 · 송파 1 · 강동 2). 예시를 더하면 기준에 없어 비교가 "기준에 없음"으로 나온다 → 기준 다시 만들기를 제안.
- 실행마다 `bench/runs/<시각>_<label>.json` (git 에 안 올림).

## 결과 읽기
- 표: 예시마다 1차로 거른 수 · 보정표로 본 수 · 보정 전 수 · 해당/해당 안 됨. 보정 전 수가 크면 2차가 덜 된 것이니 시트를 더 채울지 사용자에게 묻는다 (`api/scripts/sheet_rows.py` 로 다음 서비스).
- 기준 비교: **일치 %**, **빠뜨림**(기준 해당 → 지금 해당 안 됨, 가장 중요), 새로 해당. 1차 거르기가 바뀌면 둘 다 있는 서비스만 비교한다.
- 보정표를 새로 내려받으면 '해당 안 됨'이 늘어난다 (의도한 것). 빠뜨림은 보정표의 그 줄을 시트에서 다시 확인한다.

## 보고
표를 그대로 붙이지 말고 기준 대비 바뀐 것만: 1차 수 · 보정표로 본 수 변화, 일치율, 빠뜨림 개수와 예시 이름 몇 개.
