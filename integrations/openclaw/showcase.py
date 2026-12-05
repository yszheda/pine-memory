"""Project a single private session on this Mac. Offline mode never starts a model."""
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import tempfile
import threading
import time
import unicodedata
import webbrowser

import checklist
import english
import notes

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "screen"
PHOTO_REFERENCE = re.compile(
    r"(?:#\s*|(?<![a-z0-9_])photo\s*:\s*|(?:照片|原图|图片|图)\s*(?:\(\s*)?"
    r"(?:(?:编号|序号|号)\s*(?:为|是|:)?\s*)?(?:第\s*)?)([0-9]+)(?![0-9年:/-])", re.IGNORECASE
)
PHOTO_ATTRIBUTION = re.compile(
    rf"(?:照片|原图|图片|图)?{PHOTO_REFERENCE.pattern}(?:中|里|的)?(?:显示|提到了?|拍(?:摄)?到)", re.I
)
PRIVATE_TEXT = re.compile(r"</?(?:think(?:ing)?|analysis|reasoning)\b|\x1b|\bNO_REPLY\b", re.I)
CURRENT_CLAIM = re.compile(
    r"(?:还|仍)在|(?:现在|当前|目前|此刻|仍然|依然|肯定|一定)[^，。；\n]{0,8}(?:在|放|位于)"
    r"|(?:现在|当前|目前|此刻|现)(?:的)?(?:存放|所在)?位置\s*(?:是|为|在|[:：])"
)
UNCERTAINTY = re.compile(r"可能|也许|是否|无法|不能|不一定|不保证|不清楚|不确定")
HISTORICAL = re.compile(r"当时|拍摄时|记录时|上次记录|(?:历史|最后一次|最后|最近|最新)记录")
HISTORY_WORDING = re.compile(r"(?:目前|现在|当前)(?=(?:只|仅)?(?:在(?:历史)?记录[里中]|记录到|查到))")
CLAUSES = re.compile(r"[，。；！？,;!?\n]+")
EVIDENCE_SENTENCES = re.compile(r"(?:\([^()\n]*\)|[^()。；！？;!?\n])+|[()]")
EVIDENCE_PARTS = re.compile(r"(?:\([^()\n]*\)|[^(),])+|[()]")
AUTO_VIEW_NOTE = "（自动识别，未经本人核对）"
SOURCE_FIELD = re.compile(
    r"(?P<confirmed_view>(?:本人|用户|机主|经本人|经|已)确认(?:的(?:历史)?位置)?|确认记录|confirmed_view)"
    r"|(?P<spoken>口述|spoken)"
    r"|(?P<auto_view>自动识别|auto_view)"
    r"|(?P<photo_mention>(?:普通)?照片(?:的)?(?:描述|提及|说明)|普通照片|描述|提及|photo_mention)", re.I
)
EVIDENCE_CONTEXT = r"(?:最近一次|最后一次|上一次|上次|最后|最近|最新|曾经|当时|之前|拍摄时|记录时|历史|记录|线索|结果|显示|写着|提到了?|到的|根据|参照|见|的|中|里|据|按|说){0,5}"
LOCATION_WORD = r"(?:就在|放在|位于|在|位置(?:是|为|在)?)?"
HISTORY_REMINDER = re.compile(
    r"(?:以上|上述|这些)(?:均|都)?(?:是|为|属于)(?:当时的|以前的|历史)?(?:记录|线索)"
    r"|(?:这些)?物品可能(?:已经|已)?(?:移动|挪动|换(?:了)?位置)"
    r"|(?:无法|不能)(?:据此)?(?:确认|判断)(?:物品)?(?:现在|当前|目前)(?:的)?位置"
    r"|(?:以上|上述|历史记录|这些线索)?仅供(?:寻找)?参考"
)


def query_clarification(items):
    lines = []
    for (name, status), item in items.items():
        if status == "ambiguous":
            choices = "、".join(item.get("choices", []))
            lines.append(f"你指的是哪一件{name}？" + (f"可以选{choices}。" if choices else "请说得更具体一点。"))
        elif status == "no_earlier":
            lines.append(f"没有查到{name}的更早记录。")
        else:
            lines.append(f"没有查到{name}的记录。")
    return "\n".join(lines)


def compact(text):
    return re.sub(r'[\s*"「」“”]', "", unicodedata.normalize("NFKC", text))


