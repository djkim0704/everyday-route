"""판정(judge.py) 테스트: LLM 이 뽑은 모양의 줄을 직접 만들어 판정을 검사한다. AI · 데이터 없이 돈다."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import ai, judge as J  # noqa: E402

# 광진구 27세 남 · 구직 중 · 혼자 삶 (1인가구는 배우자 없음 + 자녀 없음으로 계산)
PROFILE = {"region": "3040000", "targets": ["self"], "me": {"age": 27, "sex": "M", "work": "jobseeker", "codes": []},
           "spouse": False, "kids": "none", "income": None, "codes": []}


def ctx(profile=PROFILE, role="self", i=0):
    """판정 값: profile 에서 role 의 i 번째 사람을 받는 사람으로"""
    person = J.candidates(profile, role)[i]
    return J.context(profile, person)


ME = ctx()

AGE_19_39 = {"type": "age", "min": 19, "max": 39}
SENIOR = {"type": "age", "min": 65}
SINGLE = {"type": "household", "value": "single"}
NO_HOUSE = {"type": "housing", "value": "no_house"}
BASIC = {"type": "assistance", "value": "basic"}


def line(text, *conds, mode="any", open=False, pref=False):
    return [{"text": text, "mode": mode, "open": open, "preferential": pref, "conds": list(conds)}]


def income(max_pct):
    return {"type": "income", "max": max_pct}


class JudgeTest(unittest.TestCase):
    def v(self, lines, me=ME):
        return J.judge(me, lines)

    def test_yes_no(self):
        self.assertEqual(self.v(line("만 19세~39세 1인 가구", AGE_19_39, SINGLE, mode="all"))["verdict"], "해당")
        r = self.v(line("만 65세 이상 어르신", SENIOR))
        self.assertEqual(r["verdict"], "해당 안 됨")
        self.assertIn("만 65세 이상", r["reason"])

    def test_or_line(self):
        self.assertEqual(self.v(line("장애인, 1인 가구, 국가유공자", {"type": "disability", "value": "disabled"}, SINGLE,
                                     {"type": "group", "value": "veteran"}))["verdict"], "해당")

    def test_unknown_passes_with_depends(self):
        """모르는 조건은 거르지 않고 해당 + depends 로 남긴다 (소득 상한은 소득 필터용)"""
        r = self.v(line("기준 중위소득 150% 이하", income(150)))
        self.assertEqual((r["verdict"], r["depends"], r["income_max"]), ("해당", ["income"], 150))
        self.assertEqual(J.income_fits(150), ["JA0201", "JA0202", "JA0203", "JA0204"])
        self.assertEqual(J.income_fits(None), list(J.INCOME_RANGE))
        known = self.v(line("", income(150)), ctx({**PROFILE, "income": "JA0202"}))
        self.assertEqual((known["verdict"], known["depends"]), ("해당", []))
        self.assertEqual(self.v(line("", income(60)), ctx({**PROFILE, "income": "JA0202"}))["depends"], ["income"])
        self.assertEqual(self.v(line("", income(50)), ctx({**PROFILE, "income": "JA0204"}))["verdict"], "해당 안 됨")

    def test_housing(self):
        youth_no_house = line("무주택 청년", AGE_19_39, NO_HOUSE, mode="all")
        self.assertEqual(self.v(youth_no_house)["depends"], ["housing"])
        self.assertEqual(self.v(youth_no_house, ctx({**PROFILE, "housing": "monthly"}))["verdict"], "해당")
        self.assertEqual(self.v(youth_no_house, ctx({**PROFILE, "housing": "own"}))["verdict"], "해당 안 됨")
        etc = self.v(youth_no_house, ctx({**PROFILE, "housing": "etc"}))      # 부모님 집 등: 무주택인지 모름
        self.assertEqual((etc["verdict"], etc["depends"]), ("해당", ["housing"]))

    def test_assistance_inferred_from_income(self):
        self.assertEqual(self.v(line("기초생활수급자", BASIC))["depends"], ["assistance"])
        self.assertEqual(self.v(line("기초생활수급자", BASIC), ctx({**PROFILE, "income": "JA0204"}))["verdict"], "해당 안 됨")

    def test_open_and_preferential(self):
        r = self.v(line("모든 시민", open=True))
        self.assertEqual((r["verdict"], r["depends"], r["reason"]), ("해당", [], "누구나 신청할 수 있어요."))
        self.assertEqual(self.v([])["depends"], ["other"])           # 아무것도 못 뽑음 → 그 밖의 조건
        r = self.v(line("만 19세~39세 청년", AGE_19_39) + line("장애인 우선 선정", {"type": "disability", "value": "disabled"}, pref=True))
        self.assertEqual(r["verdict"], "해당")
        self.assertEqual(r["perks"], ["장애인 우선 선정"])

    def test_other_text_left(self):
        r = self.v(line("만 19세~39세 청년", AGE_19_39) + line("사업 참여 의지가 있는 사람"))
        self.assertEqual((r["verdict"], r["depends"]), ("해당", ["other"]))

    def test_farmer_and_defector(self):
        farmer = line("농어업인", {"type": "group", "value": "farmer"})
        self.assertEqual(self.v(farmer)["verdict"], "해당 안 됨")                          # 안 골랐으면 아님
        fisher = ctx({**PROFILE, "me": {**PROFILE["me"], "codes": ["JA0314"]}})
        self.assertEqual(self.v(farmer, fisher)["verdict"], "해당")                        # 어업인도 농어업인
        self.assertEqual(self.v(line("북한이탈주민", {"type": "group", "value": "defector"}))["verdict"], "해당 안 됨")

    def test_won_text(self):
        self.assertEqual(J.describe({"type": "assets", "max_won": 400_000_000}), "재산 4억 원 이하")
        self.assertEqual(J.describe({"type": "assets", "max_won": 130_000_000}), "재산 1억 3,000만 원 이하")

    def test_explain(self):
        steps = J.explain(ME, line("만 65세 이상 어르신", SENIOR))
        self.assertEqual((steps[0]["state"], steps[0]["conds"][0]["state"]), ("no", "no"))

    def test_region(self):
        self.assertEqual(self.v(line("광진구에 거주하는 주민", {"type": "region", "area": "광진구"}))["verdict"], "해당")
        self.assertEqual(self.v(line("강릉시에 거주하는 주민", {"type": "region", "area": "강릉시"}))["verdict"], "해당 안 됨")
        self.assertEqual(self.v(line("서울시 거주자", {"type": "region", "area": "서울시"}))["verdict"], "해당")
        self.assertEqual(self.v(line("발전소 주변지역", {"type": "region", "value": "facility_near"}))["depends"], ["other"])


class PeopleTest(unittest.TestCase):
    """받는 사람: 자녀 · 부모님 나이는 그 사람과, 신청인(who applicant) 조건은 나와, 가구 조건은 우리 집과 비교"""
    # 화면은 받는 사람을 하나만 보내지만(options.check), judge 는 사람마다 따로 보므로 여기서는 한 번에 셋을 넣어 본다
    FAMILY = {"region": "3040000", "targets": ["self", "child", "parent"],
              "me": {"age": 34, "sex": "F", "work": "worker", "codes": ["JA0328"]},
              "children": [{"age": 4}, {"age": 9, "codes": ["JA0328"]}], "parents": [{"age": 72, "together": True}],
              "spouse": False, "income": "JA0202", "codes": []}
    UNDER_7 = {"type": "age", "max": 6}

    def test_child_age_is_child(self):
        first, second = (J.judge(ctx(self.FAMILY, "child", i), line("만 7세 미만 아동", self.UNDER_7)) for i in (0, 1))
        self.assertEqual((first["verdict"], second["verdict"]), ("해당", "해당 안 됨"))
        self.assertEqual(J.judge(ctx(self.FAMILY), line("만 7세 미만 아동", self.UNDER_7))["verdict"], "해당 안 됨")

    def test_applicant_condition(self):
        disabled_parent = {"type": "disability", "value": "disabled", "who": "applicant"}
        r = J.judge(ctx(self.FAMILY, "child", 0), line("장애인 부모의 만 7세 미만 자녀", self.UNDER_7, disabled_parent, mode="all"))
        self.assertEqual(r["verdict"], "해당")
        self.assertEqual(J.describe(disabled_parent), "신청인 장애")
        no_self = {**self.FAMILY, "targets": ["child"]}         # 나를 안 고르면 신청인 조건은 모름 → 거르지 않음
        self.assertEqual(J.judge(ctx(no_self, "child", 0), line("", disabled_parent))["depends"], ["other"])

    def test_child_disability_and_student(self):
        dis = {"type": "disability", "value": "disabled"}
        self.assertEqual(J.judge(ctx(self.FAMILY, "child", 1), line("장애아동", dis))["verdict"], "해당")
        self.assertEqual(J.judge(ctx(self.FAMILY, "child", 0), line("장애아동", dis))["verdict"], "해당 안 됨")
        student = line("재학생", {"type": "student", "value": "student"})
        self.assertEqual(J.judge(ctx(self.FAMILY, "child", 1), student)["verdict"], "해당")       # 만 9세 → 학교 다님
        self.assertEqual(J.judge(ctx(self.FAMILY, "child", 0), student)["verdict"], "해당 안 됨")  # 만 4세
        self.assertEqual(J.judge(ctx(self.FAMILY, "parent", 0), student)["verdict"], "해당 안 됨")  # 부모님: 일 안 함

    def test_household_codes_computed(self):
        single_parent = {"type": "household", "value": "single_parent"}
        many = {"type": "household", "value": "many_kids"}
        self.assertEqual(J.judge(ctx(self.FAMILY, "household"), line("한부모 다자녀", single_parent, many, mode="all"))["verdict"], "해당")
        self.assertEqual(J.candidates(self.FAMILY, "household")[0]["label"], "나 · 만 34세")
        self.assertEqual(J.candidates({**self.FAMILY, "targets": ["child"]}, "household"), [])
        self.assertEqual(J.judge(ctx(), line("1인가구", SINGLE))["verdict"], "해당")
        self.assertEqual(J.judge(ctx(self.FAMILY), line("1인가구", SINGLE))["verdict"], "해당 안 됨")

    def test_not_chosen(self):
        self.assertEqual(J.candidates(PROFILE, "child"), [])
        self.assertEqual([p["label"] for p in J.candidates(self.FAMILY, "child")], ["첫째 · 만 4세", "둘째 · 만 9세"])


class RulesFileTest(unittest.TestCase):
    def test_rules_json_valid(self):
        r = json.loads(ai.RULES_PATH.read_text(encoding="utf-8"))
        self.assertTrue(r["conditions"] and r["places"]["values"] and r["llm"]["rules"])


if __name__ == "__main__":
    unittest.main()
