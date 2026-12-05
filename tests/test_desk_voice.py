import io
import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import desk_voice
import voice_session as voice


class ObservationRequestTest(unittest.TestCase):
    def setUp(self):
        self.request = desk_voice.ObservationRequest()

    def test_pending_start_requires_confirmation_and_cannot_leak(self):
        self.assertFalse(desk_voice.ObservationRequest(hands_free=1).hands_free)
        self.assertEqual(self.request.submit("start")[0], 409)
        self.request.ready(True)
        self.assertEqual(self.request.submit("start")[1]["status"], "pending")
        self.assertIsNone(self.request.finish())
        self.request.ready(True)
        self.assertEqual(self.request.submit("start")[0], 409)

    def test_stop_latches_despite_start_cancellation_or_disconnect(self):
        self.request.ready(True)
        self.assertEqual(self.request.submit("stop")[1]["status"], "stop_locked")
        self.request.submit("start")
        self.assertEqual(self.request.submit("cancel")[1]["status"], "stop_locked")
        self.request.ready(False)
        self.assertEqual(self.request.finish(), "stop")

    def test_stale_button_cannot_confirm_a_new_start_request(self):
        self.request.ready(True)
        self.request.submit("start")
        _, old_revision = self.request.pending()
        self.request.submit("cancel")
        self.request.submit("start")
        _, revision = self.request.pending()
        self.assertNotEqual(revision, old_revision)
        self.assertFalse(self.request.confirm_start(old_revision))
        self.assertTrue(self.request.confirm_start(revision))
        self.assertEqual(self.request.finish(), "start")

    def test_authenticated_local_tool_accepts_only_the_action(self):
        handler = desk_voice.ObservationHandler.__new__(desk_voice.ObservationHandler)
        handler.path = "/desk_observation"
        handler.server = SimpleNamespace(authorization=b"Bearer session", observation=self.request)
        handler.reply = Mock()
        self.request.ready(True)

        def invoke(payload, authorization="Bearer session"):
            data = json.dumps(payload).encode()
            handler.headers = {"Authorization": authorization, "Content-Length": str(len(data))}
            handler.rfile = io.BytesIO(data)
            handler.do_POST()
            return handler.reply.call_args.args

        self.assertEqual(invoke({"action": "start"}, "Bearer stale")[0], 403)
        self.assertEqual(invoke({"action": "start", "extra": True})[0], 400)
        self.assertEqual(invoke({"action": ["start"]})[0], 400)
        self.assertEqual(invoke({"action": "start"})[1]["status"], "pending")
        self.assertIsNone(self.request.finish())

    def test_private_session_config_is_foreground_only_and_base_is_unmodified(self):
        original = {"foreground": {}, "tools": {"custom": {"http": [{"name": "other"}]}}}
        tool = {"name": desk_voice.TOOL_NAME, "foreground": True, "background": False}
        with tempfile.TemporaryDirectory() as folder:
            base, session = Path(folder) / "base.json", Path(folder) / "session.json"
            base.write_text(json.dumps(original))
            voice.session_config(base, session, observation_tool=tool)
            self.assertEqual(json.loads(base.read_text()), original)
            current = json.loads(session.read_text())
            self.assertEqual(current["tools"]["custom"]["http"], [{"name": "other"}, tool])
            self.assertIn("不要声称", current["foreground"]["taskPrompt"])


