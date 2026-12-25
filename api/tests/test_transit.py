"""대중교통 경로와 장소 검색. 카카오에는 연결하지 않는다."""
from datetime import datetime, timezone
import unittest
from unittest import mock

from fastapi.testclient import TestClient
import httpx

from api.app import places, transit
from api.app.main import app


START = {"lat": 37.55, "lng": 126.97}
END = {"lat": 37.49, "lng": 127.02}
LINK = "https://map.kakao.com/link/by/traffic/example"


def route(seconds, *vehicles, fare=None, other_bus=None):
    def bus(names):
        return {"properties": {"type": "BUS", "time": 400,
                               "stops": [{"name": "서울역"}, {"name": "시청"}],
                               "vehicles": [{"name": name, "type": "간선"} for name in names]}}

    steps = [{"properties": {"type": "WALKING", "time": 60}}, bus(vehicles)]
    if other_bus is not None:
        steps.append(bus(other_bus))
    return {"properties": {"totalTime": seconds, "transfers": len(steps) - 2, "fare": fare}, "steps": steps}


class TransitTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        env = mock.patch.dict("os.environ", {"KAKAO_REST_KEY": "fake-key"})
        upstream = mock.patch.object(transit.httpx, "get")
        env.start()
        self.upstream = upstream.start()
        self.addCleanup(env.stop)
        self.addCleanup(upstream.stop)

    def reply(self, data, status=200):
        self.upstream.return_value = httpx.Response(status, json=data, request=httpx.Request("GET", transit.URL))

    def post(self, **changes):
        return self.client.post("/routes", json={"start": START, "end": END, **changes})

    def at(self, hour, minute=0):
        return transit.get(START, END, datetime(2026, 1, 1, hour, minute, tzinfo=transit.SEOUL))["routes"]

    def test_night_filter_and_boundaries(self):
        self.reply({"status": "OK", "routes": [
            route(900, "N75(심야)"), route(1200, "402", "N16(심야)"),
            route(1500, "421", other_bus=["N75(심야)"]),
        ]})
        for hour, minute in [(5, 0), (12, 0), (22, 59)]:
            with self.subTest(hour=hour, minute=minute):
                routes = self.at(hour, minute)
                self.assertEqual(len(routes), 1)
                self.assertEqual(routes[0]["steps"][1]["vehicles"], ["402"])
                self.assertEqual(routes[0]["first"], {"stop": "서울역", "vehicles": ["402"]})
        for hour, minute in [(23, 0), (0, 0), (4, 59)]:
            with self.subTest(hour=hour, minute=minute):
                routes = self.at(hour, minute)
                self.assertEqual(len(routes), 3)
                self.assertEqual(routes[1]["first"]["vehicles"], ["402", "N16(심야)"])
        utc = datetime(2026, 1, 1, 14, tzinfo=timezone.utc)
        self.assertEqual(len(transit.get(START, END, utc)["routes"]), 3)

    def test_sort_limit_and_fares(self):
        self.reply({"status": "OK", "properties": {"landingURL": LINK}, "routes": [
            route(600, "100"), route(360, "200"), route(301, "300", fare={"min": 1500, "max": 1800}),
            route(241, "400", fare={"value": 1700}),
        ]})
        routes = self.at(12)
        self.assertEqual([r["minutes"] for r in routes], [5, 6, 6])
        self.assertEqual([r["first"]["vehicles"][0] for r in routes], ["400", "300", "200"])
        self.assertEqual([r["fare"] for r in routes], [{"value": 1700}, {"min": 1500, "max": 1800}, {}])
        self.assertEqual(routes[0]["url"], LINK)
        self.upstream.assert_called_once_with(
            transit.URL, params={"start_x": 126.97, "start_y": 37.55, "end_x": 127.02, "end_y": 37.49},
            headers={"Authorization": "KakaoAK fake-key"}, timeout=8)

    def test_fastest_overall_and_by_transport(self):
        incoming = []
        for minutes in range(1, 12):
            entry = route(minutes * 60, str(minutes), other_bus=["2호선"] if minutes <= 3 else None)
            entry["properties"]["type"] = "BUS"
            if minutes <= 3 or minutes % 2:
                entry["steps"][-1]["properties"]["type"] = "SUBWAY"
            incoming.append(entry)
        self.reply({"status": "OK", "routes": incoming[::-1]})
        routes = self.at(12)
        self.assertEqual([r["minutes"] for r in routes], list(range(1, 10)))
        self.assertEqual([r["kind"] for r in routes], ["MIXED"] * 3 + ["BUS", "SUBWAY"] * 3)

    def test_transport_already_in_overall_is_counted_once(self):
        subway = route(600, "1호선")
        subway["steps"][1]["properties"]["type"] = "SUBWAY"
        self.reply({"status": "OK", "routes": [route(i * 60, "101") for i in range(1, 5)] + [subway]})
        self.assertEqual([(r["minutes"], r["kind"]) for r in self.at(12)],
                         [(1, "BUS"), (2, "BUS"), (3, "BUS"), (10, "SUBWAY")])

    def test_subway_steps_include_stations_and_vehicle_types(self):
        entry = route(600, "4호선")
        subway = entry["steps"][1]["properties"]
        subway["type"] = "SUBWAY"
        subway["vehicles"] = [{"name": "4호선", "type": "일반"}, {"name": "4호선", "type": "급행"}]
        self.reply({"status": "OK", "routes": [entry]})
        walking, ride = self.at(12)[0]["steps"]
        self.assertNotIn("stops", walking)
        self.assertNotIn("types", walking)
        self.assertEqual(ride["stops"], ["서울역", "시청"])
        self.assertEqual(ride["types"], ["일반", "급행"])

    def test_step_points(self):
        for path, expected in [
            ({"points": [[126.97, 37.55], [127.02, 37.49]]}, [[126.97, 37.55], [127.02, 37.49]]),
            (None, []),
            ("잘못된 path", []),
            ({"points": [[126.97, 37.55], ["127.02", 37.49]]}, []),
            ({"points": [[126.97, 37.55], [127.02, 37.49, 0]]}, []),
            ({"points": [[126.97, 37.55], [181, 37.49]]}, []),
        ]:
            with self.subTest(path=path):
                found = route(600, "100")
                if path is not None:
                    found["steps"][1]["path"] = path
                self.reply({"status": "OK", "routes": [found]})
                result = self.at(12)[0]
                self.assertEqual(result["steps"][0]["points"], [])
                self.assertEqual(result["steps"][1]["points"], expected)
                self.assertEqual(result["first"]["vehicles"], ["100"])

    def test_untrusted_link_and_only_night_routes(self):
        self.reply({"status": "OK", "properties": {"landingURL": "https://map.kakao.com.example/"},
                    "routes": [route(900, "N75(심야)")]})
        self.assertEqual(self.at(12), [])
        self.assertIsNone(self.at(23)[0]["url"])

    def test_statuses(self):
        for state in ("STARTNODES_NULL", "ENDNODES_NULL", "NO_RESULTS"):
            with self.subTest(state=state):
                self.reply({"status": state})
                r = self.post()
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["routes"], [])
                self.assertTrue(r.json()["message"])
        for state in ("EQUAL_POINTS", "INVALID_REQUEST"):
            with self.subTest(state=state):
                self.reply({"status": state})
                r = self.post()
                self.assertEqual(r.status_code, 400)
                self.assertEqual(list(r.json()), ["error"])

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
            self.assertEqual(self.client.get("/places", params={"q": "서울역"}).status_code, 503)
        self.upstream.assert_not_called()

    def test_upstream_errors_hide_response(self):
        for status, data in [(403, {"message": "fake-key"}), (200, {"status": "fake-key"}),
                             (200, {"status": "OK", "routes": [{}]})]:
            self.reply(data, status)
            r = self.post()
            self.assertEqual(r.status_code, 502)
            self.assertEqual(r.json(), {"error": "대중교통 경로 정보를 받지 못했어요."})
        self.upstream.side_effect = httpx.ReadTimeout("fake-key")
        self.assertEqual(self.post().status_code, 502)
        self.assertEqual(self.client.get("/places", params={"q": "서울역"}).status_code, 502)

    def test_places_returns_ten_with_categories_and_does_not_send_position(self):
        doc = {"place_name": "서울역", "road_address_name": "서울", "y": "37.55", "x": "126.97"}
        docs = [{**doc, "category_group_name": "지하철역"},
                {**doc, "category_name": "음식점 > 카페 > 커피전문점"}, doc]
        self.reply({"documents": docs * 4})
        with mock.patch.object(places, "_cache", {}):
            r = self.client.get("/places", params={"q": " 서울역 "})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"places": [
            {"name": "서울역", "address": "서울", "category": category, **START}
            for category in (["지하철역", "커피전문점", ""] * 4)[:10]
        ]})
        self.upstream.assert_called_once()
        self.assertEqual(self.upstream.call_args.kwargs["params"], {"query": "서울역", "size": 10})

    def test_places_cache_reuses_results_and_evicts_oldest_query(self):
        self.reply({"documents": []})
        with mock.patch.object(places, "_cache", {}), mock.patch.object(places, "CACHE_LIMIT", 2):
            for query in ("첫째", "둘째", "첫째", "셋째"):
                places.candidates(query)
            self.assertEqual(self.upstream.call_count, 3)
            self.assertEqual(list(places._cache), ["둘째", "셋째"])
            places.candidates("첫째")
            self.assertEqual(self.upstream.call_count, 4)

    def test_unknown_api_address_has_error_shape(self):
        response = self.client.get("/not-found")
        self.assertEqual((response.status_code, list(response.json())), (404, ["error"]))
