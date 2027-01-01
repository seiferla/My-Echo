"""Tests for the load test logic (texts, summary). No server needed: pytest loadtest"""
import csv
import io
import json
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import locustfile  # noqa: E402
import prepare  # noqa: E402
import run_baseline  # noqa: E402
import summarize  # noqa: E402


class TestMessageTexts(unittest.TestCase):
    def texts(self, seed=1, n=2000):
        rng = random.Random(seed)
        return [locustfile.make_text(rng) for _ in range(n)]

    def test_texts_are_never_empty_and_never_longer_than_200(self):
        for t in self.texts():
            self.assertTrue(0 < len(t) <= 200)

    def test_length_mix_matches_goals_md(self):
        t = self.texts()
        short = sum(len(x) <= 20 for x in t) / len(t)
        long = sum(len(x) > 80 for x in t) / len(t)
        self.assertAlmostEqual(short, 0.50, delta=0.06)
        self.assertAlmostEqual(long, 0.15, delta=0.05)

    def test_same_seed_gives_the_same_texts(self):
        first = self.texts(seed=7, n=50)
        second = self.texts(seed=7, n=50)
        other = self.texts(seed=8, n=50)
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)


class TestSummary(unittest.TestCase):
    def make_run(self, root, users, run, *, chats_p95=20, overhead_p95=6, failures=0,
                 generator_cpu=5.0, exit_code=0, violations=(), checked=None):
        d = os.path.join(root, f"u{users:03d}-run{run}")
        os.makedirs(d)
        cols = ["Type", "Name", "Request Count", "Failure Count", "Requests/s", "95%"]
        with open(os.path.join(d, "locust_stats.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for name, n, fail, p95 in [("/chats GET", 100, failures, chats_p95), ("/chats PUT", 100, 0, 30),
                                       ("/stream/tts [headers]", 100, 0, 5),
                                       ("/stream/tts [overhead]", 100, 0, overhead_p95),
                                       ("/stream/tts [first audio byte]", 100, 0, 1500)]:
                w.writerow({"Type": "X", "Name": name, "Request Count": n, "Failure Count": fail,
                            "Requests/s": 1.0, "95%": p95})
        with open(os.path.join(d, "resources.csv"), "w") as f:
            f.write("seconds,backend_cpu_pct,backend_rss_mb,locust_cpu_pct,locust_rss_mb\n")
            f.write(f"5,10,90,{generator_cpu},70\n")
        with open(os.path.join(d, "meta.json"), "w") as f:
            json.dump({"users": users, "run": run, "locust_exit_code": exit_code}, f)
        with open(os.path.join(d, "isolation.json"), "w") as f:
            json.dump({"users_checked": users if checked is None else checked, "violations": list(violations)}, f)
        return d

    def test_a_clean_run_has_no_problems(self):
        with tempfile.TemporaryDirectory() as root:
            r = summarize.one_run(self.make_run(root, 5, 1))
        self.assertEqual(r["problems"], [])
        self.assertEqual(r["chats_p95_ms"], 20)
        self.assertEqual(r["tts_overhead_p95_ms"], 6)
        self.assertEqual(r["error_rate_pct"], 0)

    def test_error_rate_counts_only_real_requests(self):
        with tempfile.TemporaryDirectory() as root:
            r = summarize.one_run(self.make_run(root, 5, 1, failures=3))
        self.assertAlmostEqual(r["error_rate_pct"], 100 * 3 / 300)  # 3 of 300 real requests

    def test_busy_load_generator_makes_the_run_invalid(self):
        with tempfile.TemporaryDirectory() as root:
            r = summarize.one_run(self.make_run(root, 5, 1, generator_cpu=85))
        self.assertTrue(any("load generator" in p for p in r["problems"]))

    def test_locust_failure_and_missing_isolation_check_make_it_invalid(self):
        with tempfile.TemporaryDirectory() as root:
            r = summarize.one_run(self.make_run(root, 5, 1, exit_code=1, checked=3))
        self.assertEqual(len(r["problems"]), 2)

    def test_verdict_uses_the_median_and_the_limits(self):
        good = {"chats_p95_ms": 50, "tts_overhead_p95_ms": 10, "error_rate_pct": 0.0, "isolation_violations": 0}
        self.assertEqual(summarize.verdict([good] * 3), "PASS")
        slow = {**good, "chats_p95_ms": 400}
        self.assertIn("chats_p95_ms", summarize.verdict([slow] * 3))
        # one outlier in three runs does not change the verdict (median)
        self.assertEqual(summarize.verdict([good, good, slow]), "PASS")
        self.assertIn("isolation", summarize.verdict([good, good, {**good, "isolation_violations": 1}]))

    def test_spread_shows_median_and_range(self):
        self.assertEqual(summarize.spread([10, 30, 20], " ms"), "20 ms (10 to 30)")
        self.assertEqual(summarize.spread([float("nan")]), "n/a")


if __name__ == "__main__":
    unittest.main()


class TestCountCheck(unittest.TestCase):
    def test_equal_counts_are_fine(self):
        self.assertIsNone(summarize.count_check(20, 20, False))
        self.assertIsNone(summarize.count_check(20, 20, True))

    def test_a_cut_off_put_that_reached_the_database_is_unclear(self):
        self.assertEqual(summarize.count_check(21, 20, True), "unclear")

    def test_a_message_missing_in_the_database_is_a_violation(self):
        self.assertEqual(summarize.count_check(19, 20, False), "violation")
        self.assertEqual(summarize.count_check(19, 20, True), "violation")

    def test_an_extra_message_without_a_cut_off_put_is_a_violation(self):
        self.assertEqual(summarize.count_check(21, 20, False), "violation")


class TestSetupGuards(unittest.TestCase):
    def test_local_and_cloud_urls(self):
        self.assertTrue(run_baseline.is_local("http://127.0.0.1:54321"))
        self.assertTrue(run_baseline.is_local("http://localhost:54321"))
        self.assertFalse(run_baseline.is_local("https://abc.supabase.co"))

    def test_half_filled_settings_are_refused(self):
        names = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "DATABASE_URL")
        # only the URL is set; empty values count as missing. patch.dict restores the environment.
        env = dict.fromkeys(names, "") | {"SUPABASE_URL": "https://abc.supabase.co"}
        with mock.patch.dict(os.environ, env):
            with self.assertRaises(SystemExit) as ctx:
                prepare.load_settings(".")
            self.assertIn("incomplete", str(ctx.exception))


