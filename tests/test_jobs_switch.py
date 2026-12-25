import os
import sys
import types
import unittest
from unittest import mock

os.environ.setdefault("GEMINI_MIN_INTERVAL_SECONDS", "0")

import telegram_commands as tc
from job_hunter import switch


class FakeStore(types.SimpleNamespace):
    pass


def fake_settings(data, fail=False):
    mod = types.ModuleType("settings_store")

    def get_setting(key, default=""):
        if fail:
            raise RuntimeError("sheet down")
        return data.get(key, default)

    def set_setting(key, value):
        data[key] = value

    mod.get_setting, mod.set_setting = get_setting, set_setting
    return mock.patch.dict(sys.modules, {"settings_store": mod})


class CommandParsing(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(tc.parse_command("/jobs_on"), "jobs_on")
        self.assertEqual(tc.parse_command("/jobs_off@MyBot"), "jobs_off")
        self.assertEqual(tc.parse_command("Jobs status"), "jobs_status")
        self.assertEqual(tc.parse_command("/help"), "help")
        self.assertEqual(tc.parse_command("hello there"), "")
        self.assertEqual(tc.handle_command("random text"), "")


class SwitchBehaviour(unittest.TestCase):
    def setUp(self):
        os.environ.pop("JOB_HUNTER_DEFAULT", None)

    def test_off_by_default(self):
        with fake_settings({}):
            self.assertFalse(switch.is_enabled())

    def test_on_off_roundtrip(self):
        data = {}
        with fake_settings(data):
            self.assertIn("ON", tc.handle_command("/jobs_on"))
            self.assertTrue(switch.is_enabled())
            self.assertIn("ON.", tc.handle_command("/jobs_status"))
            self.assertIn("OFF", tc.handle_command("/jobs_off"))
            self.assertFalse(switch.is_enabled())

    def test_sheet_error_counts_as_off(self):
        with fake_settings({"job_hunter": "on"}, fail=True):
            self.assertFalse(switch.is_enabled())

    def test_default_env_flip(self):
        with fake_settings({}), mock.patch.dict(os.environ, {"JOB_HUNTER_DEFAULT": "on"}):
            self.assertTrue(switch.is_enabled())


class RunnerGate(unittest.TestCase):
    def test_scheduled_run_exits_when_off(self):
        from job_hunter import runner

        with fake_settings({}), mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": "schedule"}), \
                mock.patch.object(sys, "argv", ["runner"]), \
                mock.patch.object(runner, "load_profile", side_effect=AssertionError("should not run")):
            self.assertEqual(runner.main(), 0)


if __name__ == "__main__":
    unittest.main()


class XSwitch(unittest.TestCase):
    def test_x_paused_by_default_and_toggle(self):
        import social_publisher as sp

        data = {}
        with fake_settings(data):
            self.assertFalse(sp._x_enabled())
            self.assertIn("ON", tc.handle_command("/x_on"))
            self.assertTrue(sp._x_enabled())
            self.assertIn("PAUSED", tc.handle_command("/x_off"))
            self.assertFalse(sp._x_enabled())

    def test_dispatch_skips_x_when_paused(self):
        import social_publisher as sp

        with fake_settings({}), mock.patch.object(sp, "publish_to_x_thread", side_effect=AssertionError("called")):
            res = sp.dispatch_asset_everywhere({"x_thread": ["hi"]})
        self.assertEqual(res["x"]["status"], "skipped")
