"""도보 경로. 카카오에는 연결하지 않는다."""
import unittest
from unittest import mock

from fastapi.testclient import TestClient
import httpx

from api.app import walk
from api.app.main import app


START = {"lat": 37.55, "lng": 126.97}
END = {"lat": 37.49, "lng": 127.02}
LINK = "https://map.kakao.com/link/by/walk/example"
POINTS = [[126.97, 37.55], [126.98, 37.54]]


def sample(**changes):
    data = {
        "status": "OK",
        "route": {
            "properties": {"totalDistance": 1666, "totalTime": 1774, "landingUrl": LINK},
            "legs": [{"properties": {"distance": 1666, "time": 1774}, "steps": [
                {"path": {"points": POINTS},
                 "properties": {"distance": 59, "guidance": "59m 이동", "time": 53}},
                {"path": {"points": [[126.98, 37.54], [127.02, 37.49]]},
                 "properties": {"distance": 1607, "guidance": "도착", "time": 1721}},
            ]}],
        },
    }
    data.update(changes)
    return data


class WalkTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        env = mock.patch.dict("os.environ", {"KAKAO_REST_KEY": "fake-key"})
        upstream = mock.patch.object(walk.httpx, "get")
        env.start()
        self.upstream = upstream.start()
        self.addCleanup(env.stop)
        self.addCleanup(upstream.stop)

    def reply(self, data, status=200):
        self.upstream.return_value = httpx.Response(status, json=data, request=httpx.Request("GET", walk.URL))

    def post(self, **changes):
        return self.client.post("/routes/walk", json={"start": START, "end": END, **changes})

    def test_ok_shape_and_request(self):
        self.reply(sample())
        r = self.post()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertIsNone(body["message"])
        route = body["routes"][0]
        self.assertEqual(route["kind"], "WALK")
        self.assertEqual(route["minutes"], 30)
        self.assertEqual(route["distance"], 1666)
        self.assertEqual(route["transfers"], 0)
        self.assertEqual(route["fare"], {})
        self.assertIsNone(route["first"])
        self.assertEqual(route["url"], LINK)
        self.assertEqual(route["steps"][0], {
            "type": "WALKING", "minutes": 1, "vehicles": [], "from": "", "to": "",
            "guidance": "59m 이동", "points": POINTS,
        })
        self.assertEqual(route["steps"][1]["minutes"], 29)
        self.upstream.assert_called_once_with(
            walk.URL, params={"start_x": 126.97, "start_y": 37.55, "end_x": 127.02, "end_y": 37.49},
            headers={"Authorization": "KakaoAK fake-key"}, timeout=8)

    def test_bad_points_and_untrusted_link(self):
        data = sample()
        data["route"]["properties"]["landingUrl"] = "https://map.kakao.com.example/"
        data["route"]["legs"][0]["steps"][0]["path"] = {"points": [[126.97, 37.55], ["126.98", 37.54]]}
        self.reply(data)
        route = self.post().json()["routes"][0]
        self.assertEqual(route["steps"][0]["points"], [])
        self.assertIsNone(route["url"])

    def test_statuses(self):
        self.reply({"status": "SAME_POINT"})
        r = self.post()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"error": "출발지와 도착지가 같아요. 다른 장소를 골라 주세요."})
        for state, message in (
            ("TOO_FAR_AWAY", "걸어가기에는 너무 멀어요."),
            ("TOO_MANY_SEARCH_LINK", "걸어가기에는 너무 멀어요."),
            ("START_LINK_NOT_FOUND", "출발지 근처에서 걷는 길을 찾지 못했어요."),
            ("END_LINK_NOT_FOUND", "도착지 근처에서 걷는 길을 찾지 못했어요."),
            ("ROUTE_RESULT_NOT_FOUND", "두 장소 사이의 걷는 길을 찾지 못했어요."),
        ):
            with self.subTest(state=state):
                self.reply({"status": state})
                r = self.post()
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json(), {"routes": [], "message": message})

    def test_bad_coordinates(self):
        for point in ({"lat": 32.99, "lng": 126}, {"lat": 39.01, "lng": 126}, {"lat": 37, "lng": 123.99},
                      {"lat": 37, "lng": 132.01}, {"lat": "37", "lng": 126}, {"lat": True, "lng": 126}):
            with self.subTest(point=point):
                r = self.post(start=point)
                self.assertEqual(r.status_code, 400)
                self.assertEqual(list(r.json()), ["error"])
        self.upstream.assert_not_called()

    def test_missing_key(self):
        with mock.patch.dict("os.environ", {"KAKAO_REST_KEY": ""}):
            self.assertEqual(self.post().status_code, 503)
        self.upstream.assert_not_called()

    def test_upstream_errors_hide_response(self):
        for status, data in [(403, {"message": "fake-key"}), (200, {"status": "fake-key"}),
                             (200, {"status": "OK", "route": {}})]:
            self.reply(data, status)
            r = self.post()
            self.assertEqual(r.status_code, 502)
            self.assertEqual(r.json(), {"error": "걷는 경로 정보를 받지 못했어요."})
        self.upstream.side_effect = httpx.ReadTimeout("fake-key")
        self.assertEqual(self.post().status_code, 502)
