"""Codex 를 실행하지 않고 일정 파싱의 요청과 오류를 확인한다."""
from datetime import datetime
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import schedule
from api.app.main import app


NOW = datetime(2026, 12, 24, 10, 0, tzinfo=schedule.SEOUL)
RESULT = {"place": "치과", "start": None, "date": "2026-12-30", "days": [], "time": "15:00", "kind": "arrive"}


class ScheduleTest(unittest.TestCase):
    def parse(self, **changes):
        with patch.object(schedule.subprocess, "Popen") as popen:
            proc = popen.return_value.__enter__.return_value
            proc.returncode = 0

            def output(*args, **kwargs):
                command = popen.call_args.args[0]
                Path(command[command.index("-o") + 1]).write_text(json.dumps({**RESULT, **changes}))

            proc.communicate.side_effect = output
            return schedule.parse("다음 주 수요일 3시 치과", NOW)

    def test_stdin_and_environment(self):
        with patch.dict("os.environ", {"PATH": "/bin", "HOME": "/home/test", "CODEX_HOME": "/auth",
                                      "KAKAO_REST_KEY": "hidden", "DATA_GO_KR_KEY": "hidden"}, clear=True), \
                patch.object(schedule.subprocess, "Popen") as popen:
            proc = popen.return_value.__enter__.return_value
            proc.returncode = 0

            def output(prompt, timeout):
                args, kwargs = popen.call_args
                cmd = args[0]
                self.assertNotIn("내일 치과", " ".join(cmd))
                self.assertEqual(cmd[-1], "-")
                self.assertIn('"내일 치과"', prompt)
                self.assertIn("2026-12-24 목요일 10:00", prompt)
                self.assertEqual(timeout, 30)
                self.assertEqual(kwargs["env"], {"PATH": "/bin", "HOME": "/home/test", "CODEX_HOME": "/auth"})
                self.assertEqual(list(kwargs["cwd"].iterdir()), [])
                self.assertTrue(kwargs["start_new_session"])
                self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
                Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps(RESULT))

            proc.communicate.side_effect = output
            self.assertEqual(schedule.parse("내일 치과", NOW), RESULT)
            self.assertFalse(popen.call_args.kwargs["cwd"].exists())

    def test_invalid_output(self):
        for changes in ({"date": "2026-12-23"}, {"date": "2026-02-30"}, {"days": ["Wed"]},
                        {"date": None, "days": ["Wednesday"]}, {"time": "24:00"},
                        {"time": None}, {"place": "가" * 101}):
            with self.subTest(changes=changes), self.assertRaises(schedule.ParseError) as error:
                self.parse(**changes)
            self.assertEqual(error.exception.status, 502)
        self.assertIsNone(self.parse(time=None, kind=None)["time"])

    def test_missing_timeout_and_cli_failure(self):
        with patch.object(schedule.subprocess, "Popen", side_effect=FileNotFoundError):
            with self.assertRaises(schedule.ParseError) as missing:
                schedule.parse("치과", NOW)
            self.assertEqual(missing.exception.status, 503)
        with patch.object(schedule.subprocess, "Popen") as popen, patch.object(schedule.os, "killpg") as kill:
            proc = popen.return_value.__enter__.return_value
            proc.pid = 42
            proc.communicate.side_effect = [subprocess.TimeoutExpired("codex", 30), None]
            with self.assertRaises(schedule.ParseError) as timeout:
                schedule.parse("치과", NOW)
            self.assertEqual(timeout.exception.status, 504)
            kill.assert_called_once_with(42, schedule.signal.SIGKILL)
            proc.communicate.side_effect = None
            proc.returncode = 1
            with self.assertRaises(schedule.ParseError) as failed:
                schedule.parse("치과", NOW)
            self.assertEqual(failed.exception.status, 502)

    def test_api_validation(self):
        client = TestClient(app)
        with patch.object(schedule, "parse", return_value=RESULT) as run:
            for invalid in ("", "    ", "가" * 201):
                self.assertEqual(client.post("/schedules/parse", json={"text": invalid}).status_code, 400)
            run.assert_not_called()
            self.assertEqual(client.post("/schedules/parse", json={"text": "치과"}).json(), RESULT)
