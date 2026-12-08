---
name: data-refresh
description: 공공서비스·신청 장소 원본을 다시 받고 data/app.db 를 새로 만든다 (fetch_all → fetch_places → build_db), 끝나면 api 를 다시 켜고 예시로 확인한다. "데이터 새로 받아", "DB 다시 만들어", "app.db 가 없어", "표 바꿨어(migration 추가)", "서비스 목록 최신으로" 할 때 사용한다.
---

# data-refresh

`data/` 는 git 에 없다. 스크립트로만 만든다. 프로젝트 폴더에서:

1. `.env` 에 `DATA_GO_KR_KEY` 가 있는지 확인한다 (값은 출력하지 않는다). 없으면 멈추고 사용자에게 받는다.
2. 원본 받기 (표만 바꿨으면 1~2 단계는 건너뛴다):
   ```
   uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/fetch_all.py
   uv run --no-project --with-requirements requirements.txt --env-file .env python api/scripts/fetch_places.py
   ```
3. DB 만들기: `uv run --no-project --with-requirements requirements.txt python api/scripts/build_db.py`
   - migrations 를 번호 순서로 적용 → 원본으로 채우기 → 개수·좌표 확인 → 통과하면 교체. 실패하면 예전 app.db 가 그대로 남는다.
   - 표를 바꾸려면 기존 SQL 을 고치지 말고 `api/app/migrations/00N_….sql` 을 새로 추가한다.
4. `./dev.sh restart` (api 는 DB 를 시작할 때 한 번만 읽는다).
5. 확인: `./dev.sh status` 로 api 가 떴는지 보고, `curl -s http://127.0.0.1:8001/options` 로 구 · 항목이 나오는지 본다.
6. 판정까지 달라졌는지 볼 필요가 있으면 bench 스킬을 제안한다 (돌리지는 말고).
