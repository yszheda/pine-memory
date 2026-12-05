"""Explicit live MAP test. Only generated drawings enter the isolated database."""
import io, sys, tempfile, time, shutil
from pathlib import Path
from contextlib import closing
sys.path.insert(0, "/maixapp/apps/photo_voice_demo")
from PIL import Image, ImageDraw
import memory_store, memory_dialog, recall_image

with tempfile.TemporaryDirectory(dir="/root") as folder:
    root = Path(folder)
    memory_store.DATABASE = root / "test.db"
    recall_image.ALBUM = root / "album"
    with closing(memory_store.connect()) as db:
        for i, sky in enumerate(["#ffe2a4","#94ccdc","#e58f71","#252f5c"]):
            im = Image.new("RGB",(640,480),sky)
            pen = ImageDraw.Draw(im)
            x = 110+i*120
            pen.ellipse((x,85,x+85,170),fill="#fff4bc")
            pen.polygon([(0,330),(180,190),(380,330),(500,215),(640,310),(640,480),(0,480)],fill="#26645f")
            pen.rectangle((275,320,385,405),fill="#fff3cf")
            pen.polygon([(250,320),(330,251),(410,320)],fill="#bd4838")
            pen.rectangle((314,354,346,405),fill="#533c34")
            buf = io.BytesIO()
            im.save(buf,"JPEG")
            memory_store.save_capture(db,f"2026-01-01T{8+i*4:02d}:00:00+08:00",buf.getvalue())
    import poster
    result = memory_dialog.dispatch("/album",dict(start="2026-01-01",end="2026-01-01",mode="poster",cloud_confirmed=True))
    assert result["status"] == "submitted"
    try:
        result = memory_dialog._job.result(180)
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,"code",None),type(exc.__cause__).__name__)
        sys.exit(1)
    print(result)
    assert result["status"] == "ok"
    path = recall_image.latest()
    assert path.with_suffix(".json").is_file()
    with Image.open(path) as im:
        assert im.size == (640,480)
    shutil.copyfile(path,"/root/pineacam-synthetic-preview.jpg")