class TestUserPassword(unittest.TestCase):
    def test_depends_on_the_project_key_and_is_stable(self):
        first = prepare.test_password({"SUPABASE_SECRET_KEY": "one"})
        self.assertEqual(first, prepare.test_password({"SUPABASE_SECRET_KEY": "one"}))
        self.assertNotEqual(first, prepare.test_password({"SUPABASE_SECRET_KEY": "two"}))


# --- Setup E3 (real TTS) -----------------------------------------------------

import argparse  # noqa: E402
import datetime  # noqa: E402
import math  # noqa: E402

import usage  # noqa: E402

T0 = datetime.datetime(2026, 12, 20, 9, 0, 0, tzinfo=datetime.timezone.utc)


def row(end_s, *, status="ok", http=None, chars=50, duration=1000, first=800):
    """A fake tts_usage row. `end_s` = seconds after T0 when the row was written."""
    return {"created_at": T0 + datetime.timedelta(seconds=end_s), "chars": chars, "status": status,
            "http_status": http, "duration_ms": duration, "first_audio_ms": first}


class TestCheckSetup(unittest.TestCase):
    def check(self, tag, tts="mock", local=True, key=False, voice=False):
        return run_baseline.check_setup(tag, tts, local, key, voice)

    def test_e1_needs_mock_and_local_db(self):
        self.assertIsNone(self.check("E1"))
        self.assertIn("mock", self.check("E1", tts="real"))
        self.assertIn("local", self.check("E1", local=False))

    def test_e2_needs_mock_and_cloud_db(self):
        self.assertIsNone(self.check("E2", local=False))
        self.assertIn("cloud", self.check("E2", local=True))
        self.assertIn("mock", self.check("E2", tts="real", local=False))

    def test_e3_needs_real_cloud_key_and_voice(self):
        self.assertIsNone(self.check("E3", "real", local=False, key=True, voice=True))
        self.assertIn("--tts real", self.check("E3", "mock", local=False, key=True, voice=True))
        self.assertIn("cloud", self.check("E3", "real", local=True, key=True, voice=True))
        self.assertIn("TTS_API_KEY", self.check("E3", "real", local=False, key=False, voice=True))
        self.assertIn("voice", self.check("E3", "real", local=False, key=True, voice=False))

    def test_real_tts_is_only_for_e3(self):
        self.assertIn("E3", self.check("X1", "real", local=False, key=True, voice=True))


