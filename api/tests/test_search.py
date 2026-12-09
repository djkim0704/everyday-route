"""1차 거르기(search)와 입력 검사(options) 테스트. AI · 데이터 없이 돈다."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import options, regions, search  # noqa: E402
from api.app.main import Profile  # noqa: E402

ME = {"region": "3040000", "targets": ["self"], "me": {"age": 27, "sex": "M", "codes": []}, "spouse": False, "kids": "none"}


def _service(i, org="서울특별시 광진구", kind="시군구", code="3040000"):
    return {"서비스ID": f"S{i:03d}", "서비스명": f"서비스 {i}", "소관기관명": org, "소관기관유형": kind, "소관기관코드": code,
            "사용자구분": "개인", "지원유형": "현금", "조회수": 100 - i}


GWANGJIN = regions.get("3040000")


class RegionTest(unittest.TestCase):
    """지역은 소관기관코드로: 내 시군구 · 시도 · 시도 교육청 코드와 중앙부처 · 전국 공공기관만"""
    def test_other_district_agency_excluded(self):
        s = _service(1, org="서울특별시노원구시설관리공단", kind="지방공기업", code="3100000")
        self.assertFalse(search._region_ok(s, GWANGJIN))
        own = _service(2, org="광진구시설관리공단", kind="지방공기업", code="3040000")
        self.assertTrue(search._region_ok(own, GWANGJIN))

    def test_own_district_sido_and_national(self):
        self.assertTrue(search._region_ok(_service(1), GWANGJIN))
        self.assertTrue(search._region_ok(_service(1, org="서울특별시", kind="광역시도", code="6110000"), GWANGJIN))
        self.assertTrue(search._region_ok(_service(1, org="서울특별시교육청", kind="교육청", code="7010000"), GWANGJIN))
        self.assertTrue(search._region_ok(_service(1, org="보건복지부", kind="중앙행정기관", code="1352000"), GWANGJIN))
        self.assertFalse(search._region_ok(_service(1, org="서울특별시 송파구", code="3230000"), GWANGJIN))
        self.assertFalse(search._region_ok(_service(1, org="부산광역시", kind="광역시도", code="6260000"), GWANGJIN))


class RegionTableTest(unittest.TestCase):
    def test_table(self):
        sido = regions.tree()
        self.assertEqual((len(sido), sum(len(s["sigungu"]) for s in sido)), (16, 227))
        self.assertEqual((GWANGJIN["name"], GWANGJIN["orgs"]), ("서울특별시 광진구", ("3040000", "6110000", "7010000")))
        self.assertIn("서울", GWANGJIN["words"])
        sejong = regions.get("5690000")                      # 시군구가 없는 시도는 시도 코드로 고른다
        self.assertEqual((sejong["name"], sejong["sigungu"]), ("세종특별자치시", None))
        self.assertIsNone(regions.get("9999999"))

    def test_short_names(self):
        self.assertEqual([regions._short(n) for n in ("서울특별시", "경기도", "충청북도", "전북특별자치도", "전남광주통합특별시")],
                         ["서울", "경기", "충북", "전북", "전남광주"])


class CashTest(unittest.TestCase):
    """지원유형은 현금 · 융자 · 장학금만: 하나라도 있으면 통과, 감면 · 보험은 뺀다"""
    def test_cash_only(self):
        for kind, ok in (("현금", True), ("현금(융자)", True), ("현금(장학금)", True), ("이용권||현금", True),
                         ("현금(감면)", False), ("현금(보험)", False), ("이용권", False), ("현물||기타(상담)", False), (None, False)):
            self.assertEqual(search._cash_ok({"지원유형": kind}), ok, kind)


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
        bare = {k: v for k, v in ME.items() if k not in ("spouse", "kids")}
        self.assertEqual(len(search.run(bare, services, self.SINGLE_ONLY)), 1)                    # 안 보냄 → 기본 없음 → 1인가구

    def test_work_default_none(self):
        services = [_service(1)]
        self.assertEqual(search.run(ME, services, self.WORKER_ONLY), [])                          # 안 보냄 → 일 안 함
        worker = {**ME, "me": {**ME["me"], "work": "worker"}}
        self.assertEqual(len(search.run(worker, services, self.WORKER_ONLY)), 1)
        jobseeker = {**ME, "me": {**ME["me"], "work": "jobseeker"}}
        self.assertEqual(search.run(jobseeker, services, self.WORKER_ONLY), [])

    def test_sex_unknown_passes(self):
        services = [_service(1)]
        self.assertEqual(search.run(ME, services, self.FEMALE_ONLY), [])                          # 나 · 남성
        child = {**ME, "targets": ["child"], "me": None, "children": [{"age": 5}]}               # 자녀 성별은 안 물음
        self.assertEqual(len(search.run(child, services, self.FEMALE_ONLY)), 1)

    def test_house_codes_known(self):
        h = options.house_codes({**ME, "spouse": None, "kids": None})                  # 배우자 · 자녀는 기본 없음
        self.assertIn(options.SINGLE, h["known"])
        self.assertIn(options.SINGLE, h["yes"])
        self.assertNotIn(options.NO_HOUSE, h["known"])
        self.assertNotIn(options.NO_HOUSE, options.house_codes({**ME, "housing": "etc"})["known"])
        parent = options.people({**ME, "targets": ["parent"], "parents": [{"age": 78, "codes": ["JA0328", "JA0313"]}]})["parent"][0]
        self.assertEqual(parent["codes"], {"JA0328", "JA0313"})
        self.assertTrue({"JA0330", "JA0329", "JA0320", "JA0326"} <= parent["known"])  # 병 · 보훈 · 하는 일도 안다
        h = options.house_codes({**ME, "housing": "monthly"})
        self.assertEqual((options.SINGLE in h["yes"], options.NO_HOUSE in h["yes"]), (True, True))


class DecideTest(unittest.TestCase):
    """코드 세 가지: 계산(나이 → 학교, 배우자 · 자녀 · 임신 · 출산은 기본 없음), 묻지 않으면 아님(농어업인 등), 모름(비운 것)"""
    def only(self, code, profile=ME):
        return len(search.run(profile, [_service(1)], {"S001": {code: "Y"}}))

    def test_school_from_age(self):
        self.assertEqual(self.only("JA0318"), 0)                                       # 27세는 중학생 아님
        teen = {**ME, "targets": ["child"], "me": None, "children": [{"age": 14}]}
        self.assertEqual((self.only("JA0318", teen), self.only("JA0317", teen)), (1, 0))

    def test_unasked_groups_no(self):
        self.assertEqual(self.only("JA0314"), 0)                                       # 어업인: 안 골랐으면 아님
        fisher = {**ME, "me": {**ME["me"], "codes": ["JA0314"]}}
        self.assertEqual(self.only("JA0314", fisher), 1)
        self.assertEqual(self.only("JA0402"), 0)

    def test_pregnancy_default_none(self):
        for code in ("JA0301", "JA0302", "JA0303"):                                    # 임신 · 출산은 기본 없음
            self.assertEqual(self.only(code), 0)
        self.assertEqual(self.only("JA0302", {**ME, "pregnancy": "pregnant"}), 1)
        unborn = {**ME, "targets": ["child"], "me": None, "children": [{"age": None}]}  # 태어날 아이 → 임신 중
        self.assertEqual(self.only("JA0302", unborn), 1)

    def test_child_and_parent_answers(self):
        kids = {**ME, "targets": ["child"], "me": None, "children": [{"age": 9}, {"age": 20, "work": "jobseeker"}]}
        self.assertEqual(self.only("JA0329", kids), 0)                                 # 보훈: 안 골랐으면 아님
        self.assertEqual(self.only("JA0327", kids), 1)                                 # 20세 자녀 구직 중
        young = {**kids, "children": [{"age": 15, "work": "jobseeker"}]}
        self.assertEqual(self.only("JA0327", young), 0)                                # 18세 미만은 일 안 함
        mom = {**ME, "targets": ["parent"], "me": None, "parents": [{"age": 70, "codes": ["JA0313"]}]}
        self.assertEqual((self.only("JA0313", mom), self.only("JA0330", mom)), (1, 0))

    def test_housing_blank_unknown(self):
        self.assertEqual(self.only("JA0412"), 1)
        self.assertEqual(self.only("JA0412", {**ME, "housing": "own"}), 0)


class CheckTest(unittest.TestCase):
    def test_chosen_target_needs_info(self):
        good = {**ME, "housing": "own"}
        options.check(good)
        for bad in ({"targets": []}, {"targets": ["child"]}, {"targets": ["self"], "me": None},
                    {"targets": ["self", "parent"], "parents": [{"age": 70}]},
                    {"me": {"age": 3, "work": "astronaut"}}, {"codes": ["JA0404"]}, {"kids": "seven"},
                    {"me": {"age": 27}},                                                       # 나는 성별 필수
                    {"housing": None},                                                         # 사는 집 필수
                    {"targets": ["parent"], "parents": [{"age": 70, "work": "student"}]},      # 부모님은 학생 없음
                    {"targets": ["child"], "children": [{"age": 5, "codes": ["JA0313"]}]}):   # 자녀는 농어업인 칸 없음
            with self.assertRaises(options.BadProfile):
                options.check({**good, **bad})


class BenchCasesTest(unittest.TestCase):
    def test_cases_are_valid_profiles(self):
        cases = json.loads((Path(__file__).resolve().parents[2] / "bench" / "cases.json").read_text())
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        for c in cases:
            options.check(Profile(**c["profile"]).model_dump())


if __name__ == "__main__":
    unittest.main()
