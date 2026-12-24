"""Breakpoints of a workspace. The page owns the list, an agent changes single points of it.
A page that has not seen a change of the agent may store its older list, so the change is applied again."""

import json
from pathlib import Path

from storage import checked, write_json

MAX_BREAKPOINTS = 2000


def record(entry):
    """The line belongs to the saved text. The code finds it again after a change outside the IDE."""
    if not isinstance(entry, dict):
        raise ValueError("Недопустимая точка останова")
    rel, line, base = entry.get("path"), entry.get("line"), entry.get("base")
    if (not isinstance(rel, str) or not rel.endswith(".bsl") or Path(rel).is_absolute() or ".." in Path(rel).parts
            or type(line) is not int or line < 1 or type(entry.get("enabled")) is not bool
            or not all(isinstance(entry.get(key), str) for key in ("condition", "code"))
            or base is not None and (type(base) is not int or base < 0)):
        raise ValueError("Недопустимая точка останова")
    point = {key: entry[key] for key in ("path", "line", "condition", "enabled", "code")}
    return point if base is None else dict(point, base=base)


def read(workspace):
    """Points of an absent module are returned too: the page keeps them and stores them back."""
    file = checked(workspace.file.with_name("breakpoints.json"))
    try:
        records = json.loads(file.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return []
    points = []
    for entry in records[:MAX_BREAKPOINTS] if isinstance(records, list) else []:
        try:
            points.append(record(entry))
        except ValueError:
            continue
    return points


def load(workspace):
    # The revision goes first: a change made meanwhile comes to the page twice, but is not lost.
    revision = len(workspace.point_edits)
    return {"points": read(workspace), "revision": revision}


def news(workspace, seen):
    """Changes of agents that the page has not seen."""
    edits = workspace.point_edits
    return {"revision": len(edits), "edits": edits[seen:] if type(seen) is int and seen >= 0 else []}


def merged(points, edit):
    same = [p for p in points if (p["path"], p["line"]) == (edit["path"], edit["line"])]
    if edit.get("remove"):
        return [p for p in points if p not in same]
    same = [p for p in same if p["code"] == edit["code"]]
    for point in same:
        point.update(condition=edit["condition"], enabled=edit["enabled"])
    return points if same else [*points, record(edit)]


def write(workspace, records, seen=None):
    if not isinstance(records, list):
        raise ValueError("Недопустимый список точек останова")
    points = [record(entry) for entry in records]
    unseen = news(workspace, seen)
    for edit in unseen["edits"]:
        points = merged(points, edit)
    if len(points) > MAX_BREAKPOINTS:
        raise ValueError("Недопустимый список точек останова")
    write_json(workspace.file.with_name("breakpoints.json"), points)
    return {"count": len(points), **unseen}


def edit(workspace, change):
    write(workspace, merged(read(workspace), change))
    workspace.point_edits.append(change)
