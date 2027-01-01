"""Lifecycle tests. No downloads or services."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import trial


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.calls = []
        self.fail = None

    def command(self, args, *, env, cwd, check):
        argv = [str(a) for a in args]
        self.assertTrue(check)
        self.assertEqual(env["HOME"], str(self.root / "home"))
        self.assertNotIn("DATABASE_URL", env)
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertEqual(env["HEXAGON_TELEMETRY"], "0")
        self.assertEqual(Path(cwd).parts[: len(self.root.parts)], self.root.parts)
        if any(arg.endswith(".py") for arg in argv):
            self.assertEqual(
                Path(env["HEXAGON_DATA_DIR"]), self.root / "home/.hexagon/sdk-workspace"
            )
        self.calls.append(argv)
        if self.fail and any(a.endswith(self.fail) for a in argv):
            raise subprocess.CalledProcessError(42, argv)

    def exercise(self, case):
        with (
            patch.dict(
                os.environ,
                DATABASE_URL="unused",
                OPENAI_API_KEY="unused",
                HEXAGON_DATA_DIR="/unrelated",
            ),
            patch.object(subprocess, "run", self.command),
        ):
            trial.run_trial(case, self.root)

    def test_default_needs_only_lab_and_bench(self):
        self.exercise("payment")
        fetches = [a[-1] for a in self.calls if a[:2] == ["git", "fetch"]]
        self.assertEqual(
            fetches, [trial.REPOS[k][1] for k in ("plane", "lab", "bench")]
        )
        self.assertEqual(
            [Path(a[1]).name for a in self.calls if a[1].endswith(".py")],
            ["payment.py", "lab_refund.py"],
        )
        self.assertEqual(self.calls[-1][-1], "stop")

    def test_early_failure_skips_start(self):
        self.fail = "fetch"
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise("order")
        self.assertNotIn("start", [a[-1] for a in self.calls])

    def test_stop_after_failed_start(self):
        self.fail = "start"
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise("readback")
        self.assertEqual(self.calls[-1][-1], "stop")

    def test_stop_after_failed_check(self):
        self.fail = "invoice_retry.py"
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise("agno")
        self.assertEqual(self.calls[-1][-1], "stop")

    def test_keep_data_when_database_is_still_running(self):
        def active(case, root):
            pid = root / "home/.hexagon/sdk-workspace/postgres/postmaster.pid"
            pid.parent.mkdir(parents=True)
            pid.touch()

        with (
            patch.object(trial, "run_trial", active),
            patch.object(tempfile, "mkdtemp", return_value=str(self.root)),
            patch.object(sys, "argv", ["trial.py"]),
            patch.object(trial.shutil, "which", return_value="ok"),
            self.assertRaisesRegex(SystemExit, "shutdown"),
        ):
            trial.main()
        self.assertTrue(self.root.exists())


if __name__ == "__main__":
    unittest.main()