class TestQuickTag(unittest.TestCase):
    def test_quick_run_keeps_the_guards_and_gets_a_quick_folder(self):
        # E2 on a local database must be refused, also with --quick (it used to slip through).
        argv = ["run_baseline.py", "--tag", "E2", "--quick"]
        settings = {"SUPABASE_URL": "http://127.0.0.1:54321"}
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(prepare, "load_settings", return_value=settings), \
                self.assertRaises(SystemExit) as ctx:
            run_baseline.main()
        self.assertIn("E2", str(ctx.exception))

    def test_quick_name_in_meta_and_folder(self):
        argv = ["run_baseline.py", "--tag", "E1", "--quick", "--users", "5"]
        settings = {"SUPABASE_URL": "http://127.0.0.1:54321"}
        seen = {}

        def fake_run_once(args, settings, users, run_no, run_dir):
            seen.update(tag=args.run_tag, dir=run_dir, runs=args.runs)

        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(prepare, "load_settings", return_value=settings), \
                mock.patch.object(run_baseline, "run_once", fake_run_once):
            run_baseline.main()
        self.assertEqual(seen["tag"], "quick-E1")
        self.assertIn("quick-E1-", seen["dir"])
        self.assertEqual(seen["runs"], 1)


class TestBackendEnvironment(unittest.TestCase):
    def args(self, tts):
        return argparse.Namespace(tts=tts, rate_limit="100000/minute", db_pool_max=5,
                                  mock_delay_ms=1500, mock_chunk_ms=20)

    settings = {"DATABASE_URL": "postgres://x", "SUPABASE_URL": "https://x.supabase.co"}

    def test_mock_mode_has_no_key_and_no_quota(self):
        with mock.patch.dict(os.environ, {"TTS_API_KEY": "k"}):
            env = run_baseline.backend_environment(self.args("mock"), self.settings, "tok")
        self.assertNotIn("TTS_API_KEY", env)
        self.assertEqual(env["TTS_PROVIDER"], "mock")
        self.assertEqual(env["TTS_QUOTA_CHARS_PER_MONTH"], "0")
        self.assertEqual(env["MOCK_TTS_FIRST_AUDIO_MS"], "1500")

    def test_real_mode_keeps_the_key_and_drops_mock_settings(self):
        with mock.patch.dict(os.environ, {"TTS_API_KEY": "k", "MOCK_TTS_CHUNK_MS": "5"}):
            env = run_baseline.backend_environment(self.args("real"), self.settings, "tok")
        self.assertEqual(env["TTS_API_KEY"], "k")
        self.assertEqual(env["TTS_PROVIDER"], "mistral")
        self.assertEqual(env["METRICS_TOKEN"], "tok")
        self.assertEqual(env["TTS_QUOTA_CHARS_PER_MONTH"], "12000")
        self.assertFalse([k for k in env if k.startswith("MOCK_")])


