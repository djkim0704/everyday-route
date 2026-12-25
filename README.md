# 자주 가는 길

평소 출발하는 시각에 앱을 열면 **검색 없이** 대중교통 경로와 **지금 나가야 하는 시각**을 보여 주는 지도 웹 앱입니다.

![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat&logo=fastapi&logoColor=white)
![Django](https://img.shields.io/badge/Django-092E20?style=flat&logo=django&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=flat&logo=javascript&logoColor=black)
![Kakao Map](https://img.shields.io/badge/Kakao%20Map-FFCD00?style=flat&logo=kakao&logoColor=black)
![서울 열린데이터광장](https://img.shields.io/badge/서울%20열린데이터광장-555555?style=flat)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat&logo=docker&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF?style=flat&logo=githubactions&logoColor=white)

| 앱을 열면 | 장소 검색 | 장소 등록 |
| :---: | :---: | :---: |
| <img src="docs/images/home.png" width="260" alt="등록한 회사까지 가는 경로와 나갈 시각이 바로 나온 첫 화면" /> | <img src="docs/images/search.png" width="260" alt="성수를 검색해 종류와 거리가 함께 나온 화면" /> | <img src="docs/images/register.png" width="260" alt="등록한 곳 목록과 말로 적기 입력이 있는 화면" /> |

## 프로젝트 개요

- **기간**: 2026.12 ~ 진행 중
- **인원**: 1명 (개인 프로젝트)
- **내용**: 자주 가는 곳과 출발 시각을 등록해 두면, 그 시각 무렵 앱을 열 때 카카오 대중교통 경로와 서울시 지하철 실시간 정보를 합쳐 언제 나가면 되는지 안내
- **구성**: 화면은 Django, 외부 API 연결은 FastAPI. DB 없이 등록 정보는 브라우저에 저장

## 주요 기능

| 기능 | 설명 |
| --- | --- |
| 바로 보는 경로 | 등록한 출발 시각 앞뒤 30분에 열면 그 경로를 자동으로 조회 (요일 반복, 날짜 하루) |
| 나갈 시각 | 첫 탈것이 지하철이면 실시간 도착 정보로 "몇 분 안에 나가세요"를 안내 |
| 경로 비교 | 전체, 버스, 지하철, 걷기로 나눠 보고 노선 색 막대로 구간 표시 |
| 장소 검색 | 적으면서 바로 찾고 종류와 거리를 함께 표시, 최근 찾은 곳, 출발·도착 맞바꾸기 |
| 말로 등록 | "다음 주 수요일 3시 치과"처럼 적으면 등록 폼을 채움 (로컬 시연용) |

## 사용한 데이터

| 데이터 | 쓰는 곳 |
| --- | --- |
| 카카오 지도 JS SDK | 지도, 경로 선, 현재 위치 표시 |
| 카카오 로컬 키워드 검색 | 장소 검색 |
| 카카오맵 대중교통·도보 경로 | 경로, 소요 시간, 환승, 요금 |
| 서울시 지하철 실시간 도착정보 (OA-12764) | 지금 나가면 탈 수 있는 열차 |

## 핵심 구현

### 1. 도착 정보를 "나갈 시각"으로 바꾸기

- **문제**: "열차 5분 후 도착"만으로는 지금 나가서 탈 수 있는지 알 수 없고, 도착 정보에는 반대 방향이나 중간에 끝나는 열차도 섞여 있음
- **해결**: 카카오 경로의 다음 역과 도착 정보의 방면·종착역·급행 여부를 맞춰 탈 수 있는 열차만 고름. 정보가 만들어진 시각만큼 남은 시간을 줄이고, 3분이 지난 정보는 버림. 역까지 걷는 시간과 승강장까지 2분을 빼서 나갈 시각을 계산
- **결과**: 놓칠 열차는 건너뛰고 **탈 수 있는 첫 열차 기준**으로 안내하며 30초마다 갱신. 알맞은 정보가 없으면 지어내지 않고 예상 도착 시각만 표시

### 2. 앱을 열 때 LLM 없이 추천하기

- **문제**: 지금 어디로 갈지 LLM에게 물으면 열 때마다 기다려야 하고 답이 달라질 수 있음
- **해결**: 등록한 요일·날짜와 출발 시각을 비교하는 규칙으로 고르고, "평소 오전 8:10에 출발해요."처럼 고른 이유를 표시
- **결과**: LLM은 말로 적은 일정을 읽을 때만 사용. 답의 형식과 날짜·시각을 코드로 검사하고, 사용자가 확인해야 저장

### 3. 필요한 만큼만 보내기

- 등록한 곳과 최근 찾은 곳은 서버가 아닌 브라우저에 저장. 서버에 DB가 없음
- 장소를 검색할 때는 현재 위치를 보내지 않고, 결과까지의 거리는 브라우저에서 계산. 현재 위치는 경로의 출발지나 도착지로 쓸 때만 보내고 서버에 저장하지 않음
- 장소 검색은 입력을 0.3초 멈췄을 때만 요청하고 24시간 재사용. 지하철 도착 정보는 역마다 15초 동안 재사용

### 4. 늦은 응답과 화면 상태 다루기

- 목적지를 바꾼 뒤 늦게 온 경로·걷기·검색 응답은 버려서 이전 결과가 섞이지 않음
- 실시간 정보나 지도를 받지 못해도 경로 안내는 계속 보여 줌
- 휴대폰에서 검색 중 뒤로 가기를 누르면 검색만 닫히고, 보던 경로와 지도는 그대로 유지

## 구조

```mermaid
flowchart LR
    B["브라우저<br/>지도 · 추천 규칙 · 기기 저장"] --> U["Django<br/>화면"]
    U --> A["FastAPI<br/>외부 API 연결 · 검사"]
    A --> K["카카오<br/>장소 · 대중교통 · 도보"]
    A --> S["서울시<br/>지하철 실시간 도착"]
    A -.->|말로 등록| C["Codex CLI"]
    B -->|지도 SDK| M["카카오 지도"]
```

```text
├── api/app/     # FastAPI: 장소, 대중교통, 도보, 지하철 도착, 일정 읽기를 파일 하나씩
├── api/tests/   # 외부 API를 가짜로 바꾼 단위 테스트 29개
├── ui/pages/    # Django 화면과 템플릿, CSS
└── docs/        # 개발 안내, 사진
```

## 실행 방법

`.env`에 카카오 키를 넣고 실행합니다. [uv](https://docs.astral.sh/uv/)가 필요합니다.

```bash
# .env
# KAKAO_REST_KEY=   장소 검색, 경로
# KAKAO_JS_KEY=     지도 (카카오 콘솔에 http://127.0.0.1:8000 도메인 등록)
# SEOUL_SUBWAY_KEY= 지하철 실시간 (선택, 없으면 서울역에서 탈 때만 표시)

./dev.sh up         # 화면 http://127.0.0.1:8000, API 문서 http://127.0.0.1:8001/docs
```

- 테스트: `uv run --no-project --with-requirements requirements.txt python -m unittest discover -s api/tests -t .`
- API 주소, Docker 실행, 환경변수 설명은 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)에 있습니다.

## 알려진 한계

- 버스와 두 번째 탈것부터는 실시간이 아닌 예상 시간입니다.
- 갈라지는 노선에서는 다른 지선으로 가는 열차를 모두 거르지 못해 종착역을 함께 보여 줍니다.
- 말로 등록은 로컬 Codex 로그인을 쓰므로 Docker나 배포 환경에서는 동작하지 않습니다.
