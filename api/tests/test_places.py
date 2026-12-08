"""지도: 신청할 곳 묶기 · 가장 가까운 곳 고르기. 카카오 검색을 가짜로 바꿔서 키 · 네트워크 없이 돈다."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import places  # noqa: E402

DOCS = {
    "행정복지센터": [{"place_name": "주차장", "category_name": "교통 > 주차장", "x": "127.0", "y": "37.5", "distance": "10"},
                {"place_name": "자양1동주민센터", "category_name": "공공 > 동행정복지센터", "x": "127.001", "y": "37.5", "distance": "90"}],
    "광진구청": [{"place_name": "광진구청", "category_name": "공공 > 구청", "x": "127.0", "y": "37.5"}],
    "광진구 보건소": [{"place_name": "광진보건소 분소", "category_name": "의료 > 보건소", "x": "127.0", "y": "37.5"},
                 {"place_name": "광진구보건소", "category_name": "의료 > 보건소", "x": "127.0", "y": "37.501"}],
}


def fake_search(query, lng=None, lat=None, size=5):
    return DOCS.get(query, [])


class PlacesTest(unittest.TestCase):
    def setUp(self):
        self.p = mock.patch.object(places, "_search", fake_search)
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_category_filter_and_main_building(self):
        self.assertEqual(places.nearest("community_center", "광진구", 37.5, 127.0)["name"], "자양1동주민센터")
        self.assertEqual(places.nearest("health_center", "광진구", 37.5, 127.0)["name"], "광진구보건소")

    def test_own_district_distance_from_me(self):
        self.assertEqual(places.nearest("district_office", "광진구", 37.5, 127.0)["distance"], 0)
        self.assertGreater(places.nearest("district_office", "광진구", 37.51, 127.0)["distance"], 1000)
        self.assertNotIn("distance", DOCS["광진구청"][0])          # 저장된 검색 결과는 그대로

    def test_map_groups(self):
        items = [{"id": "A", "name": "가", "verdict": "해당", "places": ["community_center", "online"]},
                 {"id": "B", "name": "나", "verdict": "확인 필요", "places": ["online"]},
                 {"id": "C", "name": "다", "verdict": "아마 해당", "places": ["other"]},
                 {"id": "D", "name": "라", "verdict": "해당", "places": ["tax_office"]}]
        m = places.map_get(items, "광진구", 37.5, 127.0)
        self.assertEqual([(p["label"], len(p["services"])) for p in m["places"]], [("주민센터", 1)])
        self.assertEqual(([s["id"] for s in m["online"]], [s["id"] for s in m["unknown"]]), (["B"], ["C"]))
        self.assertEqual(m["missing_kinds"], ["세무서"])
        self.assertTrue(m["mine"])


if __name__ == "__main__":
    unittest.main()
