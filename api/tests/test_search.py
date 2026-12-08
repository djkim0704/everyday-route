"""1차 거르기(search)와 입력 검사(options) 테스트. AI · 데이터 없이 돈다."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import options, search  # noqa: E402
from api.app.main import Profile  # noqa: E402

ME = {"district": "광진구", "targets": ["self"], "me": {"age": 27, "sex": "M", "codes": []}, "spouse": False, "kids": "none"}


def _service(i, org="서울특별시 광진구", kind="시군구"):
    return {"서비스ID": f"S{i:03d}", "서비스명": f"서비스 {i}", "소관기관명": org, "소관기관유형": kind,
            "사용자구분": "개인", "조회수": 100 - i}


class RegionTest(unittest.TestCase):
    def test_other_district_agency_excluded(self):
        s = _service(1, org="서울특별시노원구시설관리공단", kind="지방공기업")
        self.assertFalse(search._region_ok(s, "광진구"))

    def test_own_district_and_national(self):
        self.assertTrue(search._region_ok(_service(1), "광진구"))
        self.assertTrue(search._region_ok(_service(1, org="보건복지부", kind="중앙행정기관"), "광진구"))
        self.assertFalse(search._region_ok(_service(1, org="서울특별시 송파구"), "광진구"))


class RunTest(unittest.TestCase):
    def test_age_and_local_first(self):
        services = [_service(1, org="보건복지부", kind="중앙행정기관"), _service(2), _service(3)]
        conds = {"S001": {"JA0110": 0}, "S002": {"JA0110": 0}, "S003": {"JA0110": 65}}
        self.assertEqual([s["서비스ID"] for s in search.run(ME, services, conds)], ["S002", "S001"])

    def test_child_age_code_matches_child(self):
        """나이 코드 0~6 은 고른 자녀가 맞으면 통과 (부모 나이와만 비교하면 빠진다)"""
        services, conds = [_service(1)], {"S001": {"JA0110": 0, "JA0111": 6}}
        self.assertEqual(search.run(ME, services, conds), [])
        parent = {**ME, "targets": ["self", "child"], "children": [{"age": 3}]}
        self.assertEqual(len(search.run(parent, services, conds)), 1)
        unborn = {**ME, "targets": ["child"], "me": None, "children": [{"age": None}]}
        self.assertEqual(len(search.run(unborn, services, conds)), 1)


class UnknownTest(unittest.TestCase):
    """답하지 않은 정보로는 거르지 않는다"""
    SINGLE_ONLY = {"S001": {"JA0404": "Y"}}          # 1인가구 대상
    WORKER_ONLY = {"S001": {"JA0326": "Y"}}          # 근로자 대상
    FEMALE_ONLY = {"S001": {"JA0102": "Y"}}

    def test_house_code_unknown_passes(self):
        services = [_service(1)]
        self.assertEqual(len(search.run(ME, services, self.SINGLE_ONLY)), 1)                       # 배우자 없음 · 자녀 없음 → 1인가구
        self.assertEqual(search.run({**ME, "spouse": True}, services, self.SINGLE_ONLY), [])     # 배우자 있음 → 아님
        self.assertEqual(len(search.run({**ME, "spouse": None}, services, self.SINGLE_ONLY)), 1)  # 모름 → 통과

    def test_work_unknown_passes(self):
        services = [_service(1)]
        self.assertEqual(len(search.run(ME, services, self.WORKER_ONLY)), 1)                      # 하는 일 안 답함
        jobseeker = {**ME, "me": {**ME["me"], "work": "jobseeker"}}
        self.assertEqual(search.run(jobseeker, services, self.WORKER_ONLY), [])

    def test_sex_unknown_passes(self):
        services = [_service(1)]
        self.assertEqual(search.run(ME, services, self.FEMALE_ONLY), [])                          # 나 · 남성
        child = {**ME, "targets": ["child"], "me": None, "children": [{"age": 5}]}               # 자녀 성별은 안 물음
        self.assertEqual(len(search.run(child, services, self.FEMALE_ONLY)), 1)

    def test_house_codes_known(self):
        h = options.house_codes({**ME, "spouse": None, "kids": None})
        self.assertNotIn(options.SINGLE, h["known"])
        self.assertNotIn(options.NO_HOUSE, h["known"])
        self.assertNotIn(options.NO_HOUSE, options.house_codes({**ME, "housing": "etc"})["known"])
        parent = options.people({**ME, "targets": ["parent"], "parents": [{"age": 78, "disabled": True}]})["parent"][0]
        self.assertEqual((parent["codes"], parent["known"]), ({"JA0328"}, {"JA0328"}))   # 부모님은 장애만 안다
        h = options.house_codes({**ME, "housing": "monthly"})
        self.assertEqual((options.SINGLE in h["yes"], options.NO_HOUSE in h["yes"]), (True, True))


class CheckTest(unittest.TestCase):
    def test_chosen_target_needs_info(self):
        for bad in ({"targets": []}, {"targets": ["child"]}, {"targets": ["self"], "me": None},
                    {"targets": ["self", "parent"], "parents": [{"age": 70}]},
                    {"me": {"age": 3, "work": "astronaut"}}, {"codes": ["JA0404"]}, {"kids": "seven"}):
            with self.assertRaises(options.BadProfile):
                options.check({**ME, **bad})


class BenchCasesTest(unittest.TestCase):
    def test_cases_are_valid_profiles(self):
        cases = json.loads((Path(__file__).resolve().parents[2] / "bench" / "cases.json").read_text())
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        for c in cases:
            options.check(Profile(**c["profile"]).model_dump())


if __name__ == "__main__":
    unittest.main()