class TestRealRunHelpers(unittest.TestCase):
    def test_cost_estimate(self):
        # 10 users, 1 run, 165 s = 10 requests per user, 47 chars each
        self.assertEqual(run_baseline.estimate_chars([10], 1, 30, 135), 10 * 10 * 47)
        self.assertGreater(run_baseline.estimate_chars([5, 10, 20], 3, 30, 180), 50000)

    def test_estimate_above_the_cap_is_refused(self):
        args = argparse.Namespace(users=[20], runs=3, ramp=60, measure=300, max_chars_total=1000,
                                  max_chars_run=15000, yes_cost=True)
        with self.assertRaises(SystemExit):
            run_baseline.confirm_cost(args)

    def test_parse_counter(self):
        text = "# TYPE mistral_429_total counter\nmistral_429_total 4.0\nmistral_429_created 1.7e9\n"
        self.assertEqual(run_baseline.parse_counter(text, "mistral_429_total"), 4.0)
        self.assertIsNone(run_baseline.parse_counter("nothing", "mistral_429_total"))

    def test_count_retries_ignores_the_budget_message(self):
        lines = ["INFO Mistral busy, retry 1/3 in 0.6 s\n", "INFO Mistral busy, retry 2/3 in 1.1 s\n",
                 "INFO Mistral busy, retry budget used up (4.0 s waited), giving up\n"]
        self.assertEqual(run_baseline.count_retries(lines), 2)
        self.assertEqual(run_baseline.count_retries(io.StringIO("".join(lines))), 2)
        self.assertEqual(run_baseline.count_retries([]), 0)


class TestUsageStats(unittest.TestCase):
    def test_percentiles_and_counts(self):
        rows = [row(10 + i, first=100 * (i + 1), duration=1000) for i in range(10)]
        rows += [row(30, status="provider_error", http=429, first=None),
                 row(31, status="provider_error", http=503, first=None),
                 row(32, status="provider_error", http=None, first=None),
                 row(33, status="provider_error", http=401, first=None),
                 row(34, status="aborted", first=None)]
        s = usage.stats(rows, T0 + datetime.timedelta(seconds=5))
        self.assertEqual(s["first_audio_ms_p50"], 500)
        self.assertEqual(s["first_audio_ms_p95"], 1000)
        self.assertEqual(s["by_status"], {"ok": 10, "provider_error": 4, "aborted": 1})
        self.assertEqual(s["by_http_status"], {"429": 1, "503": 1, "401": 1})
        self.assertEqual(s["mistral_errors"], {"429": 1, "5xx": 1, "network": 1})
        self.assertEqual(s["mistral_errors_total"], 3)
        self.assertEqual(s["config_errors"], 1)
        self.assertEqual(s["chars_all_rows"], 15 * 50)
        self.assertEqual(s["chars_ok_rows"], 10 * 50)

    def test_ramp_up_rows_count_only_for_the_whole_run(self):
        rows = [row(2), row(3), row(40)]
        s = usage.stats(rows, T0 + datetime.timedelta(seconds=30))
        self.assertEqual(s["requests"], 1)
        self.assertEqual(s["chars_all_rows"], 50)
        self.assertEqual(s["chars_whole_run"], 150)

    def test_hidden_429_needs_the_429_rows_of_the_whole_run(self):
        rows = [row(2, status="provider_error", http=429), row(40, status="provider_error", http=429)]
        s = usage.stats(rows, T0 + datetime.timedelta(seconds=30))
        self.assertEqual(s["rows_429_whole_run"], 2)
        self.assertEqual(s["mistral_errors"]["429"], 1)

    def test_max_concurrency(self):
        # three requests of 2 s: A 0-2, B 1-3, C 4-6. At most two at the same time.
        rows = [row(2, duration=2000), row(3, duration=2000), row(6, duration=2000)]
        self.assertEqual(usage.max_concurrency(rows), 2)
        # one ends exactly when the next starts: not at the same time
        self.assertEqual(usage.max_concurrency([row(1, duration=1000), row(2, duration=1000)]), 1)

    def test_empty_rows(self):
        s = usage.stats([], T0)
        self.assertIsNone(s["first_audio_ms_p95"])
        self.assertEqual(s["max_concurrency"], 0)


class TestWatchdogRule(unittest.TestCase):
    def test_cost_cap(self):
        rows = [row(i, chars=100) for i in range(10)]
        self.assertIsNone(usage.abort_reason(rows, 1000))
        self.assertEqual(usage.abort_reason(rows, 999), "cost_cap")

    def test_too_many_mistral_errors_in_the_last_50(self):
        good = [row(i) for i in range(40)]
        bad = [row(40 + i, status="provider_error", http=429) for i in range(11)]  # 11 of the last 50
        self.assertEqual(usage.abort_reason(good + bad, 10**9), "mistral_errors")
        self.assertIsNone(usage.abort_reason(good + bad[:10], 10**9))  # exactly 20 %: carry on

    def test_a_few_early_errors_do_not_abort(self):
        self.assertIsNone(usage.abort_reason([row(0, status="provider_error", http=503)], 10**9))

    def test_wrong_key_or_voice_aborts_at_once(self):
        self.assertEqual(usage.abort_reason([row(0, status="provider_error", http=401)], 10**9), "mistral_errors")
        self.assertEqual(usage.abort_reason([row(0, status="provider_error", http=404)], 10**9), "mistral_errors")


