"""Read only the named items. Delegation is explicit and its provenance is visible."""
import importlib.util
import json
from pathlib import Path
import memory_store

# The deploy script packages the exact same reader as the standalone Mac skill.
source = Path(__file__).with_name("reader.py")
if not source.exists():
    source = source.parents[1]/"skills"/"pine-memory"/"reader.py"
spec = importlib.util.spec_from_file_location("pine_item_reader", source)
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


def find(args):
    result = _find(args)
    # Harness counts characters. Keep complete identifiers even for escaped controls.
    if len(json.dumps(result, ensure_ascii=False)) > 8800 and "answer" in result:
        # O5 can verbalize cited records directly. Never cut a sentence or drop an item.
        del result["answer"]
        result["use_cited_records"] = True
    for size in (100, 48, 16, 0):
        if len(json.dumps(result, ensure_ascii=False)) <= 8800:
            break
        result["truncated"] = True
        for group in result.get("results", []):
            for row in group.get("records", []):
                for field in ("detail", "name"):
                    row[field] = row[field][:size]
    return result


def _find(args):
    items, before = args.get("items"), args.get("before", [])
    question = args.get("question", "")
    consent = args.get("delegate_confirmed", False)
    if (not isinstance(items,list) or not 1 <= len(items) <= 6
            or not isinstance(before,list) or not all(isinstance(s,str) and s.strip() for s in items+before)
            or not isinstance(question,str) or not 1 <= len(question.strip()) <= 300
            or type(consent) is not bool):
        raise ValueError("invalid item query")
    data = reader.safe_query(dict(items=items,cursors=before,limit=2,diverse=True),memory_store.DATABASE)
    if data["status"] != "ok":
        return dict(**data, backend="none")
    if not consent:
        return dict(**data, backend="local", delegation="not_requested")
    if not any(r.get("records") for r in data["results"]):
        return dict(**data, backend="local", delegation="no_evidence")
    try:
        import pico_bridge
        delegated = pico_bridge.answer(question, data)
    except Exception as exc:
        print("PicoClaw unavailable",type(exc).__name__,flush=True)
        delegated = dict(status="unavailable")
    if (delegated.get("backend") == "picoclaw" and delegated.get("status") == "ok"
            and isinstance(delegated.get("answer"),str) and delegated["answer"].strip()):
        for group, selected in zip(data["results"], delegated.get("selected", [])):
            known = {r["cursor"] for r in group.get("records", [])}
            group["cited"] = [r["cursor"] for r in selected if r.get("cursor") in known]
        return dict(**data,backend="picoclaw",answer=delegated["answer"])
    return dict(**data,backend="local",delegation=delegated.get("status","unavailable"))
