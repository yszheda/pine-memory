"""Bounded, read-only metadata lookup. Also runs on the board via SSH stdin."""
import re
import sqlite3
import unicodedata
from contextlib import closing
from functools import lru_cache
from pathlib import Path

DATABASE = Path("/root/.local/share/photo_voice_demo/captures.sqlite3")
MAX_ITEM_CHARS = 48
MAX_CHOICES = 5
RECENT_VIEW = "最近拍照记的物品"
RECENT_VIEW_EN = "recent photo item"
POINT_WIDTH, POINT_HEIGHT = 640, 480
ALIASES = {
    "earphones": "耳机", "earbud": "耳机", "black earbuds": "黑色耳机",
    "black headphones": "黑色耳机", "black earphones": "黑色耳机",
    "badge": "工牌", "id badge": "工牌", "employee badge": "工牌",
    "keys": "钥匙", "key": "钥匙", "house keys": "家门钥匙", "house key": "家门钥匙",
    "home keys": "家门钥匙", "home key": "家门钥匙",
    "car keys": "车钥匙", "car key": "车钥匙",
    "power bank": "充电宝", "powerbank": "充电宝", "portable charger": "充电宝", "移动电源": "充电宝",
    "mug": "杯子", "coffee mug": "杯子", "cup": "杯子", "马克杯": "杯子", "水杯": "杯子",
    "wallet": "钱包", "phone": "手机", "mobile phone": "手机", "glasses": "眼镜",
    "notebook": "笔记本", "charger": "充电器", "backpack": "背包",
    RECENT_VIEW_EN: RECENT_VIEW,
    "耳麦": "耳机", "airpods": "耳机", "headphones": "耳机", "earbuds": "耳机",
    "员工卡": "工牌", "工作证": "工牌", "胸卡": "工牌", "work badge": "工牌",
    "伞": "雨伞", "umbrella": "雨伞", "折叠伞": "折叠雨伞", "长柄伞": "长柄雨伞",
}
GENERIC_NAMES = {"耳机", "工牌", "雨伞"}
HAN = "[\u3400-\u9fff]"
HAN_SPACES = re.compile(f"(?<={HAN}) +| +(?={HAN})")


def token_pattern(text):
    # A named Latin item can follow or precede Chinese in the same sentence.
    # Require a word boundary elsewhere, so AirPodsCase does not match AirPods.
    pattern = " *".join(text) if text == "airpods" else re.escape(text)
    if re.fullmatch(r"\w", text[0]) and not re.fullmatch(HAN, text[0]):
        pattern = rf"(?:(?<!\w)|(?<={HAN})){pattern}"
    if re.fullmatch(r"\w", text[-1]) and not re.fullmatch(HAN, text[-1]):
        pattern += rf"(?:(?!\w)|(?={HAN}))"
    return pattern


ALIAS_PATTERN = re.compile("|".join(map(token_pattern, sorted(
    {*ALIASES, *GENERIC_NAMES}, key=lambda term: (-len(term), term)))))


def display_name(value):
    text = " ".join((value or "").split()).removeprefix("我的").strip()
    return re.sub(r"^my +", "", text, flags=re.I)


def replace_alias(match):
    alias = match[0]
    if alias.replace(" ", "") == "airpods":
        return ALIASES["airpods"]
    return ALIASES.get(alias, alias)


def canonical(value):
    text = " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())
    text = HAN_SPACES.sub("", text)
    text = ALIAS_PATTERN.sub(replace_alias, text)
    return HAN_SPACES.sub("", text)


def valid_name(name):
    return 0 < len(name) <= MAX_ITEM_CHARS and name.isprintable()


def choice_label(value):
    name = display_name(value)
    if valid_name(name):
        return name


