"""가짜 서울시 응답으로 노선·방향과 도착 시간 보정을 확인한다."""
from datetime import datetime, timedelta
from io import BytesIO
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from fastapi.testclient import TestClient

from api.app import arrivals
from api.app.main import app


NOW = datetime(2026, 12, 25, 8, 10, tzinfo=arrivals.SEOUL)
REQUEST = {"lines": ["4호선"], "types": ["일반"], "stops": ["서울역", "숙대입구(서울시교육청)", "삼각지역", "사당"]}
BASE = {"subwayId": "1004", "trainLineNm": "사당행 - 숙대입구역방면 (막차)", "bstatnNm": "사당역",
        "btrainSttus": "일반", "barvlDt": "240", "recptnDt": "2026-12-25 08:09:20", "lstcarAt": "1"}


class ArrivalTest(unittest.TestCase):
    def setUp(self):
        arrivals._cache.clear()
        self.addCleanup(arrivals._cache.clear)
        env = patch.dict("os.environ", {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        upstream = patch.object(arrivals, "urlopen")
        self.urlopen = upstream.start()
        self.addCleanup(upstream.stop)

    def reply(self, *rows, code="INFO-000"):
        self.urlopen.return_value = BytesIO(json.dumps({"errorMessage": {"code": code}, "realtimeArrivalList": rows}).encode())

    def test_direction_terminal_type_and_time(self):
        self.reply(BASE, {**BASE, "barvlDt": "140", "lstcarAt": "0"},
                   {**BASE, "trainLineNm": "불암산행 - 회현방면"},
                   {**BASE, "bstatnNm": "삼각지(전쟁기념관)"},
                   {**BASE, "btrainSttus": "급행"},
                   {**BASE, "subwayId": "1001"},
                   {**BASE, "recptnDt": "2026-12-25 08:06:59"},
                   {**BASE, "recptnDt": "2026-12-25 08:11:01"},
                   {**BASE, "barvlDt": "0", "arvlCd": "1"},
                   {**BASE, "barvlDt": None, "arvlCd": "4"},
                   {**BASE, "barvlDt": "40"})
        result = arrivals.get(**REQUEST, now=NOW)
        self.assertEqual(result, [
            {"line": "4호선", "destination": "사당역", "seconds": 100, "last": False},
            {"line": "4호선", "destination": "사당역", "seconds": 200, "last": True},
        ])
        self.assertEqual(arrivals.get(**REQUEST, now=NOW + timedelta(seconds=5))[0]["seconds"], 95)
        self.urlopen.assert_called_once()
        url = self.urlopen.call_args.args[0]
        self.assertTrue(url.endswith("/sample/json/realtimeStationArrival/0/5/%EC%84%9C%EC%9A%B8"))
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 4)

    def test_key_and_station_exceptions(self):
        self.reply(code="INFO-200")
        args = {**REQUEST, "stops": ["공릉역", "하계"]}
        self.assertEqual(arrivals.get(**args, now=NOW), [])
        self.assertEqual(arrivals.get(**{**REQUEST, "lines": ["모르는 노선"]}, now=NOW), [])
        self.urlopen.assert_not_called()
        with patch.dict("os.environ", {"SEOUL_SUBWAY_KEY": "test-key"}):
            self.assertEqual(arrivals.get(**args, now=NOW), [])
        self.assertIn("/test-key/json/realtimeStationArrival/0/30/", self.urlopen.call_args.args[0])
        self.assertTrue(self.urlopen.call_args.args[0].endswith("%EA%B3%B5%EB%A6%89%28%EC%84%9C%EC%9A%B8%EC%82%B0%EC%97%85%EB%8C%80%EC%9E%85%EA%B5%AC%29"))

    def test_response_and_errors_never_contain_upstream_url(self):
        failure = "http://example.test/private-key"
        with patch.dict("os.environ", {"SEOUL_SUBWAY_KEY": "private-key"}):
            for bad in (URLError(failure), None):
                with self.subTest(bad=bad):
                    self.urlopen.side_effect = bad
                    self.reply({"message": failure}, code="ERROR-999")
                    result = TestClient(app).post("/arrivals", json=REQUEST)
                    self.assertEqual((result.status_code, result.json()), (502, {"error": "지하철 도착 정보를 받지 못했어요."}))

    def test_station_cache_expires(self):
        with patch.object(arrivals, "monotonic") as clock:
            clock.return_value = 0
            self.reply(BASE)
            self.assertEqual(len(arrivals.get(**REQUEST, now=NOW)), 1)
            clock.return_value = 14.9
            self.assertEqual(len(arrivals.get(**REQUEST, now=NOW)), 1)
            self.urlopen.assert_called_once()
            clock.return_value = 15
            self.reply(code="INFO-200")
            self.assertEqual(arrivals.get(**REQUEST, now=NOW), [])
            self.assertEqual(self.urlopen.call_count, 2)

    def test_input_bounds(self):
        client = TestClient(app)
        for changes in ({"stops": ["서울"]}, {"lines": [" "]}, {"types": ["x" * 61]}, {"stops": ["서울"] * 101}):
            response = client.post("/arrivals", json={**REQUEST, **changes})
            self.assertEqual(response.status_code, 400)
        self.urlopen.assert_not_called()
