"""주소(main.py) 테스트: 주소가 뜨고 에러 모양이 {"error"} 인지. 데이터 · AI 없이 돈다 (서버 시작 때 DB 읽기는 안 함)."""
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app.main import app  # noqa: E402

client = TestClient(app)
ME = {"region": "3040000", "targets": ["self"], "me": {"age": 27, "sex": "M"}, "housing": "own"}


class MainTest(unittest.TestCase):
    def test_options(self):
        r = client.get("/options")
        self.assertEqual(r.status_code, 200)
        seoul = next(s for s in r.json()["regions"] if s["name"] == "서울특별시")
        self.assertIn({"code": "3040000", "name": "광진구"}, seoul["sigungu"])

    def test_bad_input(self):
        r = client.post("/results", json={**ME, "codes": ["XX9999"]})
        self.assertEqual((r.status_code, list(r.json())), (400, ["error"]))
        r = client.post("/results", json={**ME, "me": {"age": 200, "sex": "M"}})
        self.assertEqual((r.status_code, list(r.json())), (400, ["error"]))
        r = client.post("/results", json={**ME, "me": {"age": 27}})                 # 성별 빠짐
        self.assertEqual((r.status_code, list(r.json())), (400, ["error"]))
        r = client.post("/results", json={**ME, "targets": ["child"]})
        self.assertEqual((r.status_code, list(r.json())), (400, ["error"]))
        r = client.post("/results", json={**ME, "region": "9999999"})              # 표에 없는 지역
        self.assertEqual((r.status_code, list(r.json())), (400, ["error"]))

    def test_missing_job(self):
        r = client.get("/results/jobs/nope")
        self.assertEqual((r.status_code, list(r.json())), (404, ["error"]))


if __name__ == "__main__":
    unittest.main()
