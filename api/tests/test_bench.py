"""bench.py 의 기준 비교(compare) 테스트. AI·데이터 없이 돈다."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "api" / "scripts"))
import bench  # noqa: E402
from api.app.selectors import NO_RESULT  # noqa: E402


def run(**verdicts):
    return {"verdicts": {sid: [v, NO_RESULT if v == "-" else "이유"] for sid, v in verdicts.items()}}


class CompareTest(unittest.TestCase):
    def test_same(self):
        d = bench.compare(run(a="해당", b="해당 안 됨"), run(a="해당", b="해당 안 됨"))
        self.assertEqual((d["agree"], d["missed"], d["gained"], d["no_result"]), (100.0, [], [], 0))

    def test_missed_and_gained(self):
        d = bench.compare(run(a="해당 안 됨", b="아마 해당", c="확인 필요"),
                          run(a="해당", b="해당 안 됨", c="확인 필요"))
        self.assertEqual(d["missed"], ["a"])
        self.assertEqual(d["gained"], ["b"])
        self.assertAlmostEqual(d["agree"], 33.3)

    def test_no_result_left_out(self):
        # 지금 실패한 묶음(a) · 기준에서 AI 가 빠뜨린 것(b) 은 판정이 아니라서 비교에서 뺀다
        now = run(a="해당", b="해당", c="해당")
        now["verdicts"]["a"] = ["확인 필요", NO_RESULT]
        base = run(a="해당", b="해당", c="해당")
        base["verdicts"]["b"] = ["확인 필요", NO_RESULT]
        d = bench.compare(now, base)
        self.assertEqual((d["common"], d["agree"], d["no_result"]), (1, 100.0, 2))

    def test_filter_changed(self):
        d = bench.compare(run(a="해당", n="해당"), run(a="해당", o="해당"))
        self.assertEqual((d["common"], d["only_now"], d["only_base"]), (1, 1, 1))


if __name__ == "__main__":
    unittest.main()
