import base64
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import map_client
import memory_store
import poster


class PosterTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.album = self.root / "album"
        self.db = self.enterContext(closing(memory_store.connect(self.root / "captures.db")))

    def photo(self, stamp, color="darkred"):
        buffer = io.BytesIO()
        Image.new("RGB", (160, 120), color).save(buffer, "JPEG")
        return memory_store.save_capture(self.db, stamp, buffer.getvalue())

    def response(self, *, numbers=(1, 2), fenced=False):
        output = json.dumps({
            "title": "两段日常",
            "summary": "从早到晚留下了两张照片。",
            "photos": [{"number": number, "caption": f"场景 {number}"} for number in numbers],
        }, ensure_ascii=False)
        if fenced:
            fence = chr(96) * 3
            output = f"{fence}json\n{output}\n{fence}"
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": output}}]}).encode())

    def test_empty_period_makes_no_model_call(self):
        self.photo("2026-12-05T00:00:00+08:00")
        with patch.object(map_client, "post") as post:
            self.assertEqual(poster.generate(self.db, "2026-12-04", "2026-12-04", self.album)["status"], "empty")
            post.assert_not_called()
        self.assertFalse(self.album.exists())

    def test_model_selects_photos_and_poster_keeps_chronological_order(self):
        day = "2026-12-04"
        morning = self.photo(day + "T08:00:00+08:00")
        evening = self.photo(day + "T17:30:00+08:00", "darkgreen")
        self.photo("2026-12-05T08:00:00+08:00")
        font = Path(os.getenv("PINEACAM_POSTER_FONT") or poster.FONT)
        if not font.is_file():
            font = Path("/System/Library/Fonts/STHeiti Medium.ttc")
        if not font.is_file():
            self.skipTest("需要中文字体")
        with patch.dict(os.environ, {"PINEACAM_POSTER_FONT": str(font)}), patch.object(
                map_client, "post", return_value=self.response(numbers=(2, 1), fenced=True)) as post:
            result = poster.generate(self.db, day, day, self.album)
        self.assertEqual(result["mode"], "poster")
        self.assertEqual(result["title"], "两段日常")
        self.assertEqual([frame["id"] for frame in result["frames"]], [morning, evening])
        self.assertEqual([frame["caption"] for frame in result["frames"]], ["场景 1", "场景 2"])
        self.assertEqual(json.loads((self.album / (result["id"] + ".json")).read_text()), result)
        with Image.open(self.album / (result["id"] + ".jpg")) as image:
            self.assertEqual(image.size, (640, 480))
        route, payload, accept = post.call_args.args
        self.assertEqual((route, accept), ("/chat/completions", "application/json"))
        self.assertEqual(payload["model"], "MiniCPM-V-4.7-35B-A3B")
        content = payload["messages"][0]["content"]
        with Image.open(io.BytesIO(base64.b64decode(content[1]["image_url"]["url"].split(",", 1)[1]))) as sheet:
            self.assertEqual(sheet.size, (640, 248))
            self.assertFalse(sheet.getexif())

    def test_out_of_range_duplicate_or_non_integer_selection_is_rejected(self):
        stamp = "2026-12-04T08:00:00+08:00"
        self.photo(stamp)
        self.photo(stamp)
        for numbers in ((1, 3), (1, 1), (True,), ()):
            with self.subTest(numbers=numbers), patch.object(
                    map_client, "post", return_value=self.response(numbers=numbers)):
                with self.assertRaisesRegex(map_client.MapError, "未返回有效"):
                    poster.generate(self.db, "2026-12-04", "2026-12-04", self.album)
        self.assertFalse(self.album.exists())

    def test_candidate_sampling_covers_quiet_period_after_burst(self):
        start, stop = "2026-12-04", "2026-12-05"
        for minute in range(12):
            self.photo(f"{start}T09:{minute:02}:00+08:00")
        quiet = self.photo(f"{start}T15:00:00+08:00")
        last = self.photo(f"{start}T22:00:00+08:00")
        sampled = [row["id"] for row in poster.sample_rows(self.db, start, stop)]
        self.assertLessEqual(len(sampled), poster.CANDIDATE_LIMIT)
        self.assertIn(quiet, sampled)
        self.assertEqual(sampled[-1], last)
