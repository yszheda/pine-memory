import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import wake


class WakeExit(unittest.TestCase):
    def test_closed_preview_pipe_exits_cleanly(self):
        reader, writer = os.pipe()
        os.close(reader)
        self.addCleanup(os.close, writer)
        with patch.dict(os.environ, PINE_WAKE_FD=str(writer)):
            with self.assertRaises(SystemExit) as stopped:
                wake.heartbeat()
            self.assertEqual(stopped.exception.code, 0)