def matches_query_status(clause, name, status, item):
    name = compact(name)
    labelled = clause.startswith(name + ":")
    clause = clause.removeprefix(name + ":")
    name = re.escape(name)
    if status == "ambiguous":
        prompt = r"(?:请问)?(?:你(?:指的|说的)?(?:是指|指|是)?|是)?"
        if re.fullmatch(rf"{prompt}哪一?(?:把|件|只|款|双|个)?{name}", clause):
            return True
        options = {compact(choice) for choice in item.get("choices", [])}
        question = re.sub(rf"^(?:可以选|可选|{prompt})", "", clause)
        offered = set(re.split(r"还是|或者?|、", question))
        return len(offered) >= 2 and offered <= options
    if status == "not_found":
        clause = re.sub(r"\((?:没有|无)更早记录可供追溯\)$", "", clause)
    records = r"(?:历史|匹配|相关|位置)?记录" if status == "not_found" else r"(?:更早|上一条)(?:的)?记录"
    missing = r"(?:没有|没|未能|未)(?:查到|找到|匹配到)"
    if re.fullmatch(rf"(?:暂时|目前)?{missing}(?:关于)?{name}(?:的)?(?:任何)?{records}", clause):
        return True
    subject = rf"(?:{name})?" if labelled else name
    return bool(re.fullmatch(rf"{subject}(?:暂时|目前)?(?:{missing}|没有|暂无|无){records}", clause))


def matches_reminder(clause, name):
    name = compact(name)
    clause = clause.removeprefix(name + ":")
    name = re.escape(name)
    return bool(re.fullmatch(
        rf"(?:出门前)?(?:请|记得|可以|建议)?(?:再|先)?(?:看一眼|看一下|检查(?:一下)?|确认(?:一下)?){name}"
        rf"|(?:无法|不能|不确定)(?:判断|确认|确定)?(?:你)?是否(?:带|拿)(?:上|了)?{name}", clause))


def strip_record_time(text, stamp):
    try:
        when = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return text
    dates = (when.date().isoformat(), when.strftime("%Y/%m/%d"),
             f"{when.year}年{when.month}月{when.day}日", f"{when.month}月{when.day}日")
    date = "|".join(re.escape(value) for value in dates)
    zone = when.strftime("%z")
    hour = f"0?{when.hour}" if when.hour < 10 else str(when.hour)
    clock = rf"{hour}:{when.minute:02d}(?::{when.second:02d})?"
    if zone:
        offset = re.escape(zone[:3] + ":" + zone[3:])
        offset_hour = re.escape(f"{zone[0]}{int(zone[1:3])}")
        zone_pattern = rf"{offset}|{re.escape(zone)}|GMT{offset}|UTC{offset}"
        if zone.endswith("00"):
            zone_pattern += rf"|GMT{offset_hour}|UTC{offset_hour}"
        if zone == "+0800":
            zone_pattern += "|北京时间|上海时间"
        if zone == "+0000":
            zone_pattern += "|Z|UTC|GMT"
        clock += rf"(?:{zone_pattern})?"
    return re.sub(rf"(?<!\d)(?:时间(?:是|为|:)?)?(?:(?:{date})(?:T?{clock})?|{clock})(?![\d:+-])", "", text)


def record_phrases(name, row, kind):
    label = row.get("name") or name
    subjects = {compact(name), compact(label)}
    detail = row.get("detail", "").removeprefix(f"{label} · ")
    detail = detail.removesuffix("（物品和位置分开拍摄，位置图请在相机查看）").removesuffix(AUTO_VIEW_NOTE)
    detail = compact(detail)
    if kind == "photo_mention":
        detail = detail.removesuffix("。").removesuffix(".")
    phrases = {detail} if detail else set()
    if kind == "photo_mention":
        # Only extract an exact subject/location relation from plain photo text.
        # A tag, negation, or tentative description cannot establish a location.
        names = "|".join(re.escape(value) for value in subjects)
        relation = re.fullmatch(rf"((?:[黑白灰红黄蓝绿紫棕粉]色)?(?:{names}))(?:在|位于|放在)([^,。；;!?吗]+)", detail)
        if relation and not re.search(r"可能|也许|不确定|或者|还是", relation[2]):
            subjects.add(relation[1])
            phrases.add(relation[2])
    return subjects, phrases


def matches_record_fields(clause, subjects, phrase, row, kind):
    prefix, match, suffix = clause.partition(phrase)
    if not match:
        return False
    rest = prefix + "\n" + suffix
    if kind in ("auto_view", "photo_mention"):
        rest = rest.replace("未经本人核对", "").replace("未经本人确认", "")
    sources = {match.lastgroup for match in SOURCE_FIELD.finditer(rest)}
    if kind == "photo_mention":
        rest, attributed = PHOTO_ATTRIBUTION.subn("", rest)
        if attributed:
            sources.add("photo_mention")
    if sources - {kind} or (kind in ("auto_view", "photo_mention") and not sources):
        return False
    rest = SOURCE_FIELD.sub("", rest)
    rest = re.sub(r"(?:照片|原图|图片|图)(?=#)", "", rest)
    rest = PHOTO_REFERENCE.sub("", rest)
    rest = strip_record_time(rest, row.get("time"))
    prefix, suffix = (re.sub(r"[(),、·:]", "", part) for part in rest.split("\n"))
    subject = "|".join(re.escape(value) for value in subjects)
    return bool(re.fullmatch(
        rf"{EVIDENCE_CONTEXT}(?:{subject}){EVIDENCE_CONTEXT}(?:(?:{subject}){EVIDENCE_CONTEXT})?{LOCATION_WORD}", prefix)
        and re.fullmatch(r"(?:(?:的)?(?:历史)?(?:记录|线索))?", suffix))


