"""보정표(correct.py) 테스트: 시트 한 줄이 판정할 줄로 바뀌는지, 모르는 값이면 멈추는지, 레포의 corrections.csv 가 읽히는지."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import correct  # noqa: E402


class ToRecordTest(unittest.TestCase):
    def test_columns_to_lines(self):
        r = correct.to_record({"받는 사람": "부모님", "나이 최소": "65", "대상": "장애인, 국가보훈", "가구": "한부모·조손",
                               "소득 상한 (중위 %)": "50%", "그 밖의 조건": "국민연금 수급자", "신청할 곳": "주민센터 , 보건소",
                               "메모": "확인 필요"}, 2)
        self.assertEqual((r["for"], r["places"], r["memo"]), (["parent"], ["community_center", "health_center"], "확인 필요"))
        age, any_of, other = r["lines"]
        self.assertEqual((age["mode"], age["conds"]), ("all", [{"type": "age", "min": 65, "max": None}]))
        self.assertEqual(any_of["mode"], "any")
        self.assertEqual(any_of["conds"], [{"type": "disability", "value": "disabled"}, {"type": "group", "value": "veteran"},
                                           {"type": "household", "value": "single_parent"}, {"type": "income", "max": 50}])
        self.assertEqual((other["text"], other["conds"]), ("국민연금 수급자", []))

    def test_empty_row_is_open(self):
        self.assertEqual(correct.to_record({}, 2), {"for": ["self"], "lines": [], "places": [], "memo": "", "checked": False, "drop": False, "keep": False})

    def test_several_recipients(self):
        self.assertEqual(correct.to_record({"받는 사람": "나, 부모님, 나"}, 2)["for"], ["self", "parent"])

    def test_unknown_values_stop(self):
        for bad in ({"받는 사람": "이웃"}, {"받는 사람": "나, 이웃"}, {"대상": "우주인"}, {"나이 최소": "스물"}, {"신청할 곳": "편의점"}):
            with self.assertRaises(correct.BadRow) as e:
                correct.to_record(bad, 7)
            self.assertIn("7번째 줄", str(e.exception))

    def test_every_name_is_judged(self):
        """값 목록의 이름이 모두 judge 가 아는 조건이다 (모름으로 새지 않게)"""
        from api.app import judge
        known = set(judge.PERSON_CODES) | set(judge.HOUSE_CODES) | set(judge.HOUSING)
        self.assertEqual({f"{t}.{v}" for t, v in correct.NAMES.values()} - known, set())


class ReadTest(unittest.TestCase):
    def test_duplicate_checked_ids_stop(self):
        for flag in ("정리함", "뺌", "남김"):
            with self.subTest(flag=flag), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "corrections.csv"
                with path.open("w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.DictWriter(f, ["서비스ID", "정리함", "뺌", "남김"])
                    writer.writeheader()
                    writer.writerows([{"서비스ID": "S001"},
                                      {"서비스ID": "S001", "정리함": "TRUE"},
                                      {"서비스ID": "S001", flag: "TRUE"}])
                with self.assertRaises(correct.BadRow) as error:
                    correct.read(path)
                for text in ("3번째 줄", "4번째 줄", "S001"):
                    self.assertIn(text, str(error.exception))

    def test_checked_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corrections.csv"
            path.write_text("서비스ID,정리함,뺌,남김\nS000,FALSE,FALSE,FALSE\nS001,TRUE,,\nS002,FALSE,,TRUE\nS003,FALSE,TRUE,\n",
                            encoding="utf-8-sig")
            records = correct.read(path)
        self.assertEqual(set(records), {"S001", "S002", "S003"})
        self.assertTrue(records["S001"]["checked"])
        self.assertFalse(records["S002"]["checked"])
        self.assertFalse(records["S003"]["checked"])


class RepoTableTest(unittest.TestCase):
    def test_repo_csv_reads(self):
        """레포의 api/app/rules/corrections.csv 가 오류 없이 읽힌다 (시트를 새로 내려받은 뒤 확인용)"""
        self.assertIsInstance(correct.read(correct.PATH), dict)


if __name__ == "__main__":
    unittest.main()
