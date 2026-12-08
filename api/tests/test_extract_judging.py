"""LLM 뽑기 + 룰 판정(ExtractJudging)과 저장소 테스트. ai.extract 를 가짜로 바꾸고 저장소는 임시 파일이라 AI · 데이터 없이 돈다."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import ai, cache, extract, selectors, store  # noqa: E402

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


class ExtractJudgingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        services = [_service(i) for i in range(12)] + [_service(20, "같은 글"), _service(21, "같은 글")]
        self.patches = [mock.patch.object(cache, "PATH", Path(self.tmp.name) / "c.db"),
                        mock.patch.object(store, "services", services),
                        mock.patch.object(store, "conditions", {s["서비스ID"]: {"JA0110": 0, "JA0111": 120} for s in services})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def run_job(self, fake, **kw):
        with mock.patch.object(ai, "extract", fake):
            job = selectors.ExtractJudging(PROFILE, **kw)
            asyncio.run(job.run())
        return job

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

    def test_omitted_retry_then_fallback(self):
        fake = Calls(drop={"S003"})
        job = self.run_job(fake)
        self.assertEqual(job.retries, 1)
        self.assertEqual(job.omitted, 1)
        self.assertEqual(job.fallback, 1)                        # 끝내 못 받은 건 정규식 뽑기로
        self.assertEqual(len(job.verdicts), 14)
        self.assertNotIn("S003", [r for r in cache.get_many({cache.key(_service(3), job.version)})])

    def test_all_failed(self):
        job = self.run_job(Calls(fail=True))
        self.assertEqual(job.status, "failed")
        self.assertEqual(len(job.verdicts), 14)                  # 그래도 정규식으로 판정은 채움
        self.assertIn("실패", job.view()["error"])
        self.assertEqual(cache.stats()["saved"], 0)


class PlacesTest(unittest.TestCase):
    def test_normalize_places(self):
        self.assertEqual(extract.normalize_places(["online", "nope", "online"]), ["online"])
        self.assertEqual(extract.normalize_places([]), ["other"])

    def test_find_places(self):
        s = {"신청방법": "방문신청||온라인신청", "접수기관": "주민센터", "소관기관명": "서울특별시 광진구"}
        self.assertEqual(extract.find_places(s), ["community_center", "online"])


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

    def test_schema_matches_rules(self):
        import json
        schema = json.loads(ai._extract_schema())
        cond = schema["properties"]["services"]["items"]["properties"]["lines"]["items"]["properties"]["conds"]["items"]
        fields = {f for c in extract.rules()["conditions"].values() for f in c["fields"]}
        self.assertTrue(fields <= set(cond["properties"]))


if __name__ == "__main__":
    unittest.main()