def matches_record(clause, name, records):
    citations = set(PHOTO_REFERENCE.findall(clause))
    for row in records:
        kind = row.get("evidence") or row.get("source")
        if kind not in {"spoken", "confirmed_view", "auto_view", "photo_mention"}:
            continue
        if citations and citations != {str(row.get("photo_id"))}:
            continue
        subjects, phrases = record_phrases(name, row, kind)
        if any(matches_record_fields(clause, subjects, phrase, row, kind) for phrase in phrases):
            return True
    return False


def evidence_clauses(reply, found):
    max_parts = 4 + max((compact(row.get("detail", "")).count(",")
                         for records in found.values() for row in records), default=0)
    for sentence in EVIDENCE_SENTENCES.findall(unicodedata.normalize("NFKC", reply)):
        sentence = re.sub(r"^\s*(?:[0-9]+[.)]|[-•])\s*", "", sentence)
        parts = EVIDENCE_PARTS.findall(sentence)
        start = 0
        while start < len(parts):
            end = min(len(parts), start + max_parts)
            # Keep commas inside a recorded location only when the whole claim matches.
            while end > start + 1:
                combined = compact(",".join(parts[start:end]))
                if any(matches_record(combined, name, rows) for name, rows in found.items()):
                    break
                end -= 1
            yield compact(",".join(parts[start:end]))
            start = end


def supports_mixed_reply(reply, unresolved, found):
    # Match whole clauses. A reminder cannot supply a missing status, and a
    # location or photo ID must come from the named item's own evidence.
    remaining_statuses = set(unresolved)
    remaining_records = set(found)
    for clause in evidence_clauses(reply, found):
        if not clause:
            continue
        matched_statuses = {key for key, item in unresolved.items() if matches_query_status(clause, *key, item)}
        if matched_statuses:
            remaining_statuses.difference_update(matched_statuses)
            continue
        if any(matches_reminder(clause, name) for name, _ in unresolved):
            continue
        if HISTORY_REMINDER.fullmatch(clause):
            continue
        matched_records = {name for name, records in found.items() if matches_record(clause, name, records)}
        if not matched_records:
            return False
        remaining_records.difference_update(matched_records)
    return not remaining_statuses and not remaining_records


def public_reply(stdout, calls, lang="zh"):
    """Read the observed OpenClaw --json public-reply field for this turn."""
    completed = [call["result"] for call in calls if call["result"] is not None]
    if len(completed) != len(calls) or not completed or any(result.get("status") != "ok" for result in completed):
        return "", "no_evidence"
    items = [item for result in completed for item in result.get("results", [])]
    records = [row for item in items for row in item.get("records", [])]
    unresolved = {(item["item"], item["status"]): item for item in items
                  if item.get("item") and item.get("status") in ("ambiguous", "not_found", "no_earlier")}
    if not records and not unresolved:
        return "", "no_evidence"
    fallback = (query_clarification(unresolved), "tool_clarification") if lang == "zh" and unresolved and not records else None
    unavailable = fallback or ("", "unsupported" if unresolved else "unavailable")
    try:
        if not stdout or len(stdout) > 262144:
            raise ValueError()
        meta = json.loads(stdout)["meta"]
        reply = meta["finalAssistantVisibleText"].strip()
        terminal = meta["terminalReply"]
        # The pinned CLI also marks completed tool turns replayInvalid. Use
        # its final visible reply and terminal stop, independent of replay.
        if (meta.get("aborted") or meta.get("error") or terminal["disposition"] != "visible"
                or terminal["text"].strip() != reply or meta["completion"]["finishReason"] != "stop"):
            raise ValueError()
    except (AttributeError, KeyError, TypeError, ValueError):
        return unavailable
    if not reply or len(reply) > 1200 or PRIVATE_TEXT.search(reply) or any(
            not (char.isprintable() or char == "\n") for char in reply):
        return unavailable
    # English validates whole evidence lines, where a bare # may identify a room.
    if lang == "en":
        return (reply, "shown") if english.verified(reply, items) else ("", "unsupported")
    ids = {str(row["photo_id"]) for row in records if row.get("photo_id")}
    if not set(PHOTO_REFERENCE.findall(unicodedata.normalize("NFKC", reply))) <= ids:
        return fallback or ("", "unsupported")
    # A disclaimer such as “可能现在不在” is safe. Concrete current-location
    # claims should stay off the projection, where evidence is historical.
    for clause in CLAUSES.split(reply):
        plainly_current = "就在" in clause and not HISTORICAL.search(clause)
        assertion = CURRENT_CLAIM.search(HISTORY_WORDING.sub("", clause))
        if (assertion or plainly_current) and not UNCERTAINTY.search(clause):
            return fallback or ("", "unsupported")
    if unresolved:
        found = {}
        for item in items:
            if item.get("item") and item.get("records"):
                found.setdefault(item["item"], []).extend(item["records"])
        if not supports_mixed_reply(reply, unresolved, found):
            return fallback or ("", "unsupported")
    return reply, "shown"


