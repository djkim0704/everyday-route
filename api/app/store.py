"""서비스 데이터를 메모리에 둔다. 전국을 미리 받아 두던 app.db 는 지웠다 (MVP).

다음 단계: 지역(시군구)을 고르면 그 지역 서비스를 정부24 API 로 받아 여기에 채운다. 지금은 비어 있어 결과가 0개다.
"""
services: list[dict] = []          # 공공서비스 목록 (API 원본 그대로)
by_id: dict[str, dict] = {}        # 서비스ID → 서비스
conditions: dict[str, dict] = {}   # 서비스ID → 지원조건 코드
details: dict[str, dict] = {}      # 서비스ID → 상세 (docs · docs_self · docs_official · apply_url · contact · laws · local_laws · rules)
