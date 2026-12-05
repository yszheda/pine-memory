"""Project out-the-door checklist status from the active turn's tool evidence."""
from run import reader


def items_from(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 24:
        raise ValueError("请填写一到六件物品")
    names = {}
    for value in values:
        if not isinstance(value, str) or not reader.valid_name(value.strip()):
            raise ValueError("物品名最多 48 个字符")
        name = reader.display_name(value)
        key = reader.canonical(name)
        if not key:
            raise ValueError("请填写有效物品名")
        names.setdefault(key, name)
    if not 1 <= len(names) <= 6:
        raise ValueError("清单最多查六件不同物品")
    return list(names.values())


def status_for(item):
    kinds = {row.get("kind") for row in item.get("records", [])}
    if "photo" in kinds:
        return "photo"
    if "placement" in kinds:
        return "spoken"
    return {"ambiguous": "ambiguous", "not_found": "missing"}.get(item.get("status"), "failed")


def summarize(items, calls):
    statuses = {reader.canonical(item): "unchecked" for item in items}
    evidence_names = {}
    for call in calls:
        result = call.get("result")
        if not result:
            continue
        request = call["request"]
        names, before = request.get("items", []), request.get("before", [])
        latest = {reader.canonical(name) for i, name in enumerate(names)
                  if i >= len(before) or not before[i]}
        if result.get("status") == "ok":
            results = {reader.canonical(item.get("requested") or item["item"]): status_for(item)
                       for item in result.get("results", [])}
            evidence_names.update({reader.canonical(item.get("requested") or item["item"]): item["item"]
                                   for item in result.get("results", []) if item.get("records")})
        else:
            results = dict.fromkeys(latest, "failed")
        for key in statuses.keys() & latest & results.keys():
            statuses[key] = results[key]
    output = []
    for item in items:
        key = reader.canonical(item)
        row = {"item": item, "status": statuses[key]}
        if statuses[key] in ("photo", "spoken") and key in evidence_names:
            row["evidence_item"] = evidence_names[key]
        output.append(row)
    return output
