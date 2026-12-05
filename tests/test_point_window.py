import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import point_window


class PointWindowTest(unittest.TestCase):
    def test_rejected_verification_releases_frozen_frames(self):
        window = point_window.Window()
        old, fresh = Mock(), Mock()
        with patch.object(point_window.time, "monotonic", side_effect=[0, .5, 1]):
            window.add(old)
            window.add(fresh, checking=True)
            self.assertIsNotNone(window.held_at)
            self.assertIs(window.frames[0][2], old.copy.return_value)
            window.add(fresh, checking=False)
        self.assertIsNone(window.held_at)
        self.assertEqual([row[2] for row in window.frames], [fresh.copy.return_value])

    def test_expired_verification_cannot_release_an_old_frame(self):
        window = point_window.Window()
        frame = Mock()
        with patch.object(point_window.time, "monotonic", side_effect=[0, .5, 31]):
            window.add(frame)
            window.add(frame, checking=True)
            self.assertIsNone(window.take())
        self.assertIsNone(window.held_at)
        self.assertFalse(window.frames)
