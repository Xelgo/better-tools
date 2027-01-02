"""Breakpoints of a workspace. Windows and agents change single points by ID, field by field.
The server applies the changes one after another, and every window replays its log of the resulting points."""

from language import tr
import json
import re
from pathlib import Path

from storage import checked, write_json

MAX_BREAKPOINTS = 2000
AGENT = "agent"
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def check_condition(text):
    if CONTROL.search(text):
        raise ValueError(tr("Удалите управляющий символ из условия точки останова"))


def record(entry):
    """The line belongs to the saved text. The code finds it again after a change outside the IDE."""
    if not isinstance(entry, dict):
        raise ValueError(tr("Недопустимая точка останова"))
    uid, rel, line, base = (entry.get(key) for key in ("id", "path", "line", "base"))
    if (not isinstance(uid, str) or not 0 < len(uid) <= 64
            or not isinstance(rel, str) or not rel.endswith(".bsl") or Path(rel).is_absolute() or ".." in Path(rel).parts
            or type(line) is not int or line < 1 or type(entry.get("enabled")) is not bool
            or not all(isinstance(entry.get(key), str) for key in ("condition", "code"))
            or base is not None and (type(base) is not int or base < 0)):
        raise ValueError(tr("Недопустимая точка останова"))
    check_condition(entry["condition"])
    point = {key: entry[key] for key in ("id", "path", "line", "condition", "enabled", "code")}
    return point if base is None else dict(point, base=base)


def read(workspace):
    """The file is read once. If it is lost or damaged later, the next change stores all points again."""
    with workspace.guard:
        if workspace.points is None:
            workspace.points = stored(workspace)
        return workspace.points


def stored(workspace):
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
        raise ValueError(tr("Недопустимый список точек останова"))
    log = workspace.point_log
    points = {point["id"]: point for point in read(workspace)}
    entries = []
    # New points go last: the old ones may leave their lines in the same request.
    for change in sorted(changes, key=lambda change: change.get("id") in points, reverse=True):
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
        # Two windows, or a window and an agent, have set a point on one line: the later one stays.
        for other in [] if old or not point else list(points.values()):
            if other["id"] != uid and all(other[key] == point[key] for key in ("path", "line", "code")):
                del points[other["id"]]
                entries.append(dict(id=other["id"], by="", point=None, size=None))
        entries.append(dict(id=uid, by=author, point=point, size=change.get("size", size)))
    if len(points) > MAX_BREAKPOINTS:
        raise ValueError(tr("Недопустимый список точек останова"))
    if entries:
        rows = list(points.values())
        write_json(workspace.file.with_name("breakpoints.json"), rows)
        workspace.points = rows
        log.extend(entries)


def write(workspace, body):
    apply(workspace, body.get("changes"), str(body.get("page", "")))
    return news(workspace, body.get("revision"))


def located(lines, point):
    """Like debugPoints.settle on first load: nearest equal line, earlier on a tie."""
    line, code = point["line"], point["code"]
    if line <= len(lines) and lines[line - 1].strip() == code:
        return line
    same = (index for index, text in enumerate(lines, 1) if code and text.strip() == code)
    return min(same, key=lambda index: abs(index - line), default=0)


def decisions(points):
    """What an agent and the user decide. The line and its code follow the text."""
    return {point["id"]: (point["condition"], point["enabled"]) for point in points}


def told(workspace, points, ids):
    """The agent has got these points, None for a removed one."""
    rows = decisions(points)
    workspace.agent_points.update({uid: rows.get(uid) for uid in ids})


def overridden(workspace):
    """The user has changed a point after the agent, and the agent does not know it."""
    rows = decisions(read(workspace))
    return any(rows.get(uid) != known for uid, known in list(workspace.agent_points.items()))
