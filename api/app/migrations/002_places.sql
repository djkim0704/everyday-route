-- 지원금을 신청하러 가는 곳 (지도 핀). 공공데이터 + OpenStreetMap 좌표, 카카오 결과는 넣지 않는다.
CREATE TABLE places (
  id       INTEGER PRIMARY KEY,
  kind     TEXT NOT NULL,   -- 주민센터 / 구청 / 보건소 / 고용센터 / 건보지사 / 연금지사
  district TEXT NOT NULL,   -- 건물이 있는 구 (예: 송파구)
  dong     TEXT,            -- 주민센터만 (예: 가락1동)
  name     TEXT NOT NULL,
  address  TEXT NOT NULL,
  phone    TEXT,
  area     TEXT,            -- 담당 구역 (예: 송파구ㆍ강동구). 주민센터는 dong, 구청·보건소는 district 와 같다
  lat      REAL NOT NULL,
  lng      REAL NOT NULL,
  accuracy TEXT NOT NULL,   -- building: 그 건물 / street: 같은 도로까지만 (근처)
  source   TEXT NOT NULL    -- 공공데이터 이름 또는 OpenStreetMap
);
CREATE INDEX idx_places_district ON places(district, kind);
