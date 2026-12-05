"""Local contact sheets and optional reference-based illustrations."""
import base64
import io
import json
import os
import ssl
import uuid
from datetime import date, timedelta
from pathlib import Path
from urllib import request

from PIL import Image, ImageDraw, ImageOps
import memory_store

ALBUM = memory_store.DATABASE.parent / "recollections"
KEY = Path("/root/.config/pineacam/image_api_key")


def latest():
    return max(ALBUM.glob("*.jpg"), key=lambda p: p.stat().st_mtime_ns, default=None)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def illustrate(sheet, style):
    # Only the selected contact sheet leaves the board. Strip original metadata.
    boundary = uuid.uuid4().hex
    prompt = ("根据参考拼图中的真实场景，按时间顺序创作一张横向生活回忆插画。"
              "保留主要物品与场景，不添加虚构事件，不画时间文字。风格为" + (style or "温暖手绘"))
    fields = {"model": os.getenv("PINEACAM_IMAGE_MODEL", "gpt-image-1"),
              "prompt": prompt, "size": "1536x1024", "n": "1"}
    body = io.BytesIO()
    for name, value in fields.items():
        body.write((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                    f'{value}\r\n').encode())
    body.write((f'--{boundary}\r\nContent-Disposition: form-data; name="image"; '
                'filename="memory.jpg"\r\nContent-Type: image/jpeg\r\n\r\n').encode())
    sheet.save(body, "JPEG", quality=95)
    body.write(f"\r\n--{boundary}--\r\n".encode())
    req = request.Request("https://api.openai.com/v1/images/edits", body.getvalue(), {
        "Authorization": "Bearer " + KEY.read_text().strip(),
        "Content-Type": "multipart/form-data; boundary=" + boundary})
    context = ssl.create_default_context(cafile="/etc/ssl/certs/ca-certificates.crt")
    client = request.build_opener(NoRedirect(), request.HTTPSHandler(context=context))
    with client.open(req, timeout=180) as response:
        encoded = json.load(response)["data"][0]["b64_json"]
    with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as im:
        return ImageOps.pad(im.convert("RGB"), (640, 480), color="#173230")


def generate(db, start, end, *, style="", cloud=False):
    if cloud and not KEY.is_file():
        return dict(status="unconfigured")
    stop = ((date.fromisoformat(end) + timedelta(days=1)).isoformat()
            if len(end) == 10 else end)
    rows = db.execute("""SELECT id,captured_at FROM captures
        WHERE captured_at>=? AND captured_at<? ORDER BY captured_at,id""", (start, stop)).fetchall()
    if not rows:
        return dict(status="empty")
    n = min(6, len(rows))
    selected = [rows[round(i * (len(rows)-1) / max(1, n-1))] for i in range(n)]
    cols = 1 if n == 1 else 2 if n <= 4 else 3
    height = 416 // ((n+cols-1) // cols)
    width = 624 // cols
    canvas = Image.new("RGB", (640, 480), "#173230")
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 16), "PINEACAM    /    " + start + "    -    " + end, fill="#fff5da")
    for i, (key, stamp) in enumerate(selected):
        data = db.execute("SELECT jpeg FROM captures WHERE id=?", (key,)).fetchone()[0]
        x, y = 12 + i % cols * width, 48 + i // cols * height
        with Image.open(io.BytesIO(data)) as im:
            canvas.paste(ImageOps.fit(im.convert("RGB"), (width-8, height-29)), (x, y))
        draw.text((x, y+height-24), stamp[:16].replace("T", " "), fill="#fff5da")
    if cloud:
        canvas = illustrate(canvas, style)
        ImageDraw.Draw(canvas).text((10, 456), "AI illustration", fill="white",
                                    stroke_width=1, stroke_fill="black")
    ALBUM.mkdir(parents=True, exist_ok=True, mode=0o700)
    ident = uuid.uuid4().hex
    result = dict(status="ok", id=ident, mode="ai" if cloud else "collage",
                  frames=[dict(r) for r in selected])
    (ALBUM / (ident+".json")).write_text(json.dumps(result))
    tmp = ALBUM / (ident+".tmp")
    canvas.save(tmp, "JPEG", quality=94)
    tmp.replace(ALBUM / (ident+".jpg"))
    return result
