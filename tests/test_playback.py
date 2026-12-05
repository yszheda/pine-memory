import sys
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "photo_voice_demo"
sys.path.insert(0, str(APP))


class Playback(unittest.TestCase):
    def setUp(self):
        spec = spec_from_file_location("playback_main", APP / "main.py")
        self.main = module_from_spec(spec)
        maix = Mock()
        maix.app.need_exit.return_value = False
        with patch.dict(sys.modules, {"maix": maix}):
            spec.loader.exec_module(self.main)
        self.touch = Mock()
        self.enterContext(patch.object(self.main.subprocess, "run", return_value=Mock(
            returncode=0, stdout=b"audio")))
        self.player = self.enterContext(patch.object(self.main.subprocess, "Popen")).return_value

    def test_stop_requires_new_press(self):
        self.touch.read.side_effect = [(0, 0, value) for value in (True, True, False, True)]
        self.player.poll.return_value = None
        self.assertFalse(self.main.play_wav(b"wav", self.touch))
        self.assertEqual(self.touch.read.call_count, 4)
        self.player.terminate.assert_called_once()
        self.player.wait.assert_called_once()

    def test_natural_end(self):
        self.touch.read.return_value = (0, 0, False)
        self.player.poll.return_value = 0
        self.player.returncode = 0
        self.assertTrue(self.main.play_wav(b"wav", self.touch))
        self.player.terminate.assert_not_called()
