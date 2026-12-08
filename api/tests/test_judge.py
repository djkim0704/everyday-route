"""판정(judge.py) 테스트: LLM 이 뽑은 모양의 줄을 직접 만들어 판정을 검사한다. AI · 데이터 없이 돈다."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import extract as E, judge as J  # noqa: E402

ME = {"district": "광진구", "age": 27, "sex": "M", "income": None, "codes": ["JA0404", "JA0327"], "extra": {}}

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

    def test_unknown_asks(self):
        r = self.v(line("기준 중위소득 150% 이하", income(150)))
        self.assertEqual((r["verdict"], r["missing"]), ("확인 필요", ["소득"]))
        self.assertEqual(self.v(line("", income(150)), {**ME, "income": "JA0202"})["verdict"], "해당")
        self.assertEqual(self.v(line("", income(60)), {**ME, "income": "JA0202"})["verdict"], "확인 필요")
        self.assertEqual(self.v(line("", income(50)), {**ME, "income": "JA0204"})["verdict"], "해당 안 됨")

    def test_extra_answers(self):
        youth_no_house = line("무주택 청년", AGE_19_39, NO_HOUSE, mode="all")
        self.assertEqual(self.v(youth_no_house)["missing"], ["주거 형태"])
        self.assertEqual(self.v(youth_no_house, {**ME, "extra": {"housing": "monthly"}})["verdict"], "해당")
        self.assertEqual(self.v(youth_no_house, {**ME, "extra": {"housing": "own"}})["verdict"], "해당 안 됨")

    def test_assistance_inferred_from_income(self):
        self.assertEqual(self.v(line("기초생활수급자", BASIC))["missing"], ["수급·차상위"])
        self.assertEqual(self.v(line("기초생활수급자", BASIC), {**ME, "income": "JA0204"})["verdict"], "해당 안 됨")

    def test_open_and_preferential(self):
        self.assertEqual(self.v(line("모든 시민", open=True))["verdict"], J.OPEN_ONLY)
        self.assertEqual(self.v([])["verdict"], J.NO_CONDITIONS)
        r = self.v(line("만 19세~39세 청년", AGE_19_39) + line("장애인 우선 선정", {"type": "disability", "value": "disabled"}, pref=True))
        self.assertEqual(r["verdict"], "해당")
        self.assertEqual(r["perks"], ["장애인 우선 선정"])

    def test_other_text_left(self):
        r = self.v(line("만 19세~39세 청년", AGE_19_39) + line("사업 참여 의지가 있는 사람"))
        self.assertEqual(r["verdict"], J.ONLY_OTHER_LEFT)

    def test_won_text(self):
        self.assertEqual(J.describe({"type": "assets", "max_won": 400_000_000}), "재산 4억 원 이하")
        self.assertEqual(J.describe({"type": "assets", "max_won": 130_000_000}), "재산 1억 3,000만 원 이하")

    def test_explain(self):
        steps = J.explain(ME, line("만 65세 이상 어르신", SENIOR))
        self.assertEqual((steps[0]["state"], steps[0]["conds"][0]["state"]), ("no", "no"))

    def test_region(self):
        self.assertEqual(self.v(line("광진구에 거주하는 주민", {"type": "region", "area": "광진구"}))["verdict"], "해당")
        self.assertEqual(self.v(line("강릉시에 거주하는 주민", {"type": "region", "area": "강릉시"}))["verdict"], "해당 안 됨")


class RulesFileTest(unittest.TestCase):
    def test_rules_json_valid(self):
        r = json.loads(E.RULES_PATH.read_text(encoding="utf-8"))
        self.assertTrue(r["conditions"] and r["places"]["values"] and r["llm"]["rules"])


if __name__ == "__main__":
    unittest.main()