class ObservationDialogTest(unittest.TestCase):
    def simulate(self, *, hands_free=False, commands=None, tap=None, fault=None):
        now = [10.0]
        demo, app, process = Mock(), Mock(), Mock()
        observation = desk_voice.ObservationRequest(hands_free)
        demo.touch.read.side_effect = lambda: tap(now[0]) if tap else (0, 0, False)
        app.need_exit.side_effect = lambda: now[0] >= 16
        process.poll.side_effect = lambda: 1 if fault == "disconnect" and now[0] >= 12 else None
        events = []

        def sleep(interval):
            now[0] += interval
            if commands and len(commands) and now[0] >= commands[0][0]:
                _, command = commands.pop(0)
                observation.submit(command)

        with tempfile.TemporaryDirectory() as folder, patch.object(
                voice.time, "monotonic", side_effect=lambda: now[0]), patch.object(
                voice.time, "sleep", side_effect=sleep), patch.object(
                voice, "mic_active", side_effect=lambda _: not (fault == "mic" and 12 <= now[0] < 12.4)), patch.object(
                voice, "show_status", side_effect=lambda *args: events.append(args[2])):
            log = Path(folder) / "log"
            log.write_text("o5.session: state -> Ready\n")
            message = voice.wait_for_dialog(demo, Mock(), app, "probe", process,
                                           Path(folder) / "alive", log, 10.0, observation)
            return message, observation.finish(), events, now[0]

    def test_hands_free_start_after_four_second_countdown(self):
        message, result, labels, elapsed = self.simulate(hands_free=True, commands=[(10.1, "start")])
        self.assertEqual((message, result), ("语音已结束", "start"))
        self.assertIn("4 秒后开启桌面观察", labels)
        self.assertIn("1 秒后开启桌面观察", labels)
        self.assertGreaterEqual(elapsed, 14.1)

    def test_hands_free_can_cancel_by_voice_before_timeout(self):
        _, result, _, _ = self.simulate(hands_free=True, commands=[(10.1, "start"), (13.8, "cancel")])
        self.assertIsNone(result)

    def test_hands_free_refuses_to_start_after_mic_fault_or_disconnect(self):
        for fault in ("mic", "disconnect"):
            with self.subTest(fault=fault):
                _, result, _, _ = self.simulate(hands_free=True, commands=[(10.1, "start")], fault=fault)
                self.assertIsNone(result)

    def test_stop_requires_no_touch_and_survives_disconnect(self):
        message, result, labels, _ = self.simulate(commands=[(10.1, "stop")], fault="disconnect")
        self.assertEqual((message, result), ("语音连接已断开", "stop"))
        self.assertIn("已暂停 · 结束后不恢复", labels)

    def test_manual_start_requires_specific_button(self):
        command = [(10.1, "start")]
        _, result, _, _ = self.simulate(commands=command.copy())
        self.assertIsNone(result)
        _, result, _, _ = self.simulate(commands=command.copy(), tap=lambda now: (150, 362, now >= 11))
        self.assertEqual(result, "start")
        _, result, _, _ = self.simulate(commands=command.copy(), tap=lambda now: (350, 362, now >= 11))
        self.assertIsNone(result)

    def test_run_applies_on_ui_thread_after_shutting_down_audio(self):
        observation = desk_voice.ObservationRequest()
        steps = []

        class Demo:
            hands_free_desk = True
            draw = Mock()

            def set_desk_observation(self, enabled):
                steps.append(("apply", enabled))
                return "桌面观察已开启"

        @contextmanager
        def fake_tool(folder, *, hands_free):
            self.assertTrue(hands_free)
            yield observation

        def finish_dialog(*args):
            observation.ready(True)
            observation.submit("start")
            self.assertTrue(observation.confirm_start(observation.pending()[1]))
            return "语音已结束"

        def stop(*_):
            steps.append(("stop_audio",))
            return True

        maix = SimpleNamespace(app=SimpleNamespace(need_exit=lambda: False), image=Mock())
        with patch.dict(sys.modules, {"maix": maix}), patch.object(
                voice.desk_voice, "session_tool", fake_tool), patch.object(
                voice, "wait_for_dialog", finish_dialog), patch.object(
                voice, "start_unit"), patch.object(voice, "stop_unit", stop):
            self.assertEqual(voice.run(Demo()), "桌面观察已开启")
        self.assertEqual(steps, [("stop_audio",), ("apply", True)])

    def test_run_refuses_start_if_service_cleanup_fails(self):
        observation = desk_voice.ObservationRequest()

        class Demo:
            draw = Mock()
            set_desk_observation = Mock()

        @contextmanager
        def fake_tool(folder, *, hands_free):
            self.assertFalse(hands_free)
            yield observation

        def confirm(*_):
            observation.ready(True)
            observation.submit("start")
            observation.confirm_start(observation.pending()[1])
            return "语音已结束"

        maix = SimpleNamespace(app=SimpleNamespace(need_exit=lambda: False), image=Mock())
        with patch.dict(sys.modules, {"maix": maix}), patch.object(
                voice.desk_voice, "session_tool", fake_tool), patch.object(
                voice, "wait_for_dialog", confirm), patch.object(voice, "start_unit"), patch.object(
                voice, "stop_unit", side_effect=OSError):
            self.assertEqual(voice.run(Demo()), "语音服务尚未退出 · 桌面观察未开启")
        Demo.set_desk_observation.assert_not_called()

    def test_run_applies_locked_stop_on_ui_failure(self):
        observation = desk_voice.ObservationRequest()

        class Demo:
            draw = Mock()
            set_desk_observation = Mock(return_value="桌面观察已暂停")

        @contextmanager
        def fake_tool(folder, *, hands_free):
            yield observation

        def fail(*_):
            observation.ready(True)
            observation.submit("stop")
            raise RuntimeError

        maix = SimpleNamespace(app=SimpleNamespace(need_exit=lambda: False), image=Mock())
        with patch.dict(sys.modules, {"maix": maix}), patch.object(
                voice.desk_voice, "session_tool", fake_tool), patch.object(
                voice, "wait_for_dialog", fail), patch.object(voice, "start_unit"), patch.object(
                voice, "stop_unit", return_value=True):
            self.assertEqual(voice.run(Demo()), "桌面观察已暂停")
        Demo.set_desk_observation.assert_called_once_with(False)
