-- 공공서비스 목록과 지원조건 (정부24 공공서비스 API 원본은 raw 칸에 JSON 그대로)
CREATE TABLE services (
  id         TEXT PRIMARY KEY,   -- 서비스ID
  name       TEXT,               -- 서비스명
  org_name   TEXT,               -- 소관기관명
  org_type   TEXT,               -- 소관기관유형 (중앙행정기관 / 시군구 / ...)
  org_code   TEXT,               -- 소관기관코드
  user_type  TEXT,               -- 사용자구분 (개인||가구||...)
  updated_at TEXT,               -- 수정일시
  raw        TEXT NOT NULL
);
CREATE INDEX idx_services_org ON services(org_name);

-- 지원조건 코드 JA0101~JA2299: 해당하면 "Y", 아니면 null (나이 JA0110/JA0111 만 숫자)
CREATE TABLE conditions (
  id  TEXT PRIMARY KEY,          -- 서비스ID
  raw TEXT NOT NULL
);
