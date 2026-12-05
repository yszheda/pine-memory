import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import stream_wake
import one_pass_wake
import wake


class PointWakeListener(unittest.TestCase):
    def test_only_point_worker_status_sets_point_requested(self):
        process = Mock()
        process.poll.return_value = None
        with patch.object(wake, "Popen", return_value=process) as launch:
            listener = wake.WakeListener(allow_point=True)
        self.addCleanup(listener.close)
        self.assertIn("--listen-point", launch.call_args.args[0])
        self.assertIs(listener.point_requested, False)
        process.poll.return_value = wake.POINT_MATCH
        self.assertIs(listener.poll(), True)
        self.assertIs(listener.point_requested, True)
        process.poll.return_value = wake.MATCH
        self.assertIs(listener.poll(), True)
        self.assertIs(listener.point_requested, False)
        process.poll.return_value = 1
        self.assertIs(listener.poll(), False)
        self.assertIs(listener.point_requested, False)
        listener.close()
        self.assertIs(listener.poll(), False)

    def test_default_worker_cannot_report_a_point_wake(self):
        process = Mock()
        process.poll.return_value = wake.POINT_MATCH
        with patch.object(wake, "Popen", return_value=process) as launch:
            listener = wake.WakeListener()
        self.addCleanup(listener.close)
        self.assertIn("--listen", launch.call_args.args[0])
        self.assertFalse(listener.poll())
        self.assertFalse(listener.point_requested)

    def test_point_check_can_cold_start_but_has_a_hard_deadline(self):
        process = Mock()
        process.poll.return_value = None
        with patch.object(wake, "Popen", return_value=process):
            listener = wake.WakeListener(allow_point=True)
        self.addCleanup(listener.close)
        started = listener.check_at + 1
        with patch.object(wake.time, "monotonic", return_value=started), \
                patch.object(wake.os, "read", return_value=b"P"):
            self.assertFalse(listener.poll())
        self.assertTrue(listener.checking_point)
        with patch.object(wake.time, "monotonic", return_value=started + wake.HEARTBEAT_TIMEOUT + 1):
            self.assertFalse(listener.poll())
        self.assertTrue(listener.checking_point)
        process.terminate.assert_not_called()
        with patch.object(wake.time, "monotonic", return_value=started + wake.POINT_CHECK_TIMEOUT + 1):
            self.assertFalse(listener.poll())
        self.assertFalse(listener.checking_point)
        process.terminate.assert_called_once()

    def test_point_check_releases_when_worker_rejects_the_phrase(self):
        process = Mock()
        process.poll.return_value = None
        with patch.object(wake, "Popen", return_value=process):
            listener = wake.WakeListener(allow_point=True)
        self.addCleanup(listener.close)
        started = listener.check_at + 1
        with patch.object(wake.time, "monotonic", side_effect=[started, started + 1]), \
                patch.object(wake.os, "read", side_effect=[b"P11", b"1R1"]):
            self.assertFalse(listener.poll())
            self.assertTrue(listener.checking_point)
            self.assertFalse(listener.poll())
            self.assertFalse(listener.checking_point)

    def test_warm_worker_reuses_the_pid_and_gates_results_on_pause(self):
        process = Mock()
        process.poll.return_value = None
        pipes = {}

        def launch(*args, pass_fds, **kwargs):
            pipes["events"], pipes["control"] = (os.dup(fd) for fd in pass_fds)
            self.addCleanup(os.close, pipes["events"])
            self.addCleanup(os.close, pipes["control"])
            return process

        with patch.object(wake, "Popen", side_effect=launch) as factory:
            listener = wake.WakeListener(allow_point=True, warm_point=True)
            self.addCleanup(listener.close)
            self.assertEqual(os.read(pipes["control"], 1), b"L")
            os.write(pipes["events"], b"1T")
            self.assertTrue(listener.poll())
            self.assertTrue(listener.point_requested)
            self.assertFalse(listener.poll())
            listener.resume()
            self.assertEqual(os.read(pipes["control"], 1), b"L")
            os.write(pipes["events"], b"1TI")
            listener.pause()
            self.assertEqual(os.read(pipes["control"], 1), b"I")
            self.assertFalse(listener.poll())
            listener.resume()
            self.assertEqual(os.read(pipes["control"], 1), b"L")
            os.write(pipes["events"], b"1W")
            self.assertTrue(listener.poll())
            self.assertFalse(listener.point_requested)
            self.assertIs(listener._process, process)
            factory.assert_called_once()


class PointWakeUtterance(unittest.TestCase):
    def test_decoded_pronunciation_is_compared_as_a_complete_utterance(self):
        cue = "sōng guó bāng wǒ jì zhù zhè ge fàng zài zhè lǐ"
        self.assertTrue(stream_wake.exact_point_pronunciation(cue))
        self.assertTrue(stream_wake.exact_point_pronunciation(cue.replace("zhè ge", "zhèi ge")))
        self.assertFalse(stream_wake.exact_point_pronunciation(cue.removesuffix(" lǐ")))
        self.assertFalse(stream_wake.exact_point_pronunciation("bú yào shuō " + cue))
        self.assertFalse(stream_wake.exact_point_pronunciation(cue.replace("bāng", "bié bāng")))
        self.assertFalse(stream_wake.exact_point_pronunciation(cue + " cái guài"))
        self.assertFalse(stream_wake.exact_point_pronunciation(cue.replace("zài zhè lǐ", "zài nà lǐ")))

    def test_long_keyword_requires_all_phonemes_and_a_single_phrase(self):
        time = [index / 10 + (.3 if index >= 4 else 0) for index in range(24)]
        self.assertTrue(stream_wake.point_timing(time))
        self.assertFalse(stream_wake.point_timing(time[:-1]))
        self.assertFalse(stream_wake.point_timing(time[:12] + [t + .5 for t in time[12:]]))

    def test_single_pass_matches_only_complete_endpoints_and_never_a_partial(self):
        cue = "sōng guǒ bāng wǒ jì zhù zhè ge fàng zài zhè lǐ"
        model = Mock()
        model.is_ready.side_effect = [True, False, True]
        model.is_endpoint.side_effect = [False, True]
        model.get_result.return_value = cue + " cái guài"
        samples = MagicMock()
        (samples ** 2).mean.return_value = .1
        decoder = one_pass_wake.OnePass(model)
        self.assertIsNone(decoder.feed(samples))
        model.get_result.assert_not_called()
        self.assertIsNone(decoder.feed(samples))
        self.assertEqual(one_pass_wake.command(cue), stream_wake.POINT_KEYWORD)
        self.assertEqual(one_pass_wake.command("nǐ hǎo sōng guǒ"), stream_wake.WAKE_KEYWORD)