def lookup(db, tables, item, before, limit, diverse=False):
    key = canonical(item)
    if not key:
        raise ValueError("invalid item")
    pattern = re.compile(token_pattern(key))

    @lru_cache(maxsize=128)
    def name_key(value):
        return canonical(display_name(value))

    db.create_function("pine_name_key", 1, name_key)
    db.create_function("pine_choice_label", 1, choice_label)
    db.create_function("pine_matches_key", 1, lambda text: bool(pattern.search(text)))
    db.create_function("pine_text_matches", 1, lambda text: bool(pattern.search(canonical(text))))
    db.create_function("pine_name_matches", 1, lambda name: bool(pattern.search(name_key(name))))

    queries = []
    named = []
    linked = {"view_links", "captures", "placements"} <= tables
    # A confirmed photo and its placement form one event with one photo cursor.
    # Match the actual item, never a nearby landmark in the location description.
    if linked:
        queries.append("""SELECT 'photo' kind,c.id,c.captured_at stamp,p.evidence source,
                          p.item name,p.item || ' · ' || p.location detail
                          FROM view_links v JOIN captures c ON c.id=v.capture_id
                          JOIN placements p ON p.id=v.placement_id WHERE pine_name_matches(p.item)""")
    if "placements" in tables:
        queries.append("""SELECT 'placement' kind, id, recorded_at stamp, evidence source,
                          substr(item,1,64) name, substr(location,1,180) detail
                          FROM placements WHERE pine_name_matches(item)""" +
                       (" AND id NOT IN (SELECT placement_id FROM view_links)" if linked else ""))
        named.append("SELECT item AS raw_name, recorded_at AS stamp FROM placements")
    if "captures" in tables:
        columns = {r[1] for r in db.execute("PRAGMA table_info(captures)")}
        source = "c.source" if "source" in columns else "'photo'"
        tags = "coalesce(c.tags,'')" if "tags" in columns else "''"
        sample = "''"
        sample_exists = "0"
        if "object_samples" in tables:
            matched_sample = "FROM object_samples s WHERE s.capture_id=c.id AND pine_name_matches(s.name)"
            sample = f"coalesce((SELECT group_concat(s.name,' ') {matched_sample}),'')"
            sample_exists = f"EXISTS (SELECT 1 {matched_sample})"
            named.append("""SELECT s.name AS raw_name, c.captured_at AS stamp
                            FROM object_samples s JOIN captures c ON c.id=s.capture_id""")
        queries.append(f"""SELECT 'photo' kind,c.id,c.captured_at stamp,{source} source,
            substr({sample},1,64) name,
            substr(trim(coalesce(c.description,'') || ' ' || {tags}),1,180) detail
            FROM captures c WHERE (pine_text_matches(c.description) OR pine_text_matches({tags})
            OR {sample_exists})""" +
            (" AND c.id NOT IN (SELECT capture_id FROM view_links)" if linked else ""))
    if not queries:
        return dict(item=item, status="unavailable")
    sql = ("WITH hits AS (" + " UNION ALL ".join(queries) +
           "), ordered AS (SELECT *,coalesce(julianday(stamp),0) t FROM hits) ")
    condition = ""
    params = []
    if before:
        kind, _, number = before.partition(":")
        if kind not in ("placement", "photo") or not number.isdecimal() or len(number)>18:
            raise ValueError("invalid cursor")
        anchor = db.execute(sql+"SELECT t,kind,id FROM ordered WHERE kind=? AND id=?",
                            (kind, int(number))).fetchone()
        if not anchor:
            return dict(item=item, status="anchor_missing")
        condition = " WHERE (t,kind,id)<(?,?,?)"
        params.extend(anchor)

    if named:
        names_sql = " UNION ALL ".join(named)
        matching = db.execute(f"""WITH names AS ({names_sql}), canonical_names AS (
            SELECT pine_name_key(raw_name) AS k, raw_name, stamp FROM names
        ) SELECT k, min(pine_choice_label(raw_name)) AS label, max(coalesce(julianday(stamp),0)) AS newest
          FROM canonical_names WHERE pine_matches_key(k) GROUP BY k
          ORDER BY k=? DESC, label IS NULL, newest DESC, k LIMIT ?""", (key, MAX_CHOICES + 2)).fetchall()
        exact_name = bool(matching and matching[0][0] == key)
        alternatives = [label for name, label, _ in matching if name != key]
        if len(alternatives) >= 2:
            labels = [label for label in alternatives if label is not None][:MAX_CHOICES]
            result = dict(item=item, status="ambiguous", choices=labels,
                          more_choices=len(alternatives)>len(labels), records=[], more=False)
            if exact_name:
                result["generic_record_present"] = True
            return result
        # Narrow selection of an explicitly named item, while broad aliases can
        # still retrieve a lone qualified name alongside the generic evidence.
        if exact_name and key not in GENERIC_NAMES:
            db.create_function("pine_name_matches", 1, lambda name: name_key(name) == key)

    rows = db.execute(sql+"SELECT kind,id,stamp,source,name,detail FROM ordered"+condition+
                      " ORDER BY t DESC,kind DESC,id DESC LIMIT ?", [*params,limit+1]).fetchall()
    # Voice needs both sources even when a burst of photos hides an older note.
    # Keep the newest first. Follow-ups anchor there so skipped photos remain reachable.
    if diverse and limit>1 and len(rows)>=limit and len({r[0] for r in rows[:limit]})==1:
        other=db.execute(sql+"SELECT kind,id,stamp,source,name,detail FROM ordered"+condition+
            (" AND " if condition else " WHERE ")+"kind<>? ORDER BY t DESC,id DESC LIMIT 1",
            [*params,rows[0][0]]).fetchone()
        if other:
            rows[limit-1]=other
    hits = []
    for kind, number, stamp, source, name, detail in rows[:limit]:
        row = dict(cursor=f"{kind}:{number}", kind=kind, time=stamp, source=source,
                   photo_id=number if kind=="photo" else None, name=name, detail=detail)
        if kind == "photo":
            row["evidence"] = source if source in ("confirmed_view","auto_view") else "photo_mention"
        hits.append(row)
    return dict(item=item, status="ok" if hits else ("no_earlier" if before else "not_found"),
                records=hits, more=len(rows)>limit)


