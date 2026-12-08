"""AI 판단(Judging)과 거르기 테스트. ai.judge 를 가짜로 바꿔서 AI·데이터 없이 돈다.

실행: python3 -m unittest discover -s tests   (프로젝트 폴더에서)
"""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import ai, selectors, store  # noqa: E402

PROFILE = {"district": "광진구", "age": 27, "sex": "M", "income": None, "codes": ["JA0404"]}


def _service(i, org="서울특별시 광진구", kind="시군구"):
    return {"서비스ID": f"S{i:03d}", "서비스명": f"서비스 {i}", "소관기관명": org, "소관기관유형": kind,
            "사용자구분": "개인", "조회수": 100 - i, "지원대상": "누구나", "선정기준": "", "지원내용": ""}


def _fake_judge(verdict="해당", fail_ids=(), extra_id=None):
    """묶음마다 verdict 를 돌려주는 가짜 ai.judge. fail_ids 가 묶음에 있으면 실패"""
    async def judge(text, services, *, model=None, effort=None):
        ids = [s["id"] for s in services]
        if set(ids) & set(fail_ids):
            raise RuntimeError("You've hit your 5-hour limit")
        results = [{"id": i, "verdict": verdict, "reason": "이유"} for i in ids]
        if extra_id:
            results.append({"id": extra_id, "verdict": "해당", "reason": "묶음에 없는 id"})
        return {"results": results, "cost_usd": 0.001, "tokens_in": 100, "tokens_out": 50}
    return judge