class Showcase:
    def __init__(self, mode, db=None, ask=None, photo=None, note_db=None, note_store=None):
        self.mode, self.db, self.ask, self.photo = mode, db, ask, photo
        self.lock = threading.RLock()
        self.lang = "zh"
        self.language_epoch = 0
        self.worker = None
        self.busy = False
        self.question = self.error = ""
        self.answer, self.answer_status = "", ""
        self.stage = "idle"
        self.turn = 0
        self.started = self.finished = 0
        self.calls = []
        self.compare_anchor = None
        self.auto_compare = False
        self.checklist_items = []
        self.note_store = note_store
        if self.note_store is None and mode == "model" and note_db is not None:
            self.note_store = notes.SampleNotes(note_db)
        self.note_enabled = False
        self.note_intent = self.note_pending = self.note_receipt = None
        self.note_notice = ""
        self.note_warning = ""
        self.note_attempted = False
        self.model_received = False
        self.revision = 0
        if mode == "offline":
            with closing(sqlite3.connect(db)) as conn:
                self.baseline = conn.execute("SELECT coalesce(max(id),0) FROM placements").fetchone()[0]
            self.local({"items": ["耳机"], "compare": True})

    def switch_language(self, lang):
        # Called under the same lock as submit. Invalidate every old photo and
        # draft token. Never reset the actual library or a pending write receipt.
        if lang not in ("zh", "en"):
            raise ValueError("Invalid language")
        if lang == self.lang:
            return
        if self.note_attempted:
            raise ValueError("切换前请核实本次补记或停止重试")
        self.lang = lang
        self.language_epoch += 1
        self.note_enabled = False
        if self.mode == "offline":
            self.local(dict(items=["earbuds" if lang == "en" else "耳机"], compare=True), auto_compare=True)
        else:
            self.begin("")
            self.finish(stage="idle")

    def message(self, value):
        return english.message(value) if self.lang == "en" else value

    def state(self):
        with self.lock:
            note_state = self.note_state()
            return dict(mode=self.mode, lang=self.lang, language_epoch=self.language_epoch, busy=self.busy, question=self.question, turn=self.turn,
                        error=self.message(self.error), calls=[dict(call) for call in self.calls], revision=self.revision,
                        comparison=self.comparison(),
                        checklist=checklist.summarize(self.checklist_items, self.calls),
                        note=note_state,
                        model_received=self.model_received,
                        answer=self.answer, answer_status=self.answer_status, stage=self.stage,
                        seconds=round((time.monotonic() if self.busy else self.finished) - self.started, 1))

    def record(self, request, result):
        with self.lock:
            if self.lang == "en":
                result = english.localize(result, sample=self.mode == "offline")
            self.calls.append(dict(request=request, result=result))
            self.revision += 1

    def model_started(self, turn):
        with self.lock:
            if turn == self.turn and self.busy:
                self.stage = "answering" if any(call["result"] is not None for call in self.calls) else "processing"
                self.revision += 1

    def model_returned(self, turn):
        with self.lock:
            if turn == self.turn and self.busy and not self.model_received:
                self.model_received = True
                self.revision += 1

    def start_lookup(self, turn, request):
        with self.lock:
            if turn != self.turn or not self.busy:
                return None
            items = request.get("items")
            before = request.get("before")
            details = {"items": self.labels(items), "before": self.labels(before)}
            self.calls.append(dict(request=details, result=None, started=self.elapsed()))
            self.stage = "lookup"
            self.revision += 1
            return len(self.calls) - 1

    @staticmethod
    def labels(values):
        if not isinstance(values, list):
            return []
        return [value[:48] if isinstance(value, str) and (not value or value.isprintable()) else "?"
                for value in values[:6]]

    def complete_lookup(self, turn, index, result):
        with self.lock:
            if turn == self.turn and self.busy and index is not None:
                self.calls[index].update(result=result, finished=self.elapsed())
                if all(call["result"] is not None for call in self.calls):
                    self.stage = "returned"
                self.revision += 1

    def request_failed(self, turn, timed_out):
        with self.lock:
            if turn == self.turn and self.busy:
                self.stage = "timeout" if timed_out else "failed"
                self.revision += 1

    def elapsed(self):
        return round(time.monotonic() - self.started, 1)

    def evidence(self):
        for call in self.calls:
            if call["result"]:
                before = call["request"].get("before", [])
                for index, item in enumerate(call["result"].get("results", [])):
                    yield item, before[index] if index < len(before) else ""

    def earlier(self, anchor):
        for item, before in self.evidence():
            if item["item"] == anchor["item"] and before == anchor["row"]["cursor"]:
                return item
        return None

    def same_turn_comparison(self):
        from run import reader

        if not self.auto_compare or self.busy or self.stage != "done" or self.checklist_items or len(self.calls) != 2:
            return None
        latest, previous = self.calls
        if latest["request"].get("before") not in (None, [], [""]):
            return None
        def key(value):
            return reader.canonical(reader.display_name(value))

        rows = []
        resolved = []
        for call in (latest, previous):
            result = call["result"] or {}
            items = result.get("results", [])
            names = call["request"].get("items", [])
            if (result.get("status") != "ok" or len(items) != 1 or len(names) != 1
                    or items[0].get("status") != "ok" or len(items[0].get("records", [])) != 1):
                return None
            # The recent-photo shortcut resolves to a concrete name. The next
            # call must still query that item using the exact returned cursor.
            item = items[0]
            if not item.get("item") or key(item.get("requested") or item["item"]) != key(names[0]):
                return None
            resolved.append(item["item"])
            rows.append(items[0]["records"][0])
        if key(resolved[0]) != key(resolved[1]):
            return None
        anchor, earlier = rows
        cursor = anchor.get("cursor")
        earlier_cursor = earlier.get("cursor")
        if not cursor or not earlier_cursor or earlier_cursor == cursor or previous["request"].get("before") != [cursor]:
            return None
        # Some legacy photos have no structured object name. When both do,
        # a broad search term must not make two different objects a pair.
        names_found = {compact(row["name"]).casefold() for row in rows if row.get("name")}
        if len(names_found) > 1:
            return None
        return dict(item=resolved[0], anchor=anchor, earlier=earlier, status="found", automatic=True)

    def comparison(self):
        if self.compare_anchor is None:
            return self.same_turn_comparison()
        anchor = self.compare_anchor
        earlier = self.earlier(anchor)
        rows = earlier.get("records", []) if earlier else []
        status = ("found" if rows else earlier["status"] if earlier else "searching" if self.busy else
                  "no_earlier" if not anchor["more"] else "unavailable")
        return dict(item=anchor["item"], anchor=anchor["row"], earlier=rows[0] if rows else None, status=status)

    def may_view_photo(self, number, turn):
        if self.mode != "live" or self.busy or turn != self.turn:
            return False
        if self.compare_anchor and self.compare_anchor["row"].get("photo_id") == number:
            return True
        return any(r.get("photo_id") == number for item, _ in self.evidence() for r in item.get("records", []))

    def image(self, number, turn):
        with self.lock:
            if not self.may_view_photo(number, turn):
                raise ValueError("只能查看当前结果中的照片")
        jpeg = self.photo(number)
        with self.lock:
            if not self.may_view_photo(number, turn):
                raise ValueError("这张照片已结束查看")
        if not jpeg.startswith(b"\xff\xd8"):
            raise ValueError("原图不可用，请在相机历史中核对")
        return jpeg

    def begin(self, question, append=False, comparison=None, checklist_items=(), auto_compare=True):
        self.question, self.error = question, ""
        self.answer, self.answer_status = "", ""
        self.stage = "received"
        self.turn += 1
        self.compare_anchor = comparison
        self.auto_compare = auto_compare
        self.keep_unknown_note_warning()
        self.note_intent = self.note_pending = self.note_receipt = None
        self.note_notice = ""
        self.note_attempted = False
        self.model_received = False
        self.checklist_items = list(checklist_items)
        if not append:
            self.calls = []
        self.started = time.monotonic()
        self.busy = True
        self.revision += 1

    def finish(self, error="", stage="done"):
        with self.lock:
            self.busy = False
            self.finished = time.monotonic()
            self.error = error
            self.stage = stage
            if stage in ("failed", "timeout"):
                self.note_pending = None
            self.revision += 1

    def model_turn(self, question, turn):
        try:
            result = self.ask(question, turn)
            with self.lock:
                if not result.returncode and self.stage not in ("failed", "timeout"):
                    if self.note_pending:
                        return self.finish(stage="note_pending")
                    if self.note_intent:
                        return self.finish("本轮未生成补记草稿，没有写入。", "no_tool")
                    if not self.calls:
                        return self.finish("本轮没有调用找物工具，请说清物品名再试。", "no_tool")
                    self.answer, self.answer_status = public_reply(result.stdout, self.calls, self.lang)
                    if self.lang == "en" and self.answer_status in ("unsupported", "unavailable"):
                        self.answer = english.summary(self.calls)
                        if self.answer:
                            self.answer_status = "tool_summary"
                    return self.finish()
                if self.stage == "timeout":
                    return self.finish("本轮查询超时，可以重试。已返回的记录可继续查看。", "timeout")
                self.finish("本轮未正常完成，请检查连接或核对已返回的记录。", "failed")
        except subprocess.TimeoutExpired:
            self.finish("本轮查询超时，可以重试。已返回的记录可继续查看。", "timeout")
        except Exception:
            self.finish("连接中断或运行失败，请检查相机和网络。", "failed")

    def submit(self, data):
        if not isinstance(data, dict):
            raise ValueError("需要查询内容")
        with self.lock:
            if self.busy:
                raise ValueError("还在查找，请稍候")
            if "lang" in data:
                if len(data) != 1:
                    raise ValueError("Switch languages separately")
                self.switch_language(data["lang"])
            elif "compare_with" in data:
                self.start_comparison(data["compare_with"])
            elif "checklist" in data:
                self.start_checklist(data["checklist"])
            elif set(data) == {"request_note"}:
                self.start_note(data["request_note"])
            elif self.mode == "offline":
                explicit_comparison = data.get("compare") is True and not {"place", "before", "reset"}.intersection(data)
                self.local(data, auto_compare=explicit_comparison)
            else:
                self.start_model(field(data.get("question"), 300))

    def start_model(self, question, comparison=None, checklist_items=(), note_intent=None):
        self.begin(question, comparison=comparison, checklist_items=checklist_items)
        self.note_intent = note_intent
        self.worker = threading.Thread(target=self.model_turn, args=(question, self.turn), daemon=True)
        self.worker.start()

    def note_state(self):
        if self.note_pending and time.monotonic() >= self.note_pending["expires"]:
            self.keep_unknown_note_warning()
            self.note_pending = None
            self.note_notice = ("确认已过期，设备写入状态尚未核实，请查回物品。"
                                if self.note_attempted else "待确认补记已过期。")
            self.note_attempted = False
            if self.stage == "note_pending":
                self.stage = "note_expired"
            self.revision += 1
        target = self.note_store.label if self.note_store else ""
        kind = ("live" if self.mode == "live" else "sample" if self.note_store.correction else "scratch") if target else ""
        if self.lang == "en":
            target = english.TARGETS[kind]
        return {"available": self.note_store is not None, "enabled": self.note_enabled,
                "target": target, "target_kind": kind,
                "correction": bool(self.note_store and self.note_store.correction),
                "pending": self.note_pending, "receipt": self.note_receipt, "notice": self.message(self.note_notice),
                "warning": self.message(self.note_warning),
                "attempted": self.note_attempted}

    def keep_unknown_note_warning(self):
        if self.note_attempted:
            self.note_warning = "有一条设备补记的写入状态尚未核实。请先按物品查回。"

    def toggle_notes(self, enabled):
        with self.lock:
            if self.note_store is None or type(enabled) is not bool:
                raise ValueError("本会话只读")
            self.note_enabled = enabled
            if not enabled:
                self.keep_unknown_note_warning()
                self.note_intent = self.note_pending = self.note_receipt = None
                self.note_notice = ""
                self.note_attempted = False
                if self.stage.startswith("note_"):
                    self.stage = "done"
            self.revision += 1

    def start_note(self, request):
        if self.note_store is None or not self.note_enabled:
            raise ValueError("请先允许向当前目标补记")
        if not isinstance(request, dict) or not request.keys() <= {"item", "place", "prior"}:
            raise ValueError("填写物品和位置后提交补记")
        item, place = notes.fields(request.get("item"), request.get("place"))
        prior = None
        if request.get("prior"):
            if not self.note_store.correction:
                raise ValueError("设备只允许追加口述位置")
            from run import reader

            prior = next((row for result, _ in self.evidence() for row in result.get("records", [])
                          if row["cursor"] == request["prior"] and reader.canonical(item) in
                          {reader.canonical(result["item"]), reader.canonical(row.get("name"))}), None)
            if prior is None:
                raise ValueError("只能更正本轮查到的同一物品")
        intent = dict(item=item, place=place, prior=prior, expires=time.monotonic() + 120)
        proposal = json.dumps({"item": item, "place": place}, ensure_ascii=False)
        if self.lang == "en":
            self.start_model("Draft this note using pine_note_memory. Keep the exact fields and wait for confirmation. "
                             + proposal, note_intent=intent)
            return
        self.start_model("用户明确发起位置补记。调用 pine_note_memory，参数按原文填写：" + proposal
                         + "。本轮只生成草稿，等用户在页面确认。", note_intent=intent)

    def may_propose(self, turn):
        with self.lock:
            return bool(turn == self.turn and self.busy and self.note_enabled and self.note_intent
                        and time.monotonic() < self.note_intent["expires"])

    def propose_note(self, turn, data):
        with self.lock:
            if not self.may_propose(turn):
                return {"status": "unavailable", "message": "本轮没有补记授权"}
            intent = self.note_intent
            if data != {"item": intent["item"], "place": intent["place"]}:
                return {"status": "invalid", "message": "请按用户明确填写的物品和位置提议"}
            if self.note_pending is None:
                self.note_pending = dict(intent, token=secrets.token_urlsafe(24))
                self.revision += 1
            return {"status": "pending_confirmation", "message": "Draft ready. Confirm on screen." if self.lang == "en" else "已准备草稿，请在页面确认补记"}

    def complete_note(self, token, confirm):
        with self.lock:
            if self.note_store is None or not self.note_enabled or self.busy or not isinstance(token, str):
                raise ValueError("本轮补记尚不可确认")
            if confirm and self.note_receipt and token == self.note_receipt["token"]:
                return
            if not self.note_state()["pending"] or token != self.note_pending["token"]:
                raise ValueError("这条补记已取消、过期或属于上一轮")
            if confirm:
                previous_attempt = self.note_attempted
                self.note_attempted = True
                try:
                    result = self.note_store.append(self.note_pending)
                except ConnectionError:
                    self.note_notice = "设备尚未确认写入。请先查回，或用同一确认号重试。"
                    self.stage = "note_uncertain"
                    self.revision += 1
                    return
                except (ValueError, sqlite3.Error):
                    self.note_attempted = previous_attempt
                    raise
                self.note_receipt = dict(result, token=token)
                self.note_notice = ("Saved one spoken note." if self.lang == "en" else
                                    "已追加一条口述记忆到" + self.note_store.label + "。")
                self.stage = "note_saved"
            else:
                self.keep_unknown_note_warning()
                self.note_notice = ("已停止重试。设备写入状态尚未核实，请查回物品。"
                                    if self.note_attempted else "已取消，本轮没有写入。")
                self.stage = "note_cancelled"
            self.note_pending = None
            self.note_attempted = False
            self.revision += 1

    def verify_note(self, token):
        with self.lock:
            receipt = self.note_receipt or (self.note_pending if self.note_attempted else None)
            if self.busy or not self.note_enabled or not receipt or token != receipt["token"]:
                raise ValueError("只能查回本轮已尝试确认的补记")
            record = self.note_store.read_receipt(token)
            if record is None:
                raise ValueError("暂时没有查到，可以用同一确认号重试")
            self.note_receipt = dict(record, token=token)
            self.note_pending = None
            self.note_attempted = False
            self.stage = "note_saved"
            self.note_notice = ("Verified by reading the saved note back." if self.lang == "en" else
                                "已从" + self.note_store.label + "独立查回这条口述记忆。")
            self.revision += 1

    def start_checklist(self, values):
        items = checklist.items_from(values)
        if self.mode == "offline":
            self.local({"items": items}, checklist_items=items)
            return
        question = ("我要出门，请用 pine_recall 一次批量查询以下清单里每件物品的最近记录，"
                    "逐件报告照片、口述、歧义或无记录。items 按清单原样传入："
                    + json.dumps(items, ensure_ascii=False))
        if self.lang == "en":
            question = ("Check my departure list. Call pine_recall once for the latest record of every item. "
                        "Use these exact items: " + json.dumps(items, ensure_ascii=False))
        self.start_model(question, checklist_items=items)

    def start_comparison(self, request):
        if not isinstance(request, dict):
            raise ValueError("请从本轮证据中选择要对比的记录")
        cursor, name = request.get("cursor"), request.get("item")
        anchor = next((dict(item=name, row=row, more=bool(item.get("more"))) for item, _ in self.evidence()
                       if item["item"] == name for row in item.get("records", []) if row["cursor"] == cursor), None)
        if anchor is None:
            raise ValueError("请从本轮证据中选择要对比的记录")
        if not anchor["more"] or self.earlier(anchor):
            self.compare_anchor = anchor
            self.revision += 1
        elif self.mode == "offline":
            import run
            args = {"items": [name], "before": [cursor]}
            self.begin(f"Earlier record for {name}" if self.lang == "en" else f"{name}的上一次位置", comparison=anchor)
            try:
                self.record(args, run.lookup(args, self.db, None))
            finally:
                self.finish()
        else:
            question = (f"Find the previous record for {name} before {cursor}. Pass that cursor in before."
                        if self.lang == "en" else f"查「{name}」在记录 {cursor} 之前的上一次位置。用该记录作为 before。")
            self.start_model(question, anchor)

    def local(self, data, checklist_items=(), auto_compare=False):
        import run
        if data.get("reset") is True:
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("DELETE FROM placements WHERE id > ?", (self.baseline,))
            data = dict(items=["earbuds" if self.lang == "en" else "耳机"], compare=True)
        items = data.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 6:
            raise ValueError("请输入一到六件物品，用顿号或逗号分开")
        items = [field(x, 48) for x in items]
        before = data.get("before")
        if before and (len(items) != 1 or not isinstance(before, str)
                       or not re.fullmatch(r"(photo|placement):[0-9]{1,18}", before)):
            raise ValueError("请从记录中选择要追溯的物品")
        if "place" in data:
            if len(items) != 1 or before:
                raise ValueError("每次记录一件物品")
            place = field(data["place"], 120)
            with closing(sqlite3.connect(self.db)) as db, db:
                # Keep newly added examples after the fixed sample dates, even on an older clock.
                last = db.execute("SELECT max(julianday(t)) FROM (SELECT recorded_at t FROM placements "
                                  "UNION ALL SELECT captured_at FROM captures)").fetchone()[0]
                earliest = datetime.fromtimestamp(round((last - 2440587.5) * 86400)).astimezone()
                stamp = max(datetime.now().astimezone(), earliest + timedelta(seconds=1))
                db.execute("INSERT INTO placements(recorded_at,item,location,evidence) VALUES(?,?,?,?)",
                           (stamp.isoformat(timespec="seconds"), items[0], place, "spoken"))
        self.begin((", " if self.lang == "en" else "、").join(items), append=bool(before), checklist_items=checklist_items, auto_compare=auto_compare)
        try:
            request = dict(items=items)
            if before:
                request["before"] = [before]
            result = run.lookup(request, self.db, None)
            self.record(request, result)
            if data.get("compare") is True and not before:
                for item in self.calls[-1]["result"].get("results", []):
                    if item.get("more") and item.get("records"):
                        request = dict(items=[item["item"]], before=[item["records"][0]["cursor"]])
                        self.record(request, run.lookup(request, self.db, None))
        finally:
            self.finish()


