"""Bounded background rendering so O5 can continue the conversation."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
from threading import Lock
import json
import memory_store

_pool = ThreadPoolExecutor(max_workers=1)
_lock = Lock()
_job = None


def boundary(value):
    if not isinstance(value, str):
        raise ValueError()
    if value in ("today", "yesterday"):
        return (date.today() - timedelta(days=int(value == "yesterday"))).isoformat()
    if len(value) == 10:
        return date.fromisoformat(value).isoformat()
    dt = datetime.fromisoformat(value)
    if dt.tzinfo:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.isoformat()


def render(start, end, style, mode):
    import recall_image
    with closing(memory_store.connect()) as db:
        if mode == "poster":
            import poster
            result = poster.generate(db, start, end, recall_image.ALBUM)
        else:
            result = recall_image.generate(db, start, end, style=style, cloud=mode == "illustration")
    return {k: result[k] for k in ("status", "id", "mode", "title", "summary")
            if k in result and isinstance(result[k], (str, int))}


def latest_status(value=None):
    """Only the last request is retained. Never replay uploads after a restart."""
    with closing(memory_store.connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS album_status (
            id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)""")
        if value is not None:
            db.execute("INSERT OR REPLACE INTO album_status VALUES(1,?)",
                       (json.dumps(value, ensure_ascii=False),))
            return value
        row = db.execute("SELECT payload FROM album_status WHERE id=1").fetchone()
        return json.loads(row[0]) if row else dict(status="idle")


def finish(request, style):
    try:
        result = render(request["start"], request["end"], style, request["mode"])
    except Exception as exc:
        print("Album:", type(exc).__name__, flush=True)
        result = dict(status="failed", message="请检查照片、网络、模型权限和存储空间")
    return latest_status({**request, **result})


def dispatch(path, args):
    global _job
    if path == "/album_status":
        with _lock:
            active = _job is not None and not _job.done()
            result = latest_status()
            if result["status"] == "running" and not active:
                return latest_status({**result, "status": "interrupted"})
            return result
    start, end = boundary(args.get("start")), boundary(args.get("end"))
    stop = ((date.fromisoformat(end) + timedelta(days=1)).isoformat()
            if len(end) == 10 else end)
    if start >= stop:
        raise ValueError()
    if path == "/events":
        import wear
        with closing(memory_store.connect()) as db:
            return dict(events=[dict(r) for r in wear.list_events(db, start, stop)])
    style = args.get("style", "")
    cloud = args.get("cloud_confirmed", False)
    if type(cloud) is not bool or not isinstance(style, str) or len(style) > 200:
        raise ValueError()
    mode = args.get("mode", "collage")
    if mode not in ("poster", "collage", "illustration"):
        raise ValueError()
    if mode != "collage" and not cloud:
        return dict(status="confirmation_required", provider="ModelBest" if mode == "poster" else "OpenAI")
    with _lock:
        if _job is not None and not _job.done():
            return dict(status="busy")
        request = latest_status(dict(status="running", start=start, end=end, mode=mode,
                                     submitted_at=datetime.now().astimezone().isoformat(timespec="seconds")))
        _job = _pool.submit(finish, request, style)
    return dict(status="submitted")
