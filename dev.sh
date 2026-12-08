#!/usr/bin/env bash
# 로컬 실행 (Docker 없이, 맥의 claude 로그인 그대로): ./dev.sh up | down | restart | status | logs [api|ui]
# api 8001 · ui 8000. 로그는 .run/*.log
set -u
cd "$(dirname "$0")"
RUN=.run; mkdir -p "$RUN"
# .env(키 · 설정)는 여기서 한 번 환경변수로 넣는다. 코드는 os.environ 만 읽는다
ENVF=""; [ -f .env ] && ENVF="--env-file $PWD/.env"
UV="uv run --no-project --with-requirements requirements.txt $ENVF"

pid_on() { lsof -tiTCP:"$1" -sTCP:LISTEN 2>/dev/null; }

wait_ok() {  # wait_ok <url> <이름>
  for _ in $(seq 1 40); do curl -sf -m 2 "$1" >/dev/null && { echo "  $2 준비됨"; return 0; }; sleep 0.5; done
  echo "  $2 가 20초 안에 안 떴어요. ./dev.sh logs $2"; return 1
}

up() {
  if [ -z "$(pid_on 8001)" ]; then
    nohup $UV uvicorn api.app.main:app --port 8001 --reload >"$RUN/api.log" 2>&1 &
    echo "api 띄움 (8001)"
  else echo "api 이미 켜져 있음 (8001)"; fi
  if [ -z "$(pid_on 8000)" ]; then
    (cd ui && API_BASE=http://127.0.0.1:8001 nohup uv run --no-project --with-requirements ../requirements.txt $ENVF \
      python manage.py runserver 8000 >"../$RUN/ui.log" 2>&1 &)
    echo "ui 띄움 (8000)"
  else echo "ui 이미 켜져 있음 (8000)"; fi
  wait_ok http://127.0.0.1:8001/options api && wait_ok http://127.0.0.1:8000/ ui
  echo "화면 http://127.0.0.1:8000 · API 문서 http://127.0.0.1:8001/docs"
}

down() {
  for port in 8001 8000; do
    p=$(pid_on $port); [ -n "$p" ] && kill $p && echo "$port 끔" || echo "$port 꺼져 있음"
  done
}

status() {
  for pair in "api 8001 /options" "ui 8000 /"; do
    set -- $pair
    if curl -sf -m 2 "http://127.0.0.1:$2$3" >/dev/null; then echo "$1 ($2) 켜짐"; else echo "$1 ($2) 꺼짐"; fi
  done
}

case "${1:-status}" in
  up) up ;;
  down) down ;;
  restart) down; sleep 1; up ;;
  status) status ;;
  logs) tail -n 40 "$RUN/${2:-api}.log" ;;
  *) echo "사용: ./dev.sh up | down | restart | status | logs [api|ui]"; exit 1 ;;
esac
