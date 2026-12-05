import base64, io, json, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import memory_store, recall_image as album


class Album(unittest.TestCase):
    def test_local_and_mock_cloud(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with closing(memory_store.connect(root/"db")) as db, patch.multiple(
                    album, ALBUM=root/"album", KEY=root/"key"):
                args = (db, "2026-12-04", "2026-12-04")
                self.assertEqual(album.generate(*args)["status"], "empty")
                buf = io.BytesIO()
                Image.new("RGB", (80, 60), "blue").save(buf, "JPEG")
                for hour in range(8):
                    memory_store.save_capture(db, f"2026-12-04T{hour:02}:00:00+08:00", buf.getvalue())
                self.assertEqual(len(album.generate(*args)["frames"]), 6)
                self.assertEqual(album.generate(*args, cloud=True)["status"], "unconfigured")
                album.KEY.write_text("test")
                response = dict(data=[dict(b64_json=base64.b64encode(buf.getvalue()).decode())])
                with patch.object(album.ssl, "create_default_context"), patch.object(
                        album.request, "build_opener") as opener:
                    opener.return_value.open.return_value = io.BytesIO(json.dumps(response).encode())
                    self.assertEqual(album.generate(*args, cloud=True)["mode"], "ai")
                    self.assertIn(b"memory.jpg", opener.return_value.open.call_args.args[0].data)
                with Image.open(album.latest()) as im:
                    self.assertEqual(im.size, (640, 480))