def field(value, size):
    if not isinstance(value, str) or not value.strip() or len(value) > size or not value.isprintable():
        raise ValueError(f"请填写有效文字，最多 {size} 个字符")
    return value.strip()


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value, mime="application/json", status=200):
        body = value if isinstance(value, bytes) else json.dumps(value).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def allowed(self):
        return secrets.compare_digest(self.headers.get("X-Pine", "").encode(), self.server.ticket.encode())

    def do_GET(self):
        assets = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript"),
                  "/style.css": ("style.css", "text/css"), "/scene.png": ("scene.png", "image/png")}
        if self.path in assets:
            name, mime = assets[self.path]
            return self.reply((ASSETS / name).read_bytes(), mime)
        if self.path == "/icon.png":
            return self.reply((HERE.parents[1] / "photo_voice_demo/icon.png").read_bytes(), "image/png")
        if self.path == "/poster.jpg":
            return self.reply((HERE.parents[1] / "examples/poster.jpg").read_bytes(), "image/jpeg")
        if not self.allowed():
            return self.reply({}, status=403)
        if self.path == "/state":
            return self.reply(self.server.screen.state())
        return self.reply({}, status=404)

    def do_POST(self):
        if not self.allowed():
            return self.reply({}, status=403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 4096:
                raise ValueError("请求过长或为空")
            data = json.loads(self.rfile.read(n))
            if self.path == "/photo" and isinstance(data, dict):
                if type(data.get("id")) is not int or type(data.get("turn")) is not int:
                    raise ValueError("查看照片需要本轮查询编号和照片编号")
                return self.reply(self.server.screen.image(data["id"], data["turn"]), "image/jpeg")
            if self.path == "/note-mode" and isinstance(data, dict):
                self.server.screen.toggle_notes(data.get("enabled"))
                return self.reply(self.server.screen.state())
            if self.path in ("/note-confirm", "/note-cancel") and isinstance(data, dict):
                self.server.screen.complete_note(data.get("token"), self.path == "/note-confirm")
                return self.reply(self.server.screen.state())
            if self.path == "/note-check" and isinstance(data, dict):
                self.server.screen.verify_note(data.get("token"))
                return self.reply(self.server.screen.state())
            if self.path != "/ask":
                return self.reply({}, status=404)
            self.server.screen.submit(data)
            return self.reply(self.server.screen.state())
        except ValueError as exc:
            message = english.message(str(exc)) if getattr(self.server.screen, "lang", None) == "en" else str(exc)
            return self.reply(dict(error=message), status=400)
        except Exception:
            message = ("Check the connection or the camera history." if getattr(self.server.screen, "lang", None) == "en"
                       else "暂时无法完成，请检查连接或在相机历史中核对。")
            return self.reply(dict(error=message), status=503)


def serve(screen):
    with ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
        server.ticket = secrets.token_urlsafe(24)
        server.screen = screen
        url = f"http://127.0.0.1:{server.server_port}/#{server.ticket}"
        print("仅本机可用。结束时在这个终端按 Ctrl+C。\n" + url, flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            # The CLI uses the temporary workspace until the active turn exits.
            if screen.worker and screen.worker.is_alive():
                print("正在结束本轮查询，完成后清除临时会话。", flush=True)
                screen.worker.join()


if __name__ == "__main__":
    import run
    with tempfile.TemporaryDirectory(prefix="pine-screen-") as folder:
        db = Path(folder) / "sample.sqlite3"
        run.fixture(db)
        serve(Showcase("offline", db=db))
