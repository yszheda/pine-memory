import json
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import configure_voice as config
import memory_dialog as dialog


class Dialog(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(dialog.memory_store, "DATABASE", Path(root)/"test.db"))

    def test_restart(self):
        with patch.object(dialog, "_job", None):
            self.assertEqual(dialog.dispatch("/album_status", {})["status"], "idle")
            dialog.latest_status(dict(status="running", start="yesterday"))
            self.assertEqual(dialog.dispatch("/album_status", {})["status"], "interrupted")
            dialog.latest_status(dict(status="ok", id="old"))
            self.assertEqual(dialog.dispatch("/album_status", {})["id"], "old")

    def test_job(self):
        release = Event()
        def work(start, end, style, mode):
            release.wait(3)
            return dict(status="ok", mode=mode)
        args = dict(start="yesterday", end="today")
        with patch.object(dialog, "render", work), patch.object(dialog, "_job", None):
            try:
                self.assertEqual(dialog.dispatch("/album", args)["status"], "submitted")
                self.assertEqual(dialog.dispatch("/album", args)["status"], "busy")
                self.assertEqual(dialog.dispatch("/album_status", {})["status"], "running")
            finally:
                release.set()
            dialog._job.result(3)
            self.assertEqual(dialog.dispatch("/album_status", {})["mode"], "collage")
            with self.assertRaises(ValueError):
                dialog.dispatch("/album", dict(args, cloud_confirmed="false"))

    def test_poster_consent(self):
        args = dict(start="today", end="today", mode="poster")
        with patch.object(dialog, "_job", None), patch.object(dialog, "render", return_value={"status":"ok"}) as render:
            self.assertEqual(dialog.dispatch("/album", args)["provider"], "ModelBest")
            render.assert_not_called()
            self.assertEqual(dialog.dispatch("/album", dict(args, cloud_confirmed=True))["status"], "submitted")
            dialog._job.result(3)
            self.assertEqual(render.call_args.args[-1], "poster")

    def test_config(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            cfg = p / "config"
            cfg.write_text('{"foreground":{"taskPrompt":"原提示"}}')
            with patch.multiple(config, CONFIG=cfg, TOKEN_FILE=p/"token", KEY_FILE=p/"key"):
                config.configure()
                before = json.loads(cfg.read_text())
                config.configure()
                self.assertEqual(before, json.loads(cfg.read_text()))
                self.assertTrue(before["foreground"]["taskPrompt"].startswith("原提示"))
                self.assertEqual(len(before["tools"]["custom"]["http"]), 8)