def recent_view(db, tables, requested=RECENT_VIEW):
    """Resolve an unnamed reference to the last explicitly pinned scene only."""
    row = None
    if {"view_links", "captures", "placements"} <= tables:
        row = db.execute("""SELECT c.id,c.captured_at,p.item,p.location,p.evidence FROM view_links v
            JOIN captures c ON c.id=v.capture_id JOIN placements p ON p.id=v.placement_id
            ORDER BY v.placement_id DESC LIMIT 1""").fetchone()
    if not row:
        return dict(item=requested, status="not_found", records=[], more=False)
    number, stamp, name, place, evidence = row
    cursor = f"photo:{number}"
    earlier = lookup(db, tables, name, cursor, 1)
    record = dict(cursor=cursor, kind="photo", time=stamp, source=evidence,
                  photo_id=number, name=name, detail=f"{name} · {place}", evidence=evidence)
    return dict(item=name, requested=requested, status="ok", records=[record],
                more=bool(earlier.get("records")))


def add_photo_points(db, tables, results):
    if "view_links" not in tables:
        return
    columns = {column[1] for column in db.execute("PRAGMA table_info(view_links)")}
    if not {"capture_id", "target_x", "target_y"} <= columns:
        return
    records = [row for item in results for row in item.get("records", [])
               if row.get("photo_id") and row.get("evidence") in ("confirmed_view", "auto_view")]
    ids = sorted({row["photo_id"] for row in records})
    if not ids:
        return
    params = ",".join("?" for _ in ids)
    points = {n: dict(x=x, y=y, width=POINT_WIDTH, height=POINT_HEIGHT)
              for n, x, y in db.execute(f"SELECT capture_id,target_x,target_y FROM view_links WHERE capture_id IN ({params})", ids)
              if type(x) is int and type(y) is int and 0 <= x < POINT_WIDTH and 0 <= y < POINT_HEIGHT}
    for row in records:
        if row["photo_id"] in points:
            row["point"] = points[row["photo_id"]]


def query(items, cursors, limit=3, path=DATABASE, diverse=False):
    if not 1 <= len(items) <= 6 or not 1 <= limit <= 5:
        raise ValueError("invalid bounds")
    if cursors and len(cursors)!=len(items):
        raise ValueError("one cursor per item")
    names = [display_name(s) for s in items]
    if any(not valid_name(name) for name in names):
        raise ValueError("invalid item")
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables.intersection({"placements","captures"}):
            return dict(status="unavailable")
        results = [recent_view(db, tables, name) if canonical(name) == RECENT_VIEW and not anchor else
                   lookup(db,tables,name,anchor,limit,diverse)
                   for name,anchor in zip(names,cursors or [""]*len(names))]
        add_photo_points(db, tables, results)
        if "note_receipts" in tables:
            corrected = {cursor for (cursor,) in db.execute("SELECT supersedes FROM note_receipts WHERE supersedes IS NOT NULL")}
            for item in results:
                for record in item.get("records", []):
                    if record["cursor"] in corrected:
                        record["corrected"] = True
        if "pointing_views" in tables:
            for result in results:
                for record in result.get("records", []):
                    if record.get("evidence") == "auto_view":
                        record["detail"] += "（自动识别，未经本人核对）"
                    if record.get("evidence") not in ("confirmed_view","auto_view"):
                        continue
                    extra = db.execute("SELECT place_at FROM pointing_views WHERE capture_id=?",
                                       (record["photo_id"],)).fetchone()
                    if extra and extra[0]:
                        record["detail"] += "（物品和位置分开拍摄，位置图请在相机查看）"
    return dict(status="ok", warning="最后记录仅供寻找，无法确认现在的位置。照片可能只提到物品或记录移走。",
                results=results)


def safe_query(request, path=DATABASE):
    try:
        return query(**request, path=path)
    except (ValueError, TypeError, AttributeError):
        return dict(status="invalid_request")
    except (sqlite3.Error, OSError):
        return dict(status="unavailable")
