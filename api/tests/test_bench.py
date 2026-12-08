"""bench.py 의 기준 비교(compare) 테스트. AI·데이터 없이 돈다."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "api" / "scripts"))
import bench  # noqa: E402


def run(**verdicts):
    return {"verdicts": {sid: [v, "이유"] for sid, v in verdicts.items()}}


class CompareTest(unittest.TestCase):
    def test_same(self):
        d = bench.compare(run(a="해당", b="해당 안 됨"), run(a="해당", b="해당 안 됨"))
        self.assertEqual((d["agree"], d["missed"], d["gained"]), (100.0, [], []))

    def test_missed_and_gained(self):
        d = bench.compare(run(a="해당 안 됨", b="아마 해당", c="확인 필요"),
                          run(a="해당", b="해당 안 됨", c="확인 필요"))
        self.assertEqual(d["missed"], ["a"])
        self.assertEqual(d["gained"], [])                      # 아마 해당은 화면에 안 보임 → 새로 해당 아님
        self.assertAlmostEqual(d["agree"], 33.3)

    def test_filter_changed(self):
        d = bench.compare(run(a="해당", n="해당"), run(a="해당", o="해당"))
        self.assertEqual((d["common"], d["only_now"], d["only_base"]), (1, 1, 1))


if __name__ == "__main__":
    unittest.main()
