"""판정 작업(jobs) · 저장소 · LLM 결과 다듬기 테스트. ai.extract 를 가짜로 바꾸고 저장소는 임시 파일이라 AI · 데이터 없이 돈다."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import ai, cache, extract, jobs, options, store  # noqa: E402

PROFILE = {"district": "광진구", "age": 27, "sex": "M", "income": None, "codes": ["JA0404"]}
YOUTH = [{"text": "만 19~39세", "mode": "any", "preferential": False, "open": False,
          "conds": [{"type": "age", "min": 19, "max": 39}]}]


def _service(i, target=None):
    return {"서비스ID": f"S{i:03d}", "서비스명": f"서비스 {i}", "소관기관명": "서울특별시 광진구", "소관기관유형": "시군구",
            "사용자구분": "개인", "조회수": 100 - i, "지원대상": target or f"글 {i}", "선정기준": "", "지원내용": ""}


class Calls:
    """가짜 ai.extract: 받은 id 를 기록하고 YOUTH 조건을 돌려준다. drop 에 있는 id 는 답에서 뺀다, fail 이면 실패"""

    def __init__(self, drop=(), fail=False):
        self.ids, self.drop, self.fail = [], set(drop), fail

    async def __call__(self, services, *, model=None, effort=None):
        self.ids += [s["id"] for s in services]
        if self.fail:
            raise RuntimeError("You've hit your 5-hour limit")
        return {"results": [{"id": s["id"], "lines": YOUTH, "places": ["community_center", "nope"]}
                            for s in services if s["id"] not in self.drop],
                "cost_usd": 0.001, "tokens_in": 10, "tokens_out": 5}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        services = [_service(i) for i in range(12)] + [_service(20, "같은 글"), _service(21, "같은 글")]
        self.patches = [mock.patch.object(cache, "PATH", Path(self.tmp.name) / "c.db"),
                        mock.patch.object(store, "services", services),
                        mock.patch.object(store, "by_id", {s["서비스ID"]: s for s in services}),
                        mock.patch.object(store, "conditions", {s["서비스ID"]: {"JA0110": 0, "JA0111": 120} for s in services})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def run_job(self, fake, profile=PROFILE, **kw):
        with mock.patch.object(ai, "extract", fake):
            job = jobs.Job(profile, **kw)
            asyncio.run(job.run())
        return job


class JobTest(Base):
    def test_extract_judge_and_reuse(self):
        first = Calls()
        job = self.run_job(first)
        self.assertEqual(len(first.ids), 13)                     # 글이 같은 두 서비스는 한 번만 뽑음
        self.assertEqual(job.view()["counts"]["해당"], 14)
        self.assertEqual(job.cache_hits, 0)
        again = Calls()
        job2 = self.run_job(again)
        self.assertEqual(again.ids, [])                          # 두 번째는 저장된 것만으로
        self.assertEqual((job2.status, job2.cache_hits, job2.view()["counts"]["해당"]), ("done", 14, 14))
        self.assertEqual(job2.view()["items"][0]["places"], ["community_center"])   # 장소도 저장돼 다시 씀

    def test_first_chunk_first(self):
        fake = Calls()
        job = self.run_job(fake, first=2, size=5, parallel=1)
        self.assertEqual([len(c) for c in job.chunks], [2, 5, 5, 1])
        self.assertEqual(fake.ids[:2], ["S000", "S001"])

    def test_refresh_ignores_saved(self):
        self.run_job(Calls())
        again = Calls()
        self.run_job(again, cache_mode="refresh")
        self.assertEqual(len(again.ids), 13)

    def test_version_change_reextracts(self):
        self.run_job(Calls())
        again = Calls()
        with mock.patch.object(ai, "extract_version", lambda: "other"):
            self.run_job(again)
        self.assertEqual(len(again.ids), 13)

    def test_omitted_is_error(self):
        job = self.run_job(Calls(drop={"S003"}))
        self.assertEqual(job.status, "failed")
        self.assertIn("빠졌어요", job.view()["error"])
        self.assertNotIn("S003", job.verdicts)                   # 다시 묻거나 대신 판정하지 않는다
        self.assertEqual(len(job.verdicts), 13)

    def test_failed(self):
        job = self.run_job(Calls(fail=True))
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.verdicts, {})
        self.assertIn("실패", job.view()["error"])
        self.assertEqual(cache.stats()["saved"], 0)

    def test_bad_profile(self):
        for bad in ({"codes": ["XX9999"]}, {"income": "JA9999"},
                    {"extra": {"housing": "castle"}}, {"extra": {"nope": "x"}}, {"extra": {"income": "JA0201"}}):
            with self.assertRaises(options.BadProfile):
                jobs.Job({**PROFILE, **bad})

    def test_trace(self):
        job = self.run_job(Calls())
        t = job.trace("S000")
        self.assertEqual((t["source"], t["lines"], t["steps"][0]["state"]), ("llm", YOUTH, "yes"))
        self.assertIsNone(job.trace("S999"))


class QuestionTest(Base):
    """추가 질문: '아마 해당' · '확인 필요'에서 많이 빠진 정보를 묻는다"""

    def job(self, profile=PROFILE, table=None):
        job = self.run_job(Calls(), profile)
        for sid, (verdict, missing) in (table or {}).items():
            job.verdicts[sid] = {"verdict": verdict, "reason": "", "missing": missing, "perks": []}
        return job

    def table(self):
        t = {f"S{i:03d}": ("확인 필요", ["소득", "주거 형태"]) for i in range(0, 6)}
        t.update({f"S{i:03d}": ("아마 해당", ["거주 기간"]) for i in range(6, 11)})
        t.update({"S011": ("확인 필요", ["재산"])})              # 재산은 1개뿐 → 안 물음
        return t

    def test_questions_by_count(self):
        q = self.job(table=self.table()).view()["questions"]
        self.assertEqual([(x["key"], x["count"]) for x in q], [("income", 6), ("housing", 6), ("residence", 5)])

    def test_answered_not_asked_again(self):
        job = self.job({**PROFILE, "income": "JA0203", "extra": {"housing": "monthly"}}, self.table())
        self.assertEqual([x["key"] for x in job.view()["questions"]], ["residence"])

    def test_recheck(self):
        with mock.patch.object(ai, "extract", Calls()):
            self.assertEqual(jobs.Job(PROFILE, recheck=True).view()["rechecked"], 14)


class SplitTest(unittest.TestCase):
    def test_first_chunk_small(self):
        self.assertEqual([len(c) for c in jobs.split(list(range(47)), 5, 20)], [5, 20, 20, 2])

    def test_empty(self):
        self.assertEqual(jobs.split([], 5, 20), [])

    def test_no_first(self):
        self.assertEqual([len(c) for c in jobs.split(list(range(25)), 0, 20)], [20, 5])


class NormalizeTest(unittest.TestCase):
    def test_drops_unknown(self):
        lines = extract.normalize([{"text": "x", "mode": "all", "conds": [
            {"type": "age", "min": 19, "max": "39"},           # 문자열 숫자는 버림
            {"type": "nope", "value": "a"},
            {"type": "household", "value": "single"},
            {"type": "household", "value": "unknown"},          # words 에 없는 값 → 필드 없음 → 버림
            {"type": "region", "area": "광진구", "min": 3}]}, "garbage"])
        self.assertEqual(lines, [{"text": "x", "mode": "all", "open": False, "preferential": False, "conds": [
            {"type": "age", "min": 19}, {"type": "household", "value": "single"}, {"type": "region", "area": "광진구"}]}])

    def test_normalize_places(self):
        self.assertEqual(extract.normalize_places(["online", "nope", "online"]), ["online"])
        self.assertEqual(extract.normalize_places([]), ["other"])

    def test_schema_matches_rules(self):
        schema = json.loads(ai._extract_schema())
        cond = schema["properties"]["services"]["items"]["properties"]["lines"]["items"]["properties"]["conds"]["items"]
        fields = {f for c in extract.rules()["conditions"].values() for f in c["fields"]}
        self.assertTrue(fields <= set(cond["properties"]))


if __name__ == "__main__":
    unittest.main()
