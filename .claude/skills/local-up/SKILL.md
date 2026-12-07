---
name: local-up
description: 지원금 찾기 api(8001)·ui(8000)를 맥에서 띄우고 끄고 상태·로그를 본다 (./dev.sh). "띄워 줘", "서버 켜", "화면으로 볼게", "api 꺼져 있어", "재시작", "로그 봐 줘", 코드를 고친 뒤 화면으로 확인하려 할 때 사용한다.
---

# local-up

Docker 없이 맥의 `claude` 로그인 그대로 띄운다. 명령은 프로젝트 폴더에서 `./dev.sh` 하나만 쓴다 (uvicorn·runserver 를 직접 치지 않는다).

| 할 일 | 명령 |
|---|---|
| 상태 | `./dev.sh status` |
| 띄우기 (켜져 있으면 그대로) | `./dev.sh up` |
| 끄기 | `./dev.sh down` |
| 다시 켜기 | `./dev.sh restart` |
| 로그 | `./dev.sh logs api` · `./dev.sh logs ui` |

## 순서
1. `./dev.sh status` 로 먼저 본다. 둘 다 켜져 있으면 띄우지 않는다.
2. 꺼져 있으면 `./dev.sh up`. "준비됨" 두 줄이 나오면 끝, 아니면 `./dev.sh logs <api|ui>` 마지막 줄로 원인을 알린다.
3. 사용자에게 화면 주소 http://127.0.0.1:8000 을 준다.

## 알아 둘 것
- api 는 `--reload` 라 `api/*.py` 를 고치면 저절로 다시 뜬다. 단 **`data/app.db` 를 새로 만들었으면 `./dev.sh restart`** (DB 는 시작할 때 한 번만 읽는다).
- api 가 다시 뜨면 메모리에 있던 판단 작업이 사라진다. 결과 화면은 404 를 받으면 새로고침해서 다시 시작하니 그대로 두면 된다.
- 결과 화면이 "You've hit your 5-hour limit" 를 보이면 claude 사용 한도다. 서버 문제가 아니니 재시작하지 말고 풀리는 시각을 알린다.
- Docker 로 띄우려면 `docker compose up --build` (`.env` 의 `CLAUDE_CODE_OAUTH_TOKEN` 필요). 사용자가 Docker 를 말할 때만.
