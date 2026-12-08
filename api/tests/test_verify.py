"""뽑은 조건 코드 검토(verify) 테스트. AI · 데이터 없이 돈다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import verify  # noqa: E402

SERVICE = {"지원대상": "서울시 거주 만 19세 ~ 34세 미취업 청년", "선정기준": "기준 중위소득 150% 이하, 2년 이상 거주"}


def line(text, *conds, preferential=False, open_=False):
    return {"text": text, "reason": "", "mode": "all", "preferential": preferential, "open": open_, "conds": list(conds)}


def kinds(lines, codes=None, dropped=()):
    return [i["kind"] for i in verify.check(SERVICE, codes or {}, lines, list(dropped))]


class LineTest(unittest.TestCase):
    def test_quote_must_be_in_source(self):
        self.assertEqual(kinds([line("만 19세~34세", {"type": "age", "min": 19, "max": 34})]), [])   # 띄어쓰기 차이는 봐줌
        self.assertEqual(kinds([line("만 19~39세 청년", {"type": "age", "min": 19, "max": 39})]), ["근거 없음"])

    def test_numbers(self):
        self.assertEqual(kinds([line("만 19세 ~ 34세", {"type": "age", "min": 19, "max": 39})]), ["숫자 다름"])
        self.assertEqual(kinds([line("기준 중위소득 150% 이하", {"type": "income", "max": 150})]), [])
        self.assertEqual(kinds([line("기준 중위소득 150% 이하", {"type": "income", "max": 100})]), ["숫자 다름"])
        self.assertEqual(kinds([line("2년 이상 거주", {"type": "residence", "min_months": 24})]), [])   # 년 → 개월

    def test_unconverted_and_dropped(self):
        self.assertEqual(kinds([line("미취업")], dropped=["job 에 없는 값: unemployed"]), ["버린 값", "못 바꾼 줄"])
        self.assertEqual(kinds([line("미취업", preferential=True)]), [])


class CodeTest(unittest.TestCase):
    AGE = line("만 19세 ~ 34세", {"type": "age", "min": 19, "max": 34})

    def test_age_code(self):
        self.assertEqual(kinds([self.AGE], {"JA0110": 19, "JA0111": 34}), [])
        self.assertEqual(kinds([self.AGE], {"JA0110": 19, "JA0111": 39}), ["코드와 다름"])
        self.assertEqual(kinds([line("미취업", open_=True)], {"JA0110": 19, "JA0111": 34}), ["코드와 다름"])   # 나이를 못 뽑음
        self.assertEqual(kinds([line("미취업", open_=True)], {"JA0110": 0, "JA0111": 120}), [])               # 제한 없음

    def test_income_code(self):
        income = line("기준 중위소득 150% 이하", {"type": "income", "max": 150})
        codes = {"JA0201": "Y", "JA0202": "Y", "JA0203": "Y", "JA0204": "Y"}
        self.assertEqual(kinds([income], codes), [])
        self.assertEqual(kinds([self.AGE], codes), ["코드와 다름"])                                      # 소득을 못 뽑음
        self.assertEqual(kinds([self.AGE], {**codes, "JA0205": "Y"}), [])                                # 모든 구간 = 제한 없음

    def test_target_code(self):
        disabled = line("미취업", {"type": "disability", "value": "disabled"})
        self.assertEqual(kinds([disabled], {"JA0328": "Y"}), [])
        self.assertEqual(kinds([self.AGE], {"JA0328": "Y"}), ["코드와 다름"])
        self.assertEqual(kinds([self.AGE], {"JA0328": "Y", "JA0322": "Y"}), [])                          # 해당사항없음
        self.assertTrue(verify.code_open({"JA0328": "Y", "JA0322": "Y"}))
        self.assertFalse(verify.code_open({"JA0328": "Y"}))


if __name__ == "__main__":
    unittest.main()
