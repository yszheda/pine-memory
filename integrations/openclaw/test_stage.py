import signal
import subprocess
import unittest
from unittest.mock import patch

import stage


class Stage(unittest.TestCase):
    @patch.object(stage.subprocess, "run")
    def test_timeout_never_substitutes_sample_or_launches_model(self, run):
        run.side_effect = subprocess.TimeoutExpired("ssh", 7)
        stage.launch("1", "10.214.19.1")
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][0], "ssh")

    @patch.object(stage.subprocess, "run")
    def test_offline_does_not_need_a_host(self, run):
        with patch("builtins.input", side_effect=["耳机", "上一次", ""]):
            stage.launch("3", "invalid")
        run.assert_not_called()

    def test_menu_assets_exist(self):
        for path in ("scripts/pine-openclaw.sh", "submission/Pine-Memory.mp4",
                     "submission/Pine-Memory-OpenClaw.mp4", "submission/Pine-Memory-60s.mp4",
                     "submission/松果投屏.command"):
            self.assertTrue((stage.ROOT / path).is_file(), path)

    @patch.object(stage.subprocess, "run")
    def test_live_only_by_explicit_selection(self, run):
        run.return_value.returncode = 0
        for choice in ("1", "2"):
            stage.launch(choice, "192.168.8.160")
            self.assertEqual("--live" in run.call_args.args[0], choice == "1")
            self.assertEqual(run.call_args.kwargs["env"]["PINEACAM_HOST"], "192.168.8.160")

    @patch.object(stage, "ready", return_value=True)
    @patch.object(stage.subprocess, "run")
    @patch.object(stage.subprocess, "Popen")
    def test_rehearsal_menu_only_passes_isolated_flags(self, popen, run, ready):
        host = "192.168.8.160"
        popen.return_value.__enter__.return_value.wait.return_value = 0
        stage.launch("10", host)
        ready.assert_called_once_with(host, False)
        self.assertEqual(popen.call_args.args[0][1:], ["--screen", "--device-note-rehearsal"])
        self.assertEqual(popen.call_args.kwargs["env"]["PINEACAM_HOST"], host)
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        run.assert_not_called()
        stage.launch("8", host)
        self.assertEqual(run.call_args.args[0][1:], ["--screen", "--live"])

    @patch.object(stage, "ready", return_value=True)
    @patch.object(stage.subprocess, "Popen")
    def test_rehearsal_waits_for_cleanup_after_interrupt(self, popen, _ready):
        child = popen.return_value.__enter__.return_value
        child.wait.side_effect = [KeyboardInterrupt, 0]

        stage.launch("10", "192.168.8.160")

        child.send_signal.assert_called_once_with(signal.SIGINT)
        self.assertEqual(child.wait.call_count, 2)
        child.kill.assert_not_called()

    @patch.object(stage, "ready")
    @patch.object(stage.subprocess, "run")
    def test_one_minute_video_does_not_probe_network(self, run, ready):
        stage.launch("11", "invalid")
        ready.assert_not_called()
        self.assertEqual(run.call_args.args[0], ["open", str(stage.ROOT / "submission/Pine-Memory-60s.mp4")])