class Base(unittest.TestCase):
    def setUp(self):
        services = [_service(i) for i in range(30)]
        self.patches = [
            mock.patch.object(store, "services", services),
            mock.patch.object(store, "conditions", {s["서비스ID"]: {"JA0110": 0, "JA0111": 120} for s in services}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()


class SplitTest(unittest.TestCase):
    def test_first_chunk_small(self):
        sizes = [len(c) for c in selectors._split(list(range(47)), 5, 20)]
        self.assertEqual(sizes, [5, 20, 20, 2])

    def test_empty(self):
        self.assertEqual(selectors._split([], 5, 20), [])

    def test_no_first(self):
        self.assertEqual([len(c) for c in selectors._split(list(range(25)), 0, 20)], [20, 5])


class JudgingTest(Base):
    def test_all_done(self):
        with mock.patch.object(ai, "judge", _fake_judge()):
            job = selectors.Judging(PROFILE, first=5, size=20)
            self.assertEqual(job.view()["status"], "running")
            self.assertEqual(job.view()["judged"], 0)
            asyncio.run(job.run())
        v = job.view()
        self.assertEqual((v["status"], v["searched"], v["judged"], v["llm_calls"]), ("done", 30, 30, 3))
        self.assertEqual(v["counts"]["해당"], 30)
        self.assertIsNotNone(v["first_seconds"])
        self.assertAlmostEqual(v["cost_usd"], 0.003)

    def test_not_eligible_hidden(self):
        with mock.patch.object(ai, "judge", _fake_judge("해당 안 됨")):
            job = selectors.Judging(PROFILE)
            asyncio.run(job.run())
        v = job.view()
        self.assertEqual(v["items"], [])
        self.assertEqual(v["counts"]["해당 안 됨"], 30)

    def test_failed_chunk_is_check_needed(self):
        with mock.patch.object(ai, "judge", _fake_judge(fail_ids=["S000"])):   # 첫 묶음만 실패
            job = selectors.Judging(PROFILE, first=5, size=20)
            asyncio.run(job.run())
        v = job.view()
        self.assertEqual(v["status"], "done")
        self.assertEqual(v["failed_calls"], 1)
        self.assertEqual(v["counts"]["확인 필요"], 5)
        self.assertEqual(job.errors, ["You've hit your 5-hour limit"])

    def test_all_failed(self):
        with mock.patch.object(ai, "judge", _fake_judge(fail_ids=[f"S{i:03d}" for i in range(30)])):
            job = selectors.Judging(PROFILE)
            asyncio.run(job.run())
        v = job.view()
        self.assertEqual(v["status"], "failed")
        self.assertIn("5-hour limit", v["error"])

    def test_stray_id_dropped(self):
        with mock.patch.object(ai, "judge", _fake_judge(extra_id="NOT-IN-CHUNK")):
            job = selectors.Judging(PROFILE)
            asyncio.run(job.run())
        self.assertNotIn("NOT-IN-CHUNK", job.verdicts)
        self.assertEqual(job.view()["judged"], 30)

    def test_bad_profile(self):
        with self.assertRaises(selectors.BadProfile):
            selectors.Judging({**PROFILE, "codes": ["XX9999"]})


class OmitTest(Base):
    """AI 가 호출은 성공했는데 답에서 서비스를 빠뜨린 경우"""

    def _omitting(self, retry_ok=True):
        calls = []

        async def judge(text, services, *, model=None, effort=None):
            calls.append(len(services))
            ids = [s["id"] for s in services]
            if len(calls) > 1 and len(ids) > 2 or (len(ids) <= 2 and not retry_ok):
                ids = ids if len(ids) > 2 else []          # 다시 묻기에도 답 안 함
            elif len(ids) > 2:
                ids = ids[:-2]                             # 처음엔 마지막 2개를 빠뜨림
            return {"results": [{"id": i, "verdict": "해당", "reason": "이유"} for i in ids],
                    "cost_usd": 0.001, "tokens_in": 1, "tokens_out": 1}
        return judge, calls

    def test_retry_fills_missing(self):
        judge, calls = self._omitting()
        with mock.patch.object(ai, "judge", judge):
            job = selectors.Judging(PROFILE, first=0, size=30, parallel=1)
            asyncio.run(job.run())
        v = job.view()
        self.assertEqual(calls, [30, 2])
        self.assertEqual((v["retries"], v["omitted"], v["counts"]["해당"]), (1, 0, 30))

    def test_retry_still_missing(self):
        judge, calls = self._omitting(retry_ok=False)
        with mock.patch.object(ai, "judge", judge):
            job = selectors.Judging(PROFILE, first=0, size=30, parallel=1)
            asyncio.run(job.run())
        v = job.view()
        self.assertEqual((v["retries"], v["omitted"], v["counts"]["확인 필요"]), (1, 2, 2))
        self.assertEqual(v["failed_calls"], 0)
        self.assertEqual(sum(1 for x in job.verdicts.values() if x["reason"] == selectors.NO_RESULT), 2)


def _judge_by(table):
    """서비스 번호(S000) → (판정, missing) 표대로 답하는 가짜 ai.judge. 받은 서비스 id 를 calls 에 남김"""
    calls = []

    async def judge(text, services, *, model=None, effort=None):
        calls.append((text, [s["id"] for s in services]))
        return {"results": [{"id": s["id"], "verdict": table[s["id"]][0], "reason": "이유", "missing": table[s["id"]][1]}
                            for s in services], "cost_usd": 0, "tokens_in": 0, "tokens_out": 0}
    return judge, calls


class QuestionTest(Base):
    """추가 질문: 많이 빠진 정보를 묻고, 답하면 불확실한 것만 다시 판단"""

    def setUp(self):
        super().setUp()
        self.table = {}
        for i in range(30):
            sid = f"S{i:03d}"
            if i < 10:
                self.table[sid] = ("해당", [])
            elif i < 15:
                self.table[sid] = ("해당 안 됨", ["소득"])              # 해당 안 됨의 missing 은 버림
            elif i < 25:
                self.table[sid] = ("확인 필요", ["소득", "주거 형태"])
            else:
                self.table[sid] = ("아마 해당", ["거주 기간", "그 밖에"])

    def test_questions_by_count(self):
        judge, _ = _judge_by(self.table)
        with mock.patch.object(ai, "judge", judge):
            job = selectors.Judging(PROFILE)
            self.assertEqual(job.view()["questions"], [])          # 판단 중에는 묻지 않음
            asyncio.run(job.run())
        q = job.view()["questions"]
        self.assertEqual([(x["key"], x["count"]) for x in q], [("income", 10), ("housing", 10), ("residence", 5)])
        self.assertEqual(job.verdicts["S010"]["missing"], [])

    def test_answered_not_asked_again(self):
        judge, _ = _judge_by(self.table)
        with mock.patch.object(ai, "judge", judge):
            job = selectors.Judging({**PROFILE, "income": "JA0203", "extra": {"housing": "monthly"}})
            asyncio.run(job.run())
        self.assertEqual([x["key"] for x in job.view()["questions"]], ["residence"])

    def test_refine_only_unsure(self):
        judge, calls = _judge_by(self.table)
        with mock.patch.object(ai, "judge", judge):
            base = selectors.Judging(PROFILE)
            asyncio.run(base.run())
            calls.clear()
            self.table.update({f"S{i:03d}": ("해당", []) for i in range(15, 30)})   # 답을 받으니 해당으로
            job = selectors.Judging({**PROFILE, "extra": {"housing": "monthly"}}, base=base)
            asyncio.run(job.run())
        asked = [sid for _, ids in calls for sid in ids]
        self.assertEqual(sorted(asked), [f"S{i:03d}" for i in range(15, 30)])
        self.assertIn("주거 형태: 월세", calls[0][0])
        v = job.view()
        self.assertEqual((v["rechecked"], v["counts"]["해당"], v["counts"]["해당 안 됨"]), (15, 25, 5))
        self.assertEqual(v["questions"], [])

    def test_few_not_asked(self):
        self.table.update({f"S{i:03d}": ("확인 필요", ["재산"]) for i in range(25, 29)})   # 재산은 4개뿐
        judge, _ = _judge_by(self.table)
        with mock.patch.object(ai, "judge", judge):
            job = selectors.Judging(PROFILE)
            asyncio.run(job.run())
        self.assertNotIn("assets", [x["key"] for x in job.view()["questions"]])

    def test_bad_extra(self):
        for extra in ({"housing": "castle"}, {"nope": "x"}, {"income": "JA0201"}):
            with self.assertRaises(selectors.BadProfile):
                selectors.Judging({**PROFILE, "extra": extra})


class RegionTest(unittest.TestCase):
    def test_other_district_agency_excluded(self):
        s = _service(1, org="서울특별시노원구시설관리공단", kind="지방공기업")
        self.assertFalse(selectors._region_ok(s, "광진구"))

    def test_own_district_and_national(self):
        self.assertTrue(selectors._region_ok(_service(1), "광진구"))
        self.assertTrue(selectors._region_ok(_service(1, org="보건복지부", kind="중앙행정기관"), "광진구"))
        self.assertFalse(selectors._region_ok(_service(1, org="서울특별시 송파구"), "광진구"))


class BenchCasesTest(unittest.TestCase):
    def test_cases_are_valid_profiles(self):
        import json
        from api.app.main import Profile
        cases = json.loads((Path(__file__).resolve().parents[2] / "bench" / "cases.json").read_text())
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        for c in cases:
            p = Profile(**c["profile"]).model_dump()
            selectors._check(p)


if __name__ == "__main__":
    unittest.main()