class TestVerdictLimits(unittest.TestCase):
    good = {"chats_p95_ms": 50, "tts_overhead_p95_ms": 10, "tts_first_audio_p95_ms": 900,
            "error_rate_pct": 0.0, "isolation_violations": 0}

    def test_missing_value_cannot_pass(self):
        nan = float("nan")
        runs = [{**self.good, "tts_overhead_p95_ms": nan}] * 3
        self.assertIn("n/a", summarize.verdict(runs))

    def test_real_mode_ignores_the_overhead_limit(self):
        nan = float("nan")
        runs = [{**self.good, "tts_overhead_p95_ms": nan}] * 3
        self.assertEqual(summarize.verdict(runs, summarize.LIMITS_REAL), "PASS")

    def test_real_mode_first_audio_limit(self):
        slow = [{**self.good, "tts_first_audio_p95_ms": 1600}] * 3
        self.assertIn("tts_first_audio_p95_ms", summarize.verdict(slow, summarize.LIMITS_REAL))


class TestSummaryRealMode(unittest.TestCase):
    def make_real_run(self, root, users, run, *, with_usage=True, aborted=None, upstream=0):
        d = os.path.join(root, f"u{users:03d}-run{run}")
        os.makedirs(d)
        cols = ["Type", "Name", "Request Count", "Failure Count", "Requests/s", "95%"]
        with open(os.path.join(d, "locust_stats.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for name, n, fail, p95 in [("/chats GET", 100, 0, 40), ("/chats PUT", 100, 0, 30),
                                       ("/stream/tts [headers]", 100, upstream, 5),
                                       ("/stream/tts [first audio byte]", 100, 0, 1200)]:
                w.writerow({"Type": "X", "Name": name, "Request Count": n, "Failure Count": fail,
                            "Requests/s": 1.0, "95%": p95})
        with open(os.path.join(d, "locust_failures.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["Method", "Name", "Error", "Occurrences"])
            w.writeheader()
            if upstream:
                w.writerow({"Method": "GET", "Name": "x", "Error": "upstream: stream broken", "Occurrences": upstream})
        with open(os.path.join(d, "resources.csv"), "w") as f:
            f.write("seconds,backend_cpu_pct,backend_rss_mb,locust_cpu_pct,locust_rss_mb\n5,10,90,5,70\n")
        with open(os.path.join(d, "meta.json"), "w") as f:
            json.dump({"tag": "E3", "users": users, "run": run, "locust_exit_code": 0, "tts": "real",
                       "tts_model": "voxtral-mini-tts-3-0", "aborted": aborted, "seed": 42,
                       "ramp_seconds": 30, "measure_seconds": 180, "max_chars_total": 80000,
                       "git_commit": "abcdef123456", "git_dirty": False, "started": "2026-12-20T10:00:00",
                       "platform": "test", "cpu_count": 8, "setup": "test setup"}, f)
        with open(os.path.join(d, "isolation.json"), "w") as f:
            json.dump({"users_checked": users, "violations": []}, f)
        with open(os.path.join(d, "mistral_metrics.json"), "w") as f:
            json.dump({"mistral_429_total": 5.0, "retries": 7}, f)
        if with_usage:
            with open(os.path.join(d, "tts_usage.json"), "w") as f:
                json.dump({"first_audio_ms_p50": 700, "first_audio_ms_p95": 1100,
                           "mistral_errors": {"429": 2, "5xx": 1, "network": 0}, "rows_429_whole_run": 2,
                           "max_concurrency": 4, "chars_whole_run": 3000}, f)
        return d

    def test_real_run_numbers(self):
        with tempfile.TemporaryDirectory() as root:
            r = summarize.one_run(self.make_real_run(root, 5, 1))
        self.assertEqual(r["problems"], [])
        self.assertEqual(r["tts_first_audio_p95_ms"], 1200)
        self.assertEqual(r["first_audio_server_p95_ms"], 1100)
        self.assertEqual(r["hidden_429"], 3)  # counter 5 minus 2 rows with 429
        self.assertEqual(r["retries"], 7)
        self.assertEqual(r["chars_whole_run"], 3000)

    def test_upstream_failures_are_not_own_errors(self):
        with tempfile.TemporaryDirectory() as root:
            r = summarize.one_run(self.make_real_run(root, 5, 1, upstream=3))
        self.assertEqual(r["error_rate_pct"], 0)

    def test_missing_usage_file_or_abort_makes_the_run_invalid(self):
        with tempfile.TemporaryDirectory() as root:
            missing = summarize.one_run(self.make_real_run(root, 5, 1, with_usage=False))
            aborted = summarize.one_run(self.make_real_run(root, 5, 2, aborted="cost_cap"))
        self.assertTrue(any("tts_usage.json" in p for p in missing["problems"]))
        self.assertTrue(any("cost_cap" in p for p in aborted["problems"]))
        self.assertTrue(math.isnan(missing["first_audio_server_p95_ms"]))

    def test_summary_file_for_real_mode(self):
        with tempfile.TemporaryDirectory() as root:
            for run in (1, 2, 3):
                self.make_real_run(root, 5, run)
            summarize.main(root)
            with open(os.path.join(root, "summary.md")) as f:
                text = f.read()
        self.assertIn("p95 first audio (client)", text)
        self.assertIn("Mistral billing check: ______", text)
        self.assertIn("Characters of this series: 9000 (cap 80000)", text)
        self.assertIn("| PASS |", text)


class TestVoiceFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.voice_file = os.path.join(self.dir.name, ".e3-voice.json")
        patcher = mock.patch.object(prepare, "VOICE_FILE", self.voice_file)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.audio = os.path.join(self.dir.name, "a.wav")
        with open(self.audio, "wb") as f:
            f.write(b"x" * 100)

    def test_voice_create_needs_the_consent_flag(self):
        with mock.patch.object(prepare, "_mistral") as m, self.assertRaises(SystemExit):
            prepare.create_voice_file(self.audio, "n", consent=False)
        m.assert_not_called()

    def test_voice_create_refuses_if_the_file_exists_or_audio_too_big(self):
        with open(self.voice_file, "w") as f:
            f.write("{}")
        with mock.patch.object(prepare, "_mistral") as m, self.assertRaises(SystemExit):
            prepare.create_voice_file(self.audio, "n", consent=True)
        m.assert_not_called()
        os.remove(self.voice_file)
        with mock.patch.object(prepare, "MAX_VOICE_BYTES", 10), mock.patch.object(prepare, "_mistral") as m, \
                self.assertRaises(SystemExit):
            prepare.create_voice_file(self.audio, "n", consent=True)
        m.assert_not_called()

    def test_voice_create_refuses_missing_file_directory_and_wrong_type(self):
        txt = os.path.join(self.dir.name, "a.txt")
        with open(txt, "w") as f:
            f.write("not audio")
        for bad in (os.path.join(self.dir.name, "missing.wav"), self.dir.name, txt):
            with mock.patch.dict(os.environ, {"TTS_API_KEY": "test"}), \
                    mock.patch.object(prepare, "_mistral") as m, self.assertRaises(SystemExit):
                prepare.create_voice_file(bad, "n", consent=True)
            m.assert_not_called()
        self.assertFalse(os.path.exists(self.voice_file))

    def test_voice_delete_refuses_if_a_real_user_uses_the_voice(self):
        with open(self.voice_file, "w") as f:
            json.dump({"voice_id": "v1"}, f)
        with mock.patch.object(prepare, "_foreign_voice_users", return_value=1), \
                mock.patch.object(prepare, "_mistral") as m, self.assertRaises(SystemExit):
            prepare.delete_voice_everywhere({})
        m.assert_not_called()
        self.assertTrue(os.path.exists(self.voice_file))

    def test_voice_delete_removes_everything_in_order(self):
        with open(self.voice_file, "w") as f:
            json.dump({"voice_id": "v1"}, f)

        async def fake_delete(voice_id):
            calls.append(("mistral", voice_id))

        calls = []
        fake = mock.Mock(delete_voice=fake_delete)
        with mock.patch.object(prepare, "_foreign_voice_users", return_value=0), \
                mock.patch.object(prepare, "_mistral", return_value=fake), \
                mock.patch.object(prepare, "_delete_test_voice_rows", side_effect=lambda s: calls.append("rows") or 5):
            prepare.delete_voice_everywhere({})
        self.assertEqual(calls, [("mistral", "v1"), "rows"])
        self.assertFalse(os.path.exists(self.voice_file))

    def test_parse_utc(self):
        self.assertEqual(prepare.parse_utc("2026-12-20T09:00:00Z"), T0)
        self.assertEqual(prepare.parse_utc("2026-12-20T09:00:00"), T0)


class TestCheckUser(unittest.TestCase):
    def chat(self, index=1, contents=None):
        contents = contents if contents is not None else [f"LT{index:03d}-hello"]
        return {"id": f"lt-{index:03d}", "messages": [{"content": c} for c in contents]}

    def test_clean_user_has_no_findings(self):
        self.assertEqual(run_baseline._check_user(1, [self.chat()], 1, False), ([], []))

    def test_foreign_chat_is_a_violation(self):
        violations, unclear = run_baseline._check_user(1, [self.chat(), self.chat(2)], 2, False)
        self.assertIn("user 1: sees a chat that is not their own", violations)
        self.assertEqual(unclear, [])

    def test_foreign_marker_is_a_violation(self):
        violations, _ = run_baseline._check_user(1, [self.chat(contents=["LT002-secret"])], 1, False)
        self.assertEqual(violations, ["user 1: sees a message with a foreign marker"])

    def test_missing_state_is_a_violation(self):
        violations, unclear = run_baseline._check_user(1, [self.chat()], None, False)
        self.assertEqual(violations, ["user 1: no saved state from Locust"])
        self.assertEqual(unclear, [])

    def test_lost_message_is_a_violation_and_cut_off_put_is_unclear(self):
        violations, unclear = run_baseline._check_user(1, [self.chat()], 3, False)
        self.assertEqual(len(violations), 1)
        self.assertEqual(unclear, [])
        violations, unclear = run_baseline._check_user(1, [self.chat(contents=["LT001-a", "LT001-b"])], 1, True)
        self.assertEqual(violations, [])
        self.assertEqual(len(unclear), 1)


class TestBuildMeta(unittest.TestCase):
    def args(self, tts):
        return argparse.Namespace(
            run_tag="E1", ramp=60, measure=300, seed=42, mock_delay_ms=1500, mock_chunk_ms=20,
            rate_limit="100000/minute", db_pool_max=5, db_note="", tts=tts, max_chars_total=80000, max_chars_run=15000)

    def build(self, tts, url="http://127.0.0.1:54321"):
        start = datetime.datetime(2026, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
        end = start + datetime.timedelta(minutes=6)
        with mock.patch.object(run_baseline, "sh", return_value=""):
            return run_baseline.build_meta(self.args(tts), {"SUPABASE_URL": url}, 10, 2, 0, {}, None, start, end)

    def test_mock_meta(self):
        meta = self.build("mock")
        self.assertEqual(meta["tts"], "mock")
        self.assertEqual(meta["mock_first_audio_ms"], 1500)
        self.assertEqual(meta["database"], "local Supabase container")
        self.assertNotIn("run_start", meta)

    def test_real_meta_has_times_and_no_mock_delays(self):
        meta = self.build("real", url="https://abc.supabase.co")
        self.assertEqual(meta["tts"], "real")
        self.assertEqual(meta["database"], "Supabase cloud")
        self.assertEqual(meta["voice"], "shared-clone")
        self.assertEqual(meta["run_start"], "2026-01-01T12:00:00+00:00")
        self.assertEqual(meta["measure_start"], "2026-01-01T12:01:00+00:00")
        self.assertIsNone(meta["mock_first_audio_ms"])
        self.assertIsNone(meta["aborted"])
