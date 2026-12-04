"""Tests for star_audit.py on synthetic data, no network. Запуск: python3 -m unittest _test_star_audit"""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import star_audit as sa  # noqa: E402

BOT = {"public_repos": 0, "followers": 0, "following": 0, "bio": None, "blog": "",
       "company": None, "location": None, "name": None, "created_at": "2024-07-01T00:00:00Z"}
HUMAN = {"public_repos": 25, "followers": 40, "following": 10, "bio": "dev", "blog": "",
         "company": None, "location": "Lisbon", "name": "Ana", "created_at": "2015-03-01T00:00:00Z"}


class T(unittest.TestCase):
    def test_bot_is_suspect(self):
        sig = sa.user_signals(BOT, "2024-07-05T10:00:00Z")
        self.assertEqual(len(sig), 5)
        self.assertTrue(sa.is_suspect(sig))

    def test_human_is_clean(self):
        sig = sa.user_signals(HUMAN, "2024-07-05T10:00:00Z")
        self.assertEqual(sig, [])
        self.assertFalse(sa.is_suspect(sig))

    def test_burst_found(self):
        ts = ["2024-07-0{}T1{}:00:00Z".format(d, h) for d in range(1, 8) for h in range(3)]
        ts += ["2024-07-09T05:{:02d}:00Z".format(m) for m in range(40)]
        b = sa.find_bursts(ts)
        self.assertEqual(b[0], ("2024-07-09 05:00", 40))

    def test_no_burst_when_flat(self):
        ts = ["2024-07-{:02d}T10:00:00Z".format(d) for d in range(1, 29)]
        self.assertEqual(sa.find_bursts(ts), [])

    def test_verdict_levels(self):
        self.assertEqual(sa.assess(5, 5, [])[0], "insufficient")
        self.assertEqual(sa.assess(50, 30, [])[0], "red")
        self.assertEqual(sa.assess(50, 10, [])[0], "yellow")
        self.assertEqual(sa.assess(50, 2, [])[0], "green")
        self.assertEqual(sa.assess(50, 12, [("2024-07-09 05:00", 40)])[0], "red")

    def test_red_text_reports_share_of_checked_profiles(self):
        # 30 of 50 checked profiles are flagged: the share is 60% of the CHECKED ones.
        text = sa.assess(50, 30, [])[1]
        self.assertIn("60% of checked profiles flagged", text)
        self.assertNotIn("of flagged profiles", text)

    def test_verdict_text_is_english_ascii(self):
        for args in ((5, 5, []), (50, 30, []), (50, 10, []), (50, 2, [])):
            text = sa.verdict(*args)
            self.assertTrue(text.isascii(), text)
            self.assertEqual(text, sa.assess(*args)[1])

    def test_audit_result_has_level_and_english_strings(self):
        stars = [{"user": {"login": "u%d" % i}, "starred_at": "2024-07-05T10:00:00Z"}
                 for i in range(25)]

        def fake_get(path, accept=None):
            if path.startswith("/repos/x/y/stargazers"):
                return stars
            if path.startswith("/repos/"):
                return {"stargazers_count": 25}
            return HUMAN
        with mock.patch.object(sa, "get", fake_get):
            r = sa.audit("x/y", 1, 25)
        self.assertEqual(r["level"], "green")
        self.assertTrue(r["verdict"].startswith("green"))
        self.assertTrue(r["coverage"].isascii())

    def _run_main_on_cp1252(self, argv):
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        code = 0
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            try:
                code = sa.main(argv)
            except SystemExit as e:
                code = e.code
        out.flush()
        return code, out.buffer.getvalue().decode("cp1252")

    def test_help_does_not_crash_on_cp1252(self):
        code, text = self._run_main_on_cp1252(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("owner/repo", text)

    def test_report_does_not_crash_on_cp1252(self):
        result = {"repo": "x/y", "stars_total": 1, "stars_fetched": 1, "profiles_checked": 1,
                  "suspects": [{"login": "\u0442\u0435\u0441\u0442", "signals": ["no_repos"]}],
                  "bursts": [], "notes": ["note \u2192 x"], "level": "insufficient",
                  "verdict": "cannot judge", "coverage": "c"}
        with mock.patch.object(sa, "audit", return_value=result):
            code, text = self._run_main_on_cp1252(["x/y"])
        self.assertEqual(code, 0)
        self.assertIn("Verdict: cannot judge", text)

    def test_json_keeps_non_ascii_logins_on_cp1252(self):
        login = "\u0442\u0435\u0441\u0442"
        result = {"repo": "x/y", "stars_total": 1, "stars_fetched": 1, "profiles_checked": 1,
                  "suspects": [{"login": login, "signals": ["no_repos"]}], "bursts": [],
                  "notes": [], "level": "insufficient", "verdict": "cannot judge", "coverage": "c"}
        with mock.patch.object(sa, "audit", return_value=result):
            code, text = self._run_main_on_cp1252(["x/y", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["suspects"][0]["login"], login)

    def test_get_401_messages(self):
        err = urllib.error.HTTPError(
            "https://api.github.com/repos/x", 401, "Unauthorized", None, io.BytesIO(b""),
        )
        with mock.patch("urllib.request.urlopen", side_effect=err):
            env = {k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"}
            with mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(sa.RateLimited) as cm:
                    sa.get("/repos/x")
                msg = str(cm.exception)
                self.assertIn("requires GITHUB_TOKEN", msg)
                self.assertNotIn("check GITHUB_TOKEN", msg)

            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "bad-token"}):
                with self.assertRaises(sa.RateLimited) as cm:
                    sa.get("/repos/x")
                self.assertIn("check GITHUB_TOKEN", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
