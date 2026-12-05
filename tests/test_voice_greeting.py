import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import voice_greeting


class VoiceGreetingTests(unittest.TestCase):
    def test_prepare_installs_a_private_audio_file(self):
        def convert(args, **kwargs):
            self.assertEqual(kwargs["input"], b"tts")
            with wave.open(args[-1], "w") as wav:
                wav.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
                wav.writeframes(b"\0" * 400)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "greeting.wav"
            map_client = Mock()
            map_client.synthesize.return_value = b"tts"
            with patch.dict(sys.modules, {"map_client": map_client}), patch.object(
                    voice_greeting.subprocess, "run", side_effect=convert):
                voice_greeting.prepare(path)
            map_client.synthesize.assert_called_once_with(voice_greeting.GREETING)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(path.parent.iterdir()), [path])
            with wave.open(str(path)) as wav:
                self.assertEqual((wav.getnchannels(), wav.getframerate()), (2, 48000))

    def test_tapping_stops_the_acknowledgment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "greeting.wav"
            path.touch()
            ui, app = Mock(), Mock()
            ui.touch.read.side_effect = [(0, 0, False), (0, 0, True)]
            app.need_exit.return_value = False
            with patch.object(voice_greeting.subprocess, "Popen") as spawn:
                spawn.return_value.poll.return_value = None
                self.assertFalse(voice_greeting.play(ui, app, path))
                spawn.return_value.terminate.assert_called_once()
                self.assertEqual(spawn.call_args.args[0][-1], os.fspath(path))
