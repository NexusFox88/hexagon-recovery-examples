"""Lifecycle tests. No downloads or services."""

import io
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

    def command(self, args, *, env, cwd, check, capture_output, text):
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
            raise subprocess.CalledProcessError(
                42, argv, stderr="failed to start" if capture_output else None
            )
        return subprocess.CompletedProcess(
            argv, 0, "configure a cloud connection\n", ""
        )

    def test_local_start_hides_unrelated_cloud_instructions(self):
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            self.exercise("payment")
        self.assertNotIn("cloud connection", output.getvalue())
        self.assertIn("Starting a private API", output.getvalue())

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

    def test_invoice_and_both_ci_jobs_use_the_same_upstream_ledger(self):
        repo, sha = trial.REPOS["lab"]
        self.assertEqual(repo, "Nandish3010/agent-failure-lab")
        self.assertRegex(sha, r"^[a-f0-9]{40}$")
        script = (trial.HERE / "invoice.py").read_text()
        self.assertIn(f"git+https://github.com/{repo}.git@{sha}", script)
        workflow = trial.HERE.parent / ".github/workflows/receipt-replay.yml"
        lines = [line.strip() for line in workflow.read_text().splitlines()]
        refs = [
            lines[i + 1]
            for i, line in enumerate(lines)
            if line == f"repository: {repo}"
        ]
        self.assertEqual(refs, [f"ref: {sha}"] * 2)

    def test_default_needs_only_lab_and_bench(self):
        self.exercise("payment")
        fetches = [a[-1] for a in self.calls if a[:2] == ["git", "fetch"]]
        self.assertEqual(
            fetches, [trial.REPOS[k][1] for k in ("plane", "lab", "bench")]
        )
        self.assertEqual(
            [Path(a[1]).name for a in self.calls if a[1].endswith(".py")],
            ["payment.py", "lab_refund.py", "refund_overlap.py", "refund_restart.py"],
        )
        self.assertEqual(self.calls[-1][-1], "stop")

    def test_t07_and_handoff_fetch_only_their_own_fixture(self):
        for case, fixture, script in [
            ("t07", "t07-shop", "refund_timeout.py"),
            ("handoff", "handoff-checks", "export_handoff.py"),
        ]:
            with self.subTest(case=case):
                self.calls.clear()
                with tempfile.TemporaryDirectory() as folder:
                    self.root = Path(folder)
                    self.exercise(case)
                refs = [a[-1] for a in self.calls if a[:2] == ["git", "fetch"]]
                self.assertEqual(refs, [trial.REPOS[k][1] for k in ("plane", fixture)])
                self.assertEqual(Path(self.calls[-2][1]).name, script)
                self.assertEqual(self.calls[-1][-1], "stop")

    def test_order_checks_line_identity_before_recovery(self):
        self.exercise("order")
        self.assertEqual(
            [Path(a[1]).name for a in self.calls if a[1].endswith(".py")],
            [
                "parallel_reviews.py",
                "dynamic_reviews.py",
                "approved_lines.py",
                "orders.py",
                "late_order.py",
            ],
        )
        self.assertEqual(self.calls[-1][-1], "stop")

    def test_early_failure_skips_start(self):
        self.fail = "fetch"
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise("order")
        self.assertNotIn("start", [a[-1] for a in self.calls])

    def test_stop_after_failed_start(self):
        self.fail = "start"
        with (
            patch("sys.stderr", new_callable=io.StringIO) as errors,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.exercise("readback")
        self.assertIn("failed to start", errors.getvalue())
        self.assertEqual(self.calls[-1][-1], "stop")

    def test_stop_after_failed_check(self):
        self.fail = "invoice_retry.py"
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise("agno")
        self.assertEqual(self.calls[-1][-1], "stop")

    def test_exited_service_may_leave_a_pid_file(self):
        (self.root / "service.pid").write_text("333")
        with patch.object(os, "kill", side_effect=ProcessLookupError) as probe:
            self.assertTrue(trial.stopped(self.root))
            probe.assert_called_once_with(333, 0)

    def test_live_missing_permission_or_invalid_pid_preserves_data(self):
        pid = self.root / "service.pid"
        pid.write_text("333")
        with patch.object(os, "kill") as probe:
            self.assertFalse(trial.stopped(self.root))
            probe.side_effect = PermissionError
            self.assertFalse(trial.stopped(self.root))
        for invalid in ("", "-1", "invalid", "1"):
            pid.write_text(invalid)
            self.assertFalse(trial.stopped(self.root))

    def test_workspace_lock_blocks_removal(self):
        (self.root / "quickstart.lock").touch()
        self.assertFalse(trial.stopped(self.root))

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
