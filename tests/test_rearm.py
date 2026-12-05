import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"photo_voice_demo"))
import wake


class Rearm(unittest.TestCase):
    def test_retry_and_only_explicit_match_connects(self):
        first, second = Mock(), Mock(pid=22)
        first.poll.return_value = 0
        second.poll.return_value = None
        with (
            patch.object(wake, "Popen", side_effect=[first, second]),
            patch.object(wake.os, "read", return_value=b"1"),
            patch.object(wake.time, "monotonic", return_value=1) as clock,
        ):
            listener = wake.WakeListener()
            self.assertFalse(listener.ready)
            clock.return_value = 4
            self.assertFalse(listener.poll())
            self.assertTrue(listener.ready)
            second.poll.return_value = wake.MATCH
            self.assertTrue(listener.poll())
            listener.close()

    def test_restarts_after_existing_audio_stream_stalls(self):
        first, replacement = Mock(), Mock()
        first.poll.return_value = None
        replacement.poll.return_value = None
        with (
            patch.object(wake, "Popen", side_effect=[first, replacement]) as spawn,
            patch.object(wake.os, "read", side_effect=[b"1", BlockingIOError(), BlockingIOError()]),
            patch.object(wake.time, "monotonic", return_value=1) as clock,
        ):
            listener = wake.WakeListener()
            self.assertTrue(listener.ready)
            clock.return_value = 1 + wake.HEARTBEAT_TIMEOUT + 1
            self.assertFalse(listener.poll())
            self.assertFalse(listener.ready)
            first.terminate.assert_called_once()
            clock.return_value += 3
            self.assertFalse(listener.poll())
            self.assertEqual(spawn.call_count, 2)
            listener.close()
            self.assertFalse(listener.poll())
            self.assertEqual(spawn.call_count, 2)


class MicrophoneLayout(unittest.TestCase):
    def test_one_second_keeps_pitch(self):
        import numpy as np
        import stream_wake
        tone = (6000 * np.sin(2 * np.pi * 1000 * np.arange(16000) / 16000)).astype("<i2")
        raw = np.zeros((16000, 4), dtype="<i2")
        raw[:, 0] = tone
        raw[:, 1] = tone // 2
        decoded = stream_wake.mono(raw.tobytes(), np)
        self.assertEqual(len(decoded), 16000)
        self.assertEqual(np.argmax(abs(np.fft.rfft(decoded))), 1000)

    def test_rejects_keyword_tokens_spliced_across_words(self):
        from stream_wake import uninterrupted

        self.assertTrue(uninterrupted([0, .12, .32, .36, .52, .68, .84, .88]))
        self.assertFalse(uninterrupted([0, .12, .32, .40, .68, 1.0, 1.36, 1.40]))
        self.assertFalse(uninterrupted([.64, .68, .84, .92, 1.92, 1.96, 2.12, 2.16]))
        self.assertFalse(uninterrupted([]))
