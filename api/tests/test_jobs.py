"""서비스 정리(prepare) · 저장소(cache) · 판정 작업(jobs) · LLM 결과 다듬기 테스트.
ai.extract 를 가짜로 바꾸고 저장소는 임시 파일이라 AI · 데이터 없이 돈다."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "api" / "scripts"))
from api.app import ai, cache, jobs, options, store  # noqa: E402
import prepare  # noqa: E402

PROFILE = {"region": "3040000", "targets": ["self"], "me": {"age": 27, "sex": "M", "codes": []},
           "spouse": False, "kids": "none", "income": None, "housing": "own", "codes": []}
YOUTH = [{"text": "만 19~39세", "reason": "나이 범위", "mode": "any", "preferential": False, "open": False,
          "conds": [{"type": "age", "min": 19, "max": 39}]}]


def _service(i, target=None):
    return {"서비스ID": f"S{i:03d}", "서비스명": f"서비스 {i}", "소관기관명": "서울특별시 광진구", "소관기관유형": "시군구",
            "소관기관코드": "3040000", "사용자구분": "개인", "조회수": 100 - i,
            "지원대상": target or f"글 {i} 만 19~39세", "선정기준": "", "지원내용": ""}


class Calls:
    """가짜 ai.extract: 받은 id 를 기록하고 lines(기본 YOUTH) 를 돌려준다. drop 에 있는 id 는 답에서 뺀다, fail 이면 실패"""

    def __init__(self, drop=(), fail=False, for_=None, lines=None):
        self.ids, self.drop, self.fail, self.for_, self.lines = [], set(drop), fail, for_, lines or YOUTH

    async def __call__(self, services, *, model=None, effort=None):
        self.ids += [s["id"] for s in services]
        if self.fail:
            raise RuntimeError("You've hit your 5-hour limit")
        return {"results": [{"id": s["id"], "for": self.for_, "lines": self.lines, "places": ["community_center", "nope"]}
                            for s in services if s["id"] not in self.drop],
                "cost_usd": 0.001, "tokens_in": 10, "tokens_out": 5}


class Base(unittest.TestCase):
    """서비스 14개 (S020 · S021 은 글이 같음), 저장소는 임시 파일"""

    def setUp(self):
        self.services = [_service(i) for i in range(12)] + [_service(20, "같은 글"), _service(21, "같은 글")]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.patches = [mock.patch.object(cache, "PATH", Path(tmp.name) / "extracted.jsonl"),
                        mock.patch.object(store, "by_id", {s["서비스ID"]: s for s in self.services}),
                        mock.patch.object(store, "conditions", {s["서비스ID"]: {"JA0110": 0, "JA0111": 120} for s in self.services}),
                        mock.patch.object(store, "load_all", mock.AsyncMock(return_value=self.services))]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        cache.clear()

    def prepare(self, fake=None, count=100, **kw):
        """가짜 LLM 으로 정리를 돌리고 (종료 코드, 가짜) 를 돌려준다"""
        fake = fake or Calls()
        with mock.patch.object(ai, "extract", fake), mock.patch("builtins.print"):
            code = asyncio.run(prepare.prepare(count, kw.get("chunk", 5), kw.get("parallel", 1), None, None))
        return code, fake

    def job(self, profile=PROFILE):
        return jobs.Job(profile, self.services)


class PrepareTest(Base):
    def test_front_first_and_same_text_once(self):
        code, fake = self.prepare(count=3)
        self.assertEqual((code, fake.ids), (0, ["S000", "S001", "S002"]))       # 조회수 많은 것부터
        code, fake = self.prepare()
        self.assertEqual(len(fake.ids), 10)                                    # 남은 것만, 같은 글 둘은 한 번
        code, fake = self.prepare()
        self.assertEqual(fake.ids, [])
        self.assertEqual(cache.stats()["saved"], 13)

    def test_record_has_reason_and_review(self):
        self.prepare(Calls(lines=[{"text": "만 20~29세", "reason": "청년", "mode": "any", "preferential": False,
                                   "open": False, "conds": [{"type": "age", "min": 20, "max": 29, "value": "bad"}]}]), count=1)
        rec = cache.records()[0]
        self.assertEqual(rec["data"]["lines"][0]["reason"], "청년")
        self.assertEqual(rec["data"]["places"], ["community_center"])
        kinds = {i["kind"] for i in rec["issues"]}
        self.assertEqual(kinds, {"버린 값", "근거 없음"})                      # 원문은 '만 19~39세'

    def test_omitted_stops(self):
        code, _ = self.prepare(Calls(drop={"S003"}))
        self.assertEqual(code, 1)
        self.assertEqual(cache.stats()["saved"], 4)                            # 다시 묻지 않고 멈춤, 받은 것은 남음

    def test_failed_stops(self):
        code, _ = self.prepare(Calls(fail=True))
        self.assertEqual((code, cache.stats()["saved"]), (1, 0))

    def test_version_change_starts_over(self):
        self.prepare()
        with mock.patch.object(ai, "extract_version", lambda: "other"):
            _, fake = self.prepare()
            self.assertEqual(len(fake.ids), 13)
            self.assertEqual(self.job().view()["pending"], 0)

    def test_file_survives_restart(self):
        self.prepare(count=2)
        cache._saved.clear()                                                  # api 를 다시 켠 것처럼
        cache._seen = None
        self.assertEqual(cache.stats()["saved"], 2)


class JobTest(Base):
    def test_judges_prepared_only(self):
        self.prepare(count=3)
        v = self.job().view()
        self.assertEqual((v["searched"], v["judged"], v["pending"], v["counts"]["해당"]), (14, 3, 11, 3))
        self.assertEqual(v["items"][0]["places"], ["community_center"])
        self.prepare()
        v = self.job().view()
        self.assertEqual((v["judged"], v["pending"]), (14, 0))                # 같은 글 서비스도 같이 판정

    def test_bad_profile(self):
        for bad in ({"codes": ["XX9999"]}, {"income": "JA9999"}, {"targets": ["parent"]},
                    {"housing": "castle"}, {"kids": "seven"}, {"targets": ["self", "child"], "children": [{"age": 3}]}):
            with self.assertRaises(options.BadProfile):
                jobs.Job({**PROFILE, **bad}, self.services)

    def test_trace(self):
        self.prepare()
        t = self.job().trace("S000")
        self.assertEqual((t["lines"][0]["reason"], t["steps"][0]["state"], t["steps"][0]["reason"]), ("나이 범위", "yes", "나이 범위"))
        self.assertEqual(t["issues"], [])
        self.assertIsNone(self.job().trace("S999"))


class ShownTest(Base):
    def test_only_yes_shown(self):
        """화면(items)에는 '해당'만. 해당 안 됨은 counts 에만"""
        over_30 = [{"text": "만 30세 이상", "reason": "", "mode": "any", "preferential": False, "open": False,
                    "conds": [{"type": "age", "min": 30}]}]
        self.prepare(Calls(lines=over_30))
        v = self.job().view()
        self.assertEqual((v["items"], v["counts"]), ([], {"해당": 0, "해당 안 됨": 14}))

    def test_unknown_shown_with_depends(self):
        """소득을 안 넣으면 소득 조건은 거르지 않고 보이되 depends · 소득 필터 값이 붙는다"""
        income = [{"text": "중위소득 60% 이하", "reason": "", "mode": "any", "preferential": False, "open": False,
                   "conds": [{"type": "income", "max": 60}]}]
        self.prepare(Calls(lines=income))
        v = self.job().view()
        self.assertEqual((len(v["items"]), v["depends"]), (14, {"income": 14}))
        self.assertEqual((v["items"][0]["depends"], v["items"][0]["income_fits"]), (["income"], ["JA0201", "JA0202"]))


class PeopleJobTest(Base):
    UNDER_7 = [{"text": "만 7세 미만 아동", "reason": "", "mode": "any", "preferential": False, "open": False,
                "conds": [{"type": "age", "max": 6}]}]

    def test_child_service_judged_for_matching_child(self):
        self.prepare(Calls(for_="child", lines=self.UNDER_7))
        family = {**PROFILE, "targets": ["child"], "children": [{"age": 9}, {"age": 4}], "spouse": True}
        job = self.job(family)
        v = job.verdicts["S000"]
        self.assertEqual((v["verdict"], v["person"]), ("해당", "둘째 · 만 4세"))
        self.assertEqual(job.trace("S000")["steps"][0]["state"], "yes")
        self.assertEqual(job.view()["people"], ["첫째 · 만 9세", "둘째 · 만 4세"])

    def test_child_service_without_child_chosen(self):
        self.prepare(Calls(for_="child", lines=self.UNDER_7))
        v = self.job().view()                                                 # 나만 고름 → 자녀 대상은 안 보임
        self.assertEqual((v["items"], v["other_target"]), ([], 14))
        self.assertEqual(v["people"], ["나 · 만 27세"])

    def test_household_service_goes_to_me(self):
        self.prepare(Calls(for_="household"))
        self.assertEqual({i["person"] for i in self.job().view()["items"]}, {"나 · 만 27세"})
        only_child = {**PROFILE, "targets": ["child"], "me": None, "children": [{"age": 3}]}
        self.assertEqual(self.job(only_child).view()["other_target"], 14)


class NormalizeTest(unittest.TestCase):
    def test_drops_unknown_and_records(self):
        dropped = []
        lines = ai.normalize([{"text": "x", "reason": "이유", "mode": "all", "conds": [
            {"type": "age", "min": 19, "max": "39"},           # 문자열 숫자는 버림
            {"type": "nope", "value": "a"},
            {"type": "household", "value": "single"},
            {"type": "household", "value": "unknown"},          # words 에 없는 값 → 필드 없음 → 버림
            {"type": "region", "area": "광진구", "min": 3}]}, "garbage"], dropped)
        self.assertEqual(lines, [{"text": "x", "reason": "이유", "mode": "all", "open": False, "preferential": False, "conds": [
            {"type": "age", "min": 19}, {"type": "household", "value": "single"}, {"type": "region", "area": "광진구"}]}])
        self.assertEqual(len(dropped), 4)                     # 없는 종류 · 없는 값 · 값 없는 조건 · 줄 모양 아님

    def test_normalize_places(self):
        self.assertEqual(ai.normalize_places(["online", "nope", "online"]), ["online"])
        self.assertEqual(ai.normalize_places([]), ["other"])

    def test_schema_matches_rules(self):
        schema = json.loads(ai._extract_schema())
        line = schema["properties"]["services"]["items"]["properties"]["lines"]["items"]
        fields = {f for c in ai.rules()["conditions"].values() for f in c["fields"]}
        self.assertTrue(fields <= set(line["properties"]["conds"]["items"]["properties"]))
        self.assertIn("reason", line["required"])


if __name__ == "__main__":
    unittest.main()
