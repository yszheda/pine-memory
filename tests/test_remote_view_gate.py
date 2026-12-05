import unittest

from probe_remote_view_gate import LabFrameGate


class RemoteViewGate(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.gate = LabFrameGate(lambda: self.now)

    def test_read_must_start_after_request_and_only_uploads_once(self):
        self.assertIsNone(self.gate.queue("turn", "any"))
        old = self.gate.before_camera_read()
        token = self.gate.authorize_one("turn")
        self.assertIsNone(self.gate.queue("other", token))
        self.assertIsNone(self.gate.queue("turn", token, blocked=True))
        request = self.gate.queue("turn", token)
        self.assertIsNone(self.gate.frame_ready(old, b"old"))
        self.assertIs(self.gate.before_camera_read(), request)
        self.assertEqual(self.gate.frame_ready(request, b"new"), b"new")
        self.assertTrue(self.gate.before_upload(request))
        self.assertFalse(self.gate.before_upload(request))
        self.assertIsNone(self.gate.queue("turn", token))
        self.now = 7
        self.assertTrue(self.gate.finish(request))
        self.assertFalse(self.gate.finish(request))

    def test_a_frame_over_the_deadline_is_discarded(self):
        request = self.gate.queue("turn", self.gate.authorize_one("turn"))
        self.assertIs(self.gate.before_camera_read(), request)
        self.now = 3
        self.assertIsNone(self.gate.frame_ready(request, b"expired"))
        self.assertFalse(self.gate.before_upload(request))

    def test_revocation_and_new_turn_discard_late_results(self):
        request = self.gate.queue("turn", self.gate.authorize_one("turn"))
        self.assertIs(self.gate.before_camera_read(), request)
        self.assertEqual(self.gate.frame_ready(request, b"new"), b"new")
        self.assertTrue(self.gate.before_upload(request))
        self.gate.revoke()
        self.assertFalse(self.gate.finish(request))
        newer = self.gate.queue("next", self.gate.authorize_one("next"))
        self.assertIs(self.gate.before_camera_read(), newer)
        self.assertIsNone(self.gate.frame_ready(request, b"old"))

    def test_busy_or_screen_off_revokes_the_inflight_frame(self):
        token = self.gate.authorize_one("turn")
        request = self.gate.queue("turn", token)
        self.assertIs(self.gate.before_camera_read(), request)
        self.gate.set_available(False)
        self.assertIsNone(self.gate.frame_ready(request, b"late"))
        self.assertIsNone(self.gate.authorize_one("turn"))
        self.gate.set_available(True)
        self.assertIsNone(self.gate.queue("turn", token))
