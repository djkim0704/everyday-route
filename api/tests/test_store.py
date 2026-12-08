"""데이터 받기(store) 테스트: 정부24 API 를 가짜(_get)로 바꿔 네트워크 없이 돈다."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from api.app import store  # noqa: E402


def _svc(sid, kind, code):
    return {"서비스ID": sid, "서비스명": sid, "소관기관유형": kind, "소관기관코드": code}


# 가짜 정부24: 전국 중앙행정기관 1500개(2쪽), 공공기관 1개, 광진 1 · 서울 1 · 서울교육청 0, 다른 구 1
SERVICES = ([_svc(f"C{i:04d}", "중앙행정기관", "1352000") for i in range(1500)] + [_svc("P1", "공공기관", "B552")]
            + [_svc("G1", "시군구", "3040000"), _svc("S1", "광역시도", "6110000"), _svc("X1", "시군구", "3230000")])


class FakeGov24:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    async def __call__(self, client, ep, params):
        self.calls.append((ep, {k: v for k, v in params.items() if k.startswith("cond")}, params["page"]))
        if self.fail:
            raise store.FetchError("정부24 serviceList 를 받지 못했어요 (ConnectError)")
        rows = SERVICES if ep == "serviceList" else [{"서비스ID": s["서비스ID"], "JA0110": 0} for s in SERVICES]
        for k, v in params.items():
            if k.startswith("cond["):
                field = k[5:].split("::")[0]
                rows = [r for r in (SERVICES if ep == "serviceList" else rows) if r.get(field) == v] if field != "서비스ID" \
                    else [r for r in rows if r["서비스ID"] == v]
        page = params["page"]
        return {"data": rows[(page - 1) * store.PER_PAGE: page * store.PER_PAGE], "matchCount": len(rows)}


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.patches = [mock.patch.object(store, "by_id", {}), mock.patch.object(store, "conditions", {}),
                        mock.patch.object(store, "details", {}), mock.patch.object(store, "_lists", {}),
                        mock.patch.object(store, "_cond_at", 0.0), mock.patch.object(store, "_locks", {})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def load(self, fake, code="3040000"):
        with mock.patch.object(store, "_get", fake):
            return asyncio.run(store.load(code))

    def test_region_and_national(self):
        fake = FakeGov24()
        ids = {s["서비스ID"] for s in self.load(fake)}
        self.assertEqual(len(ids), 1503)                     # 전국 1501 + 광진 1 + 서울 1, 송파는 안 옴
        self.assertNotIn("X1", ids)
        self.assertEqual(len(store.conditions), len(SERVICES))
        pages = [c for c in fake.calls if c[1] == {"cond[소관기관유형::EQ]": "중앙행정기관"}]
        self.assertEqual([c[2] for c in pages], [1, 2])      # matchCount 로 남은 쪽까지

    def test_cached_and_shared(self):
        self.load(FakeGov24())
        again = FakeGov24()
        self.load(again)
        self.assertEqual(again.calls, [])                    # 하루 안에는 다시 안 받음
        songpa = FakeGov24()
        ids = {s["서비스ID"] for s in self.load(songpa, "3230000")}
        self.assertIn("X1", ids)
        self.assertEqual({c[1].get("cond[소관기관코드::EQ]") for c in songpa.calls}, {"3230000"})   # 서울 · 전국은 같이 씀

    def test_fail_raises(self):
        with self.assertRaises(store.FetchError):
            self.load(FakeGov24(fail=True))

    def test_one_service_and_detail(self):
        with mock.patch.object(store, "_get", FakeGov24()):
            self.assertEqual(asyncio.run(store.service("G1"))["소관기관코드"], "3040000")
            self.assertIsNone(asyncio.run(store.service("NOPE")))
            self.assertEqual(asyncio.run(store.detail("G1"))["서비스ID"], "G1")

    def test_no_key(self):
        with mock.patch.dict("os.environ", {}, clear=True), self.assertRaises(store.NoKey):
            asyncio.run(store.load("3040000"))


if __name__ == "__main__":
    unittest.main()
