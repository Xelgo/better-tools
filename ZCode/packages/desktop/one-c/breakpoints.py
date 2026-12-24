"""Breakpoints of a workspace. Windows and agents change single points by ID, field by field.
The server applies the changes one after another, and every window replays its log of the resulting points."""

import json
from pathlib import Path

from storage import checked, write_json

MAX_BREAKPOINTS = 2000
AGENT = "agent"


def record(entry):
    """The line belongs to the saved text. The code finds it again after a change outside the IDE."""
    if not isinstance(entry, dict):
        raise ValueError("Недопустимая точка останова")
    uid, rel, line, base = (entry.get(key) for key in ("id", "path", "line", "base"))
    if (not isinstance(uid, str) or not 0 < len(uid) <= 64
            or not isinstance(rel, str) or not rel.endswith(".bsl") or Path(rel).is_absolute() or ".." in Path(rel).parts
            or type(line) is not int or line < 1 or type(entry.get("enabled")) is not bool
            or not all(isinstance(entry.get(key), str) for key in ("condition", "code"))
            or base is not None and (type(base) is not int or base < 0)):
        raise ValueError("Недопустимая точка останова")
    point = {key: entry[key] for key in ("id", "path", "line", "condition", "enabled", "code")}
    return point if base is None else dict(point, base=base)


def read(workspace):
    """Points of an absent module are returned too: the page keeps them."""
    file = checked(workspace.file.with_name("breakpoints.json"))
    try:
        records = json.loads(file.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return []
    points = {}
    for index, entry in enumerate(records[:MAX_BREAKPOINTS] if isinstance(records, list) else []):
        # An older IDE stores no IDs. The place in the file is the ID until the next write stores it.
        if isinstance(entry, dict) and (not isinstance(entry.get("id"), str) or entry["id"] in points):
            entry = dict(entry, id=f"p{index}")
        try:
            point = record(entry)
        except ValueError:
            continue
        points[point["id"]] = point
    return list(points.values())


def load(workspace):
    # The revision goes first: a change made meanwhile comes to the page twice, but is not lost.
    revision = len(workspace.point_log)
    return {"points": read(workspace), "revision": revision}


def news(workspace, seen):
    """The changes that a page has not seen, its own ones too: their order decides."""
    log = workspace.point_log
    revision = len(log)
    return {"revision": revision, "edits": log[seen:revision] if type(seen) is int and seen >= 0 else []}


def stale(workspace, page, seen):
    """Somebody else has changed the points since the page read them."""
    return any(entry["by"] != page for entry in news(workspace, seen)["edits"])


def last(workspace, uid):
    """The point after its last change, or None if it was removed."""
    return next((entry["point"] for entry in reversed(workspace.point_log) if entry["id"] == uid), None)


def apply(workspace, changes, author, size=None):
    """A change has the ID and only the changed fields, "remove" or all fields of a new point.
    The size is the number of lines in the text that the line belongs to. The caller holds the writer."""
    if not isinstance(changes, list) or not all(isinstance(change, dict) for change in changes):
        raise ValueError("Недопустимый список точек останова")
    log = workspace.point_log
    points = {point["id"]: point for point in read(workspace)}
    entries = []
    for change in changes:
        uid = change.get("id")
        old = before = points.get(uid)
        if change.get("remove"):
            point = None
            points.pop(uid, None)
        else:
            if not old and "path" not in change:
                # Removed by an agent meanwhile. The user has changed the point itself, not only its line: it returns.
                before = next((e["point"] for e in reversed(log) if e["id"] == uid and e["point"]), None)
                if not before or not change.keys() & {"condition", "enabled"}:
                    continue
            point = points[uid] = record({**(before or {}), **change})
        if point == old:
            continue
        entries.append(dict(id=uid, by=author, point=point, size=change.get("size", size), decided=not (
            old and point and all(old[key] == point[key] for key in ("condition", "enabled")))))
    if len(points) > MAX_BREAKPOINTS:
        raise ValueError("Недопустимый список точек останова")
    if entries:
        write_json(workspace.file.with_name("breakpoints.json"), list(points.values()))
        log.extend(entries)


def write(workspace, body):
    apply(workspace, body.get("changes"), str(body.get("page", "")))
    return news(workspace, body.get("revision"))


def located(lines, point):
    """The line of the point in this text of the module, or 0 if it is not clear."""
    line, code = point["line"], point["code"]
    if line <= len(lines) and lines[line - 1].strip() == code:
        return line
    same = [index for index, text in enumerate(lines, 1) if text.strip() == code]
    return same[0] if code and len(same) == 1 else 0


def show(workspace, ids):
    """The agent knows the present state of these points."""
    workspace.points_shown.update(dict.fromkeys(ids, len(workspace.point_log)))


def decided(workspace, ids):
    """The user has added, changed or removed one of these points and the agent does not know it."""
    return any(entry["id"] in ids and entry["by"] != AGENT and entry["decided"]
               and index >= workspace.points_shown.get(entry["id"], 0)
               for index, entry in enumerate(workspace.point_log))


def removed(workspace):
    return {entry["id"] for entry in workspace.point_log if not last(workspace, entry["id"])}


def overridden(workspace):
    """The user has changed a point after the agent, and the agent does not know it."""
    return decided(workspace, {entry["id"] for entry in workspace.point_log if entry["by"] == AGENT})
