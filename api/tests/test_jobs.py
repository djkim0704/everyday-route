"""판정 작업(jobs) 테스트: 1차를 통과한 서비스를 보정표(임시 CSV)로 다시 거른다. AI · 데이터 없이 돈다."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api.app import correct, jobs, options, search, store  # noqa: E402

PROFILE = {"region": "3040000", "targets": ["self"], "me": {"age": 27, "sex": "M", "codes": []},
           "spouse": False, "kids": "none", "income": None, "housing": "own", "codes": []}
HEAD = ["서비스ID", "서비스명", "받는 사람", "나이 최소", "나이 최대", "대상", "가구", "소득 상한 (중위 %)",
        "그 밖의 조건", "신청할 곳", "정리함", "뺌", "남김", "메모"]


def _service(i):
    return {"서비스ID": f"S{i:03d}", "서비스명": f"서비스 {i}", "소관기관명": "서울특별시 광진구", "소관기관유형": "시군구",
            "소관기관코드": "3040000", "사용자구분": "개인", "지원유형": "현금", "조회수": 100 - i,
            "지원대상": f"글 {i}", "선정기준": "", "지원내용": ""}


def row(sid, checked=True, **cols):
    """보정표 한 줄. cols 는 칸 이름 대신 짧은 이름: who · lo · hi · target · house · income · other · places"""
    names = {"who": "받는 사람", "lo": "나이 최소", "hi": "나이 최대", "target": "대상", "house": "가구",
             "income": "소득 상한 (중위 %)", "other": "그 밖의 조건", "places": "신청할 곳", "drop": "뺌", "keep": "남김"}
    out = {h: "" for h in HEAD}
    out.update({"서비스ID": sid, "정리함": "TRUE" if checked else "FALSE"})
    out.update({names[k]: str(v) for k, v in cols.items()})
    return out


class Base(unittest.TestCase):
    """서비스 6개, 보정표는 임시 CSV"""

    def setUp(self):
        self.services = [_service(i) for i in range(6)]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name) / "corrections.csv"
        for p in (mock.patch.object(correct, "PATH", self.csv),
                  mock.patch.object(store, "by_id", {s["서비스ID"]: s for s in self.services}),
                  mock.patch.object(store, "conditions", {s["서비스ID"]: {"JA0110": 0, "JA0111": 120} for s in self.services})):
            p.start()
            self.addCleanup(p.stop)
        self.table()

    def table(self, *rows):
        with self.csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, HEAD)
            w.writeheader()
            w.writerows(rows)
        correct._loaded = None

    def job(self, profile=PROFILE):
        return jobs.Job(profile, self.services)


class JobTest(Base):
    def test_unchecked_hidden(self):
        """보정표에 없으면 결과에 안 보이고 개수만 (상세 판정 과정은 남음)"""
        job = self.job()
        v = job.view()
        self.assertEqual((v["searched"], v["corrected"], v["unchecked"], v["counts"]["해당"], v["items"]), (6, 0, 6, 0, []))
        self.assertFalse(job.trace("S000")["checked"])

    def test_corrected_filters(self):
        """만 65세 이상 서비스는 27세에게 빠지고, 정리함 체크 안 한 줄은 안 씀"""
        self.table(row("S000", lo=65), row("S001", lo=19, hi=39, places="주민센터, 온라인"), row("S002", False, lo=65))
        v = self.job().view()
        self.assertEqual((v["corrected"], v["unchecked"], v["counts"]), (2, 4, {"해당": 1, "해당 안 됨": 1}))
        s001 = next(i for i in v["items"] if i["id"] == "S001")
        self.assertEqual((s001["checked"], s001["places"], s001["depends"]), (True, ["community_center", "online"], []))

    def test_dropped_rows_leave_results(self):
        """'뺌'에 체크한 서비스는 '정리함' 없이도 1차 결과에서 빠진다"""
        self.table(row("S000", False, drop="TRUE"), row("S001", drop="TRUE"))
        v = self.job().view()
        self.assertEqual((v["searched"], v["corrected"]), (4, 0))
        self.assertNotIn("S000", {i["id"] for i in v["items"]})

    def test_keep_rows_pass_non_cash_type(self):
        """지원유형이 현금이 아니면 1차에서 빠지지만, '남김'에 체크하면 살아난다"""
        self.services[0]["지원유형"] = self.services[1]["지원유형"] = "이용권"
        self.table(row("S000"), row("S001", keep="TRUE"))
        ids = {i["id"] for i in self.job().view()["items"]}
        self.assertEqual(("S000" in ids, "S001" in ids), (False, True))

    def test_keep_only_row_passes_for_child_without_judging(self):
        """'남김'만 체크한 이용권은 자녀만 골라도 1차를 통과하지만, 정리함 전이라 결과에는 안 보인다"""
        self.services[0]["지원유형"] = "이용권"
        self.table(row("S000", False, keep="TRUE"))
        family = {**PROFILE, "targets": ["child"], "children": [{"age": 9}, {"age": 4}], "spouse": True}
        job = self.job(family)
        self.assertEqual((job.verdicts["S000"]["verdict"], job.verdicts["S000"]["person"]),
                         ("해당", "첫째 · 만 9세"))
        self.assertNotIn("S000", {i["id"] for i in job.view()["items"]})
        self.assertEqual((job.view()["corrected"], job.view()["unchecked"]), (0, 6))

    def test_any_of_target_house_income(self):
        """대상 · 가구 · 소득은 하나라도 맞으면 (또는)"""
        self.table(row("S000", target="장애인", house="무주택"),                 # 자가 · 장애 없음 → 둘 다 아님
                   row("S001", target="장애인", income=50),                     # 소득 모름 → 해당 · 소득
                   row("S002", house="1인가구, 다자녀"))                         # 혼자 삶(배우자 · 자녀 없음) → 1인가구
        job = self.job()
        verdicts = {sid: x["verdict"] for sid, x in job.verdicts.items()}
        self.assertEqual([verdicts[s] for s in ("S000", "S001", "S002")], ["해당 안 됨", "해당", "해당"])
        self.assertEqual(job.view()["depends"].get("income"), 1)

    def test_other_text_does_not_filter(self):
        self.table(row("S000", other="국민연금 수급자"))
        v = self.job().verdicts["S000"]
        self.assertEqual((v["verdict"], v["depends"]), ("해당", ["other"]))

    def test_bad_profile(self):
        for bad in ({"codes": ["XX9999"]}, {"income": "JA9999"}, {"targets": ["parent"]},
                    {"housing": "castle"}, {"kids": "seven"}, {"targets": ["self", "child"], "children": [{"age": 3}]}):
            with self.assertRaises(options.BadProfile):
                jobs.Job({**PROFILE, **bad}, self.services)

    def test_trace(self):
        self.table(row("S000", lo=19, hi=39))
        job = self.job()
        t = job.trace("S000")
        self.assertEqual((t["checked"], t["steps"][0]["state"], t["lines"][0]["reason"]), (True, "yes", "보정표"))
        t = job.trace("S001")
        self.assertEqual((t["checked"], t["steps"], t["for"]), (False, [], None))
        self.assertIsNone(job.trace("S999"))

    def test_table_change_read_again(self):
        """보정표를 고치면 같은 상황이라도 새로 판정한다 (1시간 다시 쓰기보다 먼저)"""
        _, first = jobs.start(PROFILE, self.services)
        self.assertEqual(first.view()["corrected"], 0)
        self.table(row("S000", lo=65))
        with mock.patch.object(correct, "version", lambda: 2.0):                # 같은 초 안에 고쳐도 다른 버전으로
            _, again = jobs.start(PROFILE, self.services)
        self.assertEqual(again.view()["corrected"], 1)


class ResultsJobTest(Base):
    def test_view_shows_all_yes_in_search_order_with_original_reason(self):
        self.services[:] = [_service(i) for i in range(40)]
        for i, service in enumerate(self.services):
            if i % 2:
                service.update({"소관기관유형": "중앙행정기관", "소관기관코드": "국가", "조회수": 1000 + i})
        self.services.reverse()   # 입력 순서와 다른 지역 우선 · 조회수 순서를 확인
        conditions = {s["서비스ID"]: {"JA0110": 0, "JA0111": 120} for s in self.services}
        self.table(row("S000", lo=65), row("S002", lo=19, hi=39),
                   *(row(s["서비스ID"]) for s in self.services if s["서비스ID"] not in ("S000", "S002")))
        with mock.patch.object(store, "conditions", conditions):
            job = self.job()
            expected = [s["서비스ID"] for s in search.run(PROFILE, self.services, conditions)
                        if s["서비스ID"] != "S000"]
        view = job.view()
        self.assertEqual((view["status"], view["error"]), ("done", None))
        self.assertEqual(len(view["items"]), 39)
        self.assertEqual([i["id"] for i in view["items"]], expected)
        for item in view["items"]:
            self.assertEqual(item["reason"], job.verdicts[item["id"]]["reason"])

    def test_empty_results_are_done(self):
        self.table(*(row(s["서비스ID"], lo=65) for s in self.services))
        view = self.job().view()
        self.assertEqual((view["status"], view["error"], view["items"]), ("done", None, []))

    def test_start_returns_completed_job_and_reuses_it(self):
        with mock.patch.object(jobs, "_jobs", {}), mock.patch.object(jobs, "_by_key", {}):
            jid, job = jobs.start(PROFILE, self.services)
            self.assertEqual((job.view()["status"], job.view()["error"]), ("done", None))
            self.assertEqual((job.view()["unchecked"], job.view()["items"]), (6, []))
            self.assertEqual(jobs.start(PROFILE, self.services), (jid, job))


class OtherTextTest(Base):
    def test_other_text_from_table(self):
        self.table(row("S000", other="국민연금 수급자"))
        items = {i["id"]: i for i in self.job().view()["items"]}
        self.assertEqual(items["S000"]["other"], "국민연금 수급자")        # 보정표의 그 밖의 조건
        self.assertNotIn("S001", items)                                    # 보정표에 없음 → 숨김


class PeopleJobTest(Base):
    def test_child_service_judged_for_matching_child(self):
        self.table(row("S000", who="자녀", hi=6))
        family = {**PROFILE, "targets": ["child"], "children": [{"age": 9}, {"age": 4}], "spouse": True}
        job = self.job(family)
        v = job.verdicts["S000"]
        self.assertEqual((v["verdict"], v["person"]), ("해당", "둘째 · 만 4세"))
        self.assertEqual(job.view()["people"], ["첫째 · 만 9세", "둘째 · 만 4세"])

    def test_child_service_without_child_chosen(self):
        self.table(row("S000", who="자녀", hi=6))
        v = self.job().view()                                                 # 나만 고름 → 자녀 대상은 안 보임
        self.assertEqual((len(v["items"]), v["other_target"]), (0, 1))

    def test_several_recipients_judge_each_chosen_person(self):
        self.table(row("S000", who="나, 부모님", lo=65))
        parent_only = {**PROFILE, "targets": ["parent"], "me": None, "parents": [{"age": 78}]}
        v = self.job(parent_only).verdicts["S000"]                            # 나는 안 골랐어도 부모님으로 판정
        self.assertEqual((v["verdict"], v["person"]), ("해당", "부모님 · 만 78세"))
        self.assertEqual(self.job().verdicts["S000"]["verdict"], "해당 안 됨")              # 나만 27세

    def test_household_service_goes_to_me(self):
        self.table(row("S000", who="가구"))
        self.assertEqual(self.job().verdicts["S000"]["person"], "나 · 만 27세")
        only_child = {**PROFILE, "targets": ["child"], "me": None, "children": [{"age": 3}]}
        job = self.job(only_child)
        self.assertIsNone(job.verdicts["S000"]["person"])
        self.assertEqual(job.verdicts["S001"]["person"], "첫째 · 만 3세")    # 보정 전 서비스는 고른 사람 맨 앞에


if __name__ == "__main__":
    unittest.main()
