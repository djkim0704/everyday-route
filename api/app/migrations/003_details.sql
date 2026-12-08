-- 공공서비스 상세 (정부24 serviceDetail). 지원대상·선정기준·지원내용은 목록과 같아서 services.raw 를 쓰고, 상세에만 있는 칸을 둔다
CREATE TABLE details (
  id            TEXT PRIMARY KEY,   -- 서비스ID
  docs          TEXT,               -- 구비서류 (신청인이 낼 서류)
  docs_self     TEXT,               -- 본인확인필요구비서류 (본인이 동의하면 담당자가 확인)
  docs_official TEXT,               -- 공무원확인구비서류 (담당 공무원이 행정정보로 확인)
  apply_url     TEXT,               -- 온라인신청사이트URL
  contact       TEXT,               -- 문의처
  laws          TEXT,               -- 법령 (|| 로 여러 개)
  local_laws    TEXT,               -- 자치법규 (조례 이름, || 로 여러 개)
  rules         TEXT,               -- 행정규칙
  raw           TEXT NOT NULL
);
