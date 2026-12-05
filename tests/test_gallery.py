import json
import os
from pathlib import Path
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))

import gallery
import memory_store


class GalleryTests(unittest.TestCase):
    def setUp(self):
        self.album = Path(self.enterContext(tempfile.TemporaryDirectory())) / "recollections"
        self.db = self.enterContext(closing(memory_store.connect(Path(":memory:"))))

    def save_image(self, name, seconds=0, metadata=None):
        self.album.mkdir(exist_ok=True)
        path = self.album / f"{name}.jpg"
        path.touch()
        os.utime(path, (seconds, seconds))
        if metadata is not None:
            path.with_suffix(".json").write_text(json.dumps(metadata, ensure_ascii=False))
        return path

    def test_missing_and_empty_album(self):
        self.assertEqual(gallery.album_page(self.album, 0), ([], False))
        self.album.mkdir()
        self.assertEqual(gallery.album_page(self.album, 0), ([], False))

    def test_pagination_with_legacy_image_and_unfinished_metadata(self):
        for i in range(12):
            self.save_image(str(i), i)
        (self.album / "pending.json").write_text("{}")
        (self.album / "unfinished.tmp").write_bytes(b"partial image")
        for page, names, more in (
            (0, ["11", "10", "9", "8", "7"], True),
            (1, ["6", "5", "4", "3", "2"], True),
            (2, ["1", "0"], False),
        ):
            entries, has_next = gallery.album_page(self.album, page)
            self.assertEqual([entry.path.stem for entry in entries], names)
            self.assertEqual(has_next, more)
            self.assertTrue(all(entry.title == "回忆图" and not entry.frames for entry in entries))

    def test_original_sources_of_poster_collage_and_illustration(self):
        morning = memory_store.save_capture(self.db, "2026-12-04T08:00:00+08:00", b"morning")
        evening = memory_store.save_capture(self.db, "2026-12-04T17:00:00+08:00", b"evening")
        poster = self.save_image("poster", metadata={
            "mode": "poster", "title": "一天的记忆",
            "frames": [
                {"id": morning, "captured_at": "2026-12-04T08:00:00+08:00", "caption": "晨间"},
                {"id": 99, "captured_at": "2026-12-04T12:00:00+08:00", "caption": "原图已丢失"},
                {"id": evening, "captured_at": "2026-12-04T17:00:00+08:00", "caption": "傍晚"},
            ],
        })
        entry = gallery.load_entry(poster)
        self.assertEqual(entry.title, "一天的记忆")
        originals = gallery.original_rows(self.db, entry.frames)
        self.assertEqual(list(originals), [morning, evening])
        self.assertEqual([(frame.id, frame.caption) for frame in entry.frames],
                         [(morning, "晨间"), (99, "原图已丢失"), (evening, "傍晚")])
        for mode, label in (("collage", "本地拼图"), ("ai", "AI 插画")):
            path = self.save_image(mode, metadata={"mode": mode, "frames": [
                {"id": evening, "captured_at": "2026-12-04T17:00:00+08:00"},
                {"id": morning, "time": "2026-12-04T08:00:00+08:00"},
            ]})
            entry = gallery.load_entry(path)
            self.assertEqual(entry.title, label)
            self.assertEqual([frame.id for frame in entry.frames], [evening, morning])
            self.assertEqual(entry.frames[1].captured_at, "2026-12-04T08:00:00+08:00")

    def test_corrupt_sidecar_and_invalid_frame_ids(self):
        path = self.save_image("corrupt")
        path.with_suffix(".json").write_text("{")
        self.assertEqual(gallery.load_entry(path).frames, ())
        path = self.save_image("mixed", metadata={"title": [], "frames": [
            {"id": None}, {"id": True}, {"id": -1}, {"id": 2**63},
            {"id": 1, "caption": {}}, {"id": 1, "caption": "重复"}, None,
        ]})
        entry = gallery.load_entry(path)
        self.assertEqual(entry.title, "回忆图")
        self.assertEqual([(frame.id, frame.caption) for frame in entry.frames], [(1, "")])
        self.assertEqual(gallery.original_rows(self.db, ()), {})

    def test_touch_flow_from_second_album_page_to_original(self):
        capture = memory_store.save_capture(self.db, "2026-12-04T08:00:00+08:00", b"original")
        older = self.save_image("earlier", metadata={
            "mode": "poster", "title": "早上的回忆",
            "frames": [{"id": capture, "caption": "早饭"}],
        })
        for index in range(5):
            self.save_image(f"newer{index}", index + 1)
        app = SimpleNamespace(need_exit=lambda: False)
        maix = SimpleNamespace(app=app, image=Mock())
        recall = SimpleNamespace(ALBUM=self.album)
        observation = SimpleNamespace(OBJECT_NAMES={}, center_object=Mock(),
                                      decode_photo=Mock(), jpeg_bytes=Mock())
        spec = spec_from_file_location("test_gallery_history_ui", Path(gallery.__file__).with_name("history_ui.py"))
        module = module_from_spec(spec)
        with patch.dict(sys.modules, {"maix": maix, "observation": observation, "recall_image": recall}):
            spec.loader.exec_module(module)
            ui = module.HistoryUI(Mock())
            ui.screen = Mock(side_effect=[
                3,  # Open album from history.
                6,  # Next album page.
                1,  # Open the older image.
                2,  # View source photos.
                1,  # Open its first source.
                0,  # Return to the album image from source list.
                0,  # Return to the album page.
                0,  # Return to history.
                0,  # Return to viewfinder.
            ])
            ui.detail = Mock()
            ui.browse(self.db)
            self.assertTrue(ui.screen.call_args_list[0].args[1][2][0].startswith(f"#{capture}  "))
        self.assertEqual(ui.detail.call_args.args[1]["id"], capture)
        maix.image.load.assert_called_once_with(str(older))
        self.assertEqual(ui.screen.call_args_list[7].args[0], "回忆图 · 第 2 页")
