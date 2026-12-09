"""TOP 고르기(pick) 테스트: LLM 을 부르지 않고, 결과 다듬기 · 프롬프트 · 실패 처리만."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import pick  # noqa: E402

ITEMS = [{"id": f"S{i}", "name": f"서비스 {i}", "org": "광진구", "content": "월  10만 원\n지원"} for i in range(3)]


class KeepTest(unittest.TestCase):
    def test_only_known_ids_once_in_order(self):
        picks = [{"id": "S2", "why": " 월세 부담 "}, {"id": "없는것", "why": "x"}, {"id": "S2", "why": "중복"}, {"id": "S0"}]
        self.assertEqual(pick.keep(picks, ITEMS), [{"id": "S2", "why": "월세 부담"}, {"id": "S0", "why": ""}])

    def test_cut_to_top(self):
        many = [{"id": f"S{i}"} for i in range(50)]
        self.assertEqual(len(pick.keep(many, many)), pick.TOP)

    def test_prompt_has_situation_and_rows(self):
        p = pick.prompt("나 · 만 27세", ITEMS)
        self.assertIn("나 · 만 27세", p)
        self.assertIn("S1 | 서비스 1 | 광진구 | 월 10만 원 지원", p)

    def test_no_items_no_call(self):
        with mock.patch.object(asyncio, "create_subprocess_exec") as run:
            self.assertEqual(asyncio.run(pick.top("x", [])), [])
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
