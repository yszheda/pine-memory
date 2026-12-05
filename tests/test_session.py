import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import voice_session as voice
from voice_session import session_config
from pin_entry import pin


class SessionTest(unittest.TestCase):
    def test_private_copy(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d)/"src", Path(d)/"dst"
            original = dict(foreground=dict(autoStartSession=False, mode="video",
                                            connectTimeoutSeconds=15, progressTimeoutSeconds=60,
                                            ackTimeoutSeconds=30), tools=["memory"])
            src.write_text(json.dumps(original))
            session_config(src, dst)
            self.assertEqual(json.loads(src.read_text()), original)
            clone = json.loads(dst.read_text())
            self.assertEqual(clone["foreground"], dict(autoStartSession=True, mode="audio",
                                                        connectTimeoutSeconds=15, progressTimeoutSeconds=20,
                                                        ackTimeoutSeconds=15))
            self.assertEqual(clone["tools"], original["tools"])
            self.assertEqual(dst.stat().st_mode & 0o777, 0o600)

    def test_wake_prompt_preserves_existing_instructions(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "source"
            wake = Path(d) / "wake"
            manual = Path(d) / "manual"
            source.write_text(json.dumps({"foreground": {"taskPrompt": "现有指令"}}))
            session_config(source, wake, wake_triggered=True)
            session_config(source, manual)
            self.assertEqual(json.loads(wake.read_text())["foreground"]["taskPrompt"],
                             "现有指令\n\n" + voice.WAKE_PROMPT)
            self.assertEqual(json.loads(manual.read_text())["foreground"]["taskPrompt"], "现有指令")
            self.assertEqual(json.loads(source.read_text())["foreground"]["taskPrompt"], "现有指令")

    def test_pin(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"app.info"
            path.write_text("[basic]\nversion=1\n[other]\nname=other\n[photo_voice_demo]\nname[zh]=松果记忆\n")
            pin(path)
            first = path.read_text()
            pin(path)
            self.assertEqual(first, path.read_text())
            self.assertLess(first.index("[photo_voice_demo]"), first.index("[other]"))

class ConnectionTest(unittest.TestCase):
    def test_no_ready_on_transport_or_failure(self):
        from voice_session import transition
        state = transition("INFO o5.session: state -> Connecting (连接中)", "waiting")
        self.assertEqual(transition("websocket connected", state), "waiting")
        self.assertEqual(transition("INFO o5.session: state -> Failed (连接失败)", state), "failed")

    def simulate(self, times, mic_status, *, finish=False):
        demo, process, app = Mock(), Mock(), Mock()
        demo.touch.read.return_value = (0, 0, False)
        process.poll.return_value = None
        app.need_exit.return_value = False
        with tempfile.TemporaryDirectory() as directory, patch.object(
                voice.time, "monotonic", side_effect=times), patch.object(
                voice, "show_status") as show, patch.object(
                voice.time, "sleep"), patch.object(voice, "mic_active", side_effect=mic_status):
            log = Path(directory) / "session.log"
            lease = Path(directory) / "alive"
            log.write_text("INFO o5.session: state -> Ready (会话就绪)\n")
            if finish:
                def disconnect(*_):
                    with log.open("a") as output:
                        output.write("INFO o5.session: state -> Failed (连接失败)\n")
                show.side_effect = disconnect
            result = voice.wait_for_dialog(demo, Mock(), app, "probe.service", process,
                                           lease, log, start=10)
            return result, [call.args[-2:] for call in show.call_args_list]

    def test_green_then_capture_ends(self):
        message, statuses = self.simulate([10, 10, 11, 11, 13], [True, False, False])
        self.assertEqual(statuses, [("已连接 · 请说话", True), ("等待麦克风恢复…", False)])
        self.assertEqual(message, "麦克风已停止 · 语音已结束")

    def test_green_then_session_fails(self):
        message, statuses = self.simulate([10, 10, 11], [True], finish=True)
        self.assertEqual(statuses, [("已连接 · 请说话", True)])
        self.assertEqual(message, "语音连接已断开")

    def test_frozen_ui_cannot_renew_just_before_timeout(self):
        message, statuses = self.simulate([10, 15], [True])
        self.assertEqual(statuses, [("已连接 · 请说话", True)])
        self.assertEqual(message, "界面响应超时 · 语音已结束")

    def test_green_uses_current_units_microphone(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            info = path / "pcm_status"
            info.write_text("state: RUNNING\nowner_pid   : 123\n")
            owner = path / "123"
            owner.mkdir()
            group = owner / "cgroup"
            group.write_text("0::/system.slice/pineacam-o5-other.service\n")
            self.assertFalse(voice.mic_active("pineacam-o5-test.service", info, path))
            group.write_text("0::/system.slice/pineacam-o5-test.service\n")
            self.assertTrue(voice.mic_active("pineacam-o5-test.service", info, path))

    def test_stops_service_before_showing_error(self):
        steps = Mock()
        steps.dialog.return_value = "语音连接已断开"
        maix = SimpleNamespace(app=Mock(), image=Mock())
        with patch.dict(sys.modules, {"maix": maix}), patch.object(
                voice, "wait_for_dialog", steps.dialog), patch.object(
                voice, "start_unit", steps.start), patch.object(
                voice, "stop_unit", steps.stop), patch.object(voice.time, "sleep"):
            self.assertEqual(voice.run(steps.demo), "语音连接已断开")
        self.assertEqual([call[0] for call in steps.mock_calls],
                         ["demo.draw", "start", "dialog", "stop", "demo.draw"])
        self.assertFalse(steps.dialog.call_args.args[5].exists())

    def test_wake_acknowledgment_starts_before_cloud_audio(self):
        steps = Mock()
        steps.play.return_value = True
        steps.dialog.return_value = "语音已结束"
        maix = SimpleNamespace(app=Mock(), image=Mock())
        with patch.dict(sys.modules, {"maix": maix}), patch.object(
                voice.voice_greeting, "play", steps.play), patch.object(
                voice, "wait_for_dialog", steps.dialog), patch.object(
                voice, "start_unit", steps.start), patch.object(voice, "stop_unit", steps.stop):
            self.assertEqual(voice.run(steps.demo, wake_triggered=True), "语音已结束")
            self.assertEqual([call[0] for call in steps.mock_calls],
                             ["demo.draw", "play", "demo.draw", "start", "dialog", "stop"])
            self.assertIn("--wake-triggered", steps.start.call_args.args[1])
            steps.reset_mock()
            voice.run(steps.demo)
            steps.play.assert_not_called()
            self.assertNotIn("--wake-triggered", steps.start.call_args.args[1])

    def test_cancelling_playback_does_not_open_a_cloud_session(self):
        maix = SimpleNamespace(app=Mock(), image=Mock())
        with patch.dict(sys.modules, {"maix": maix}), patch.object(
                voice.voice_greeting, "play", return_value=False), patch.object(voice, "start_unit") as start:
            self.assertEqual(voice.run(Mock(), wake_triggered=True), "语音已结束")
            start.assert_not_called()


class GuardTest(unittest.TestCase):
    def test_stale_ui_cannot_start_audio(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(voice.subprocess, "Popen") as spawn:
            self.assertEqual(voice.supervise(Path(directory)), 1)
            spawn.assert_not_called()

    def test_lost_ui_stops_audio(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(voice.subprocess, "Popen") as spawn:
            lease = Path(directory) / "alive"
            voice.refresh_lease(lease, voice.time.monotonic())
            spawn.return_value.poll.return_value = None
            with patch.object(voice.time, "sleep", side_effect=lambda _: lease.unlink()):
                voice.supervise(Path(directory), command=["fake-o5"])
            spawn.return_value.terminate.assert_called_once()
            spawn.return_value.wait.assert_called_once()

    def test_lease_rejects_expired_and_future_timestamps(self):
        with tempfile.TemporaryDirectory() as directory:
            lease = Path(directory) / "alive"
            now = voice.time.monotonic()
            voice.refresh_lease(lease, now + 20)
            self.assertFalse(voice.lease_alive(lease))
            voice.refresh_lease(lease, now - voice.LEASE_TIMEOUT)
            self.assertFalse(voice.lease_alive(lease))
            voice.refresh_lease(lease, now)
            self.assertTrue(voice.lease_alive(lease))

    def test_ready_event(self):
        from voice_session import transition
        self.assertEqual(transition("o5.session: state -> Initializing (等待 session.created)", "waiting"), "waiting")
        self.assertEqual(transition("o5.session: state -> Ready (会话就绪)", "waiting"), "ready")
