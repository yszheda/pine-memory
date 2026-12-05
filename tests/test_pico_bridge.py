import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import pico_bridge as bridge


RESULTS = {"status": "ok", "results": [
    {"item": "耳机", "status": "ok", "records": [
        {"kind": "photo", "time": "2026-12-04T19:00:00+08:00", "source": "manual", "detail": "桌面上",
         "photo_id": 42, "cursor": "photo:42", "jpeg": "PRIVATE_IMAGE"},
        {"kind": "placement", "time": "2026-12-03T18:00:00+08:00", "source": "spoken",
         "detail": "红色工具箱内", "cursor": "placement:7"},
    ]},
    {"item": "雨伞", "status": "no_earlier", "records": []},
]}


class TestPicoBridge(unittest.TestCase):
    def test_filter_and_citations(self):
        safe = bridge.sanitize("耳机上次放在哪里？", RESULTS)
        self.assertNotIn("PRIVATE_IMAGE", repr(safe))
        result = bridge.render([[{"index": 2, "detail": "invented-location"}], []], safe["results"])
        self.assertEqual(result["backend"], "picoclaw")
        self.assertNotIn("invented-location", result["answer"])
        self.assertLess(result["answer"].index("#42"), result["answer"].index("红色工具箱内"))
        self.assertIn("没有更早的匹配记录", result["answer"])
        self.assertEqual([r["cursor"] for r in result["selected"][0]], ["photo:42", "placement:7"])

    def test_reject_invalid_output(self):
        data = bridge.sanitize("耳机", RESULTS)
        for output in [[[3], []], [[1, 1], []], [[True], []], [[1]], [[1], [1]]]:
            with self.subTest(output=output), self.assertRaises(ValueError):
                bridge.render(output, data["results"])

    def test_no_key_or_timeout(self):
        with patch.object(bridge, "PICO", Path("/nonexistent")):
            self.assertEqual(bridge.answer("耳机", RESULTS)["status"], "unconfigured")
        with (patch.object(bridge, "PICO") as binary, patch.object(bridge, "KEY_FILE") as key,
              patch.object(bridge, "run_pico", side_effect=subprocess.TimeoutExpired("picoclaw", 12))):
            binary.is_file.return_value = True
            key.is_file.return_value = True
            key.read_text.return_value = "dummy"
            self.assertEqual(bridge.answer("耳机", RESULTS), {"status": "timeout", "backend": "none"})


if __name__ == "__main__":
    unittest.main()
