"""룰 뽑기(extract.json)와 룰 판정(judge.json) 테스트. JSON 에 적힌 examples 를 그대로 검사해서,
룰을 더할 때 examples 만 같이 적으면 테스트가 따라온다."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import extract as E, judge as J  # noqa: E402

ME = {"district": "광진구", "age": 27, "sex": "M", "income": None, "codes": ["JA0404", "JA0327"], "extra": {}}


def line(text):
    return E.extract({"지원대상": text})


class ExtractExamplesTest(unittest.TestCase):
    """extract.json 의 examples 가 모두 그대로 뽑히는지"""

    def test_pattern_examples(self):
        for ctype, c in E.rules()["conditions"].items():
            for p in c.get("patterns", []):
                for ex in p.get("examples", []):
                    with self.subTest(ctype=ctype, text=ex["text"]):
                        got = [f for f in E.extract_line(ex["text"]) if f["type"] == ctype]
                        self.assertTrue(any(all(f.get(k) == v for k, v in ex["expect"].items()) for f in got), got)

    def test_word_examples(self):
        for ctype, c in E.rules()["conditions"].items():
            for value, w in c.get("words", {}).items():
                for text in w.get("examples", []):
                    with self.subTest(ctype=ctype, value=value, text=text):
                        self.assertIn(value, [f.get("value") for f in E.extract_line(text) if f["type"] == ctype])

    def test_open_examples(self):
        o = E.rules()["open"]
        for text in o.get("examples", []) + [x for p in o.get("patterns", []) for x in p.get("examples", [])]:
            with self.subTest(text=text):
                self.assertTrue(E.is_open(text))

    def test_include_examples(self):
        for ex in E.rules()["include"].get("examples", []):
            t, v = ex["not"].split(".")
            with self.subTest(text=ex["text"]):
                self.assertNotIn((t, v), [(f["type"], f.get("value")) for f in E.extract_line(ex["text"])])

    def test_rules_json_valid(self):
        for name in ("extract.json", "judge.json"):
            json.loads((Path(E.__file__).parent / "rules" / name).read_text(encoding="utf-8"))


class ExtractTest(unittest.TestCase):
    def test_list_is_or_and_words_make_and(self):
        self.assertEqual(line("장애인, 국가유공자, 다문화가족")[0]["mode"], "any")
        self.assertEqual(line("만 19세 이상이면서 중위소득 150% 이하")[0]["mode"], "all")

    def test_child_age_ignored(self):
        self.assertEqual([c for c in line("만 20세 미만 자녀를 3명 이상 양육")[0]["conds"] if c["type"] == "age"], [])

    def test_money_and_months(self):
        self.assertEqual(E._won("1억 3천만"), 130_000_000)
        self.assertEqual(E._won("8,000만"), 80_000_000)
        self.assertEqual(E._months("2년"), 24)


class JudgeTest(unittest.TestCase):
    def v(self, text, me=ME):
        return J.judge(me, line(text))

    def test_yes_no(self):
        self.assertEqual(self.v("만 19세~39세 1인 가구")["verdict"], "해당")
        r = self.v("만 65세 이상 어르신")
        self.assertEqual(r["verdict"], "해당 안 됨")
        self.assertIn("만 65세 이상", r["reason"])

    def test_or_line(self):
        self.assertEqual(self.v("장애인, 1인 가구, 국가유공자")["verdict"], "해당")

    def test_unknown_asks(self):
        r = self.v("기준 중위소득 150% 이하")
        self.assertEqual((r["verdict"], r["missing"]), ("확인 필요", ["소득"]))
        self.assertEqual(self.v("기준 중위소득 150% 이하", {**ME, "income": "JA0202"})["verdict"], "해당")
        self.assertEqual(self.v("기준 중위소득 60% 이하", {**ME, "income": "JA0202"})["verdict"], "확인 필요")
        self.assertEqual(self.v("기준 중위소득 50% 이하", {**ME, "income": "JA0204"})["verdict"], "해당 안 됨")

    def test_extra_answers(self):
        self.assertEqual(self.v("무주택 청년")["missing"], ["주거 형태"])
        self.assertEqual(self.v("무주택 청년", {**ME, "extra": {"housing": "monthly"}})["verdict"], "해당")
        self.assertEqual(self.v("무주택 청년", {**ME, "extra": {"housing": "own"}})["verdict"], "해당 안 됨")

    def test_assistance_inferred_from_income(self):
        self.assertEqual(self.v("기초생활수급자")["missing"], ["수급·차상위"])
        self.assertEqual(self.v("기초생활수급자", {**ME, "income": "JA0204"})["verdict"], "해당 안 됨")

    def test_open_and_preferential(self):
        self.assertEqual(J.judge(ME, [{"text": "모든 시민", "mode": "any", "open": True, "preferential": False, "conds": []}])["verdict"],
                         J.rules()["settings"]["open_only"])
        self.assertEqual(J.judge(ME, [])["verdict"], J.rules()["settings"]["no_conditions"])
        r = J.judge(ME, line("만 19세~39세 청년") + line("장애인 우선 선정"))
        self.assertEqual(r["verdict"], "해당")
        self.assertEqual(r["perks"], ["장애인 우선 선정"])

    def test_other_text_left(self):
        r = J.judge(ME, line("만 19세~39세 청년") + line("사업 참여 의지가 있는 사람"))
        self.assertEqual(r["verdict"], J.rules()["settings"]["only_other_left"])

    def test_other_in_line(self):
        farm = {"text": "농가 및 교육 희망자", "mode": "any", "open": False, "preferential": False, "other": True,
                "conds": [{"type": "group", "value": "farmer"}]}
        r = J.judge(ME, [farm])
        self.assertEqual((r["verdict"], r["missing"]), ("확인 필요", []))
        self.assertEqual(J.judge(ME, [{**farm, "other": False}])["verdict"], "해당 안 됨")
        youth = {"text": "청년이면서 참여 의지가 있는 자", "mode": "all", "open": False, "preferential": False, "other": True,
                 "conds": [{"type": "age", "min": 19, "max": 39}]}
        self.assertEqual(J.judge(ME, [youth])["verdict"], J.rules()["settings"]["only_other_left"])

    def test_region(self):
        self.assertEqual(self.v("광진구에 거주하는 주민")["verdict"], "해당")
        self.assertEqual(self.v("강릉시에 거주하는 주민")["verdict"], "해당 안 됨")


if __name__ == "__main__":
    unittest.main()
