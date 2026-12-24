"""The debugger for an agent (MCP). It joins the session that the user has started in the window:
it neither starts 1C nor sets values, and a call in an expression needs the consent of the user."""

import re
from time import monotonic, sleep

import breakpoints
from debug_modules import PROPERTIES
from projects import prefix

START = ('Отладка не запущена, агент её не начинает. Попросите пользователя нажать F5 в окне Better Tools '
         '("Запустить отладку") и повторите debug_read с waitSeconds.')
RUNNING = ("Программа выполняется. Ждите остановки через debug_read с waitSeconds "
           "или попросите пользователя выполнить нужное действие в 1С.")
GONE = "Этой остановки уже нет, программа пошла дальше. Получите новую через debug_read."
CONSENT = ("В выражении есть вызов, он может изменить данные. Покажите выражение пользователю "
           "и после его согласия повторите с confirm=true.")
STEPS = {"continue": "Continue", "over": "Step", "into": "StepIn", "out": "StepOut"}
VIEWS = {"properties": "context", "collection": "collection", "enum": "enum"}
MAX_WAIT = 30
ROWS, ITEMS, FIELDS = 50, 20, 30
BRIEF, FIELD, TEXT = 300, 100, 4000
PLATFORM_TEXT = 16384  # 1C cuts a longer presentation, see debug_http.calculation.

NOT_CODE = re.compile(r'"(?:[^"]|"")*"|//[^\n]*')
CALL = re.compile(r"(\.?)\s*([^\W\d]\w*)\s*\(")
OPERATORS = {"и", "или", "не", "and", "or", "not"}
HARMLESS = {"сред", "mid", "лев", "left", "прав", "right", "стрдлина", "strlen", "значениезаполнено", "valueisfilled",
            "типзнч", "typeof", "тип", "type"}


def has_call(expression):
    return any(dot or name.casefold() not in OPERATORS | HARMLESS
               for dot, name in CALL.findall(NOT_CODE.sub(" ", expression)))


def require_consent(expression, body):
    if has_call(expression) and body.get("confirm") is not True:
        raise ValueError(CONSENT)


def cut(text, size):
    return text if len(text) <= size else f"{text[:size]}… [всего знаков: {len(text)}]"


def following(offset, shown, total):
    end = offset + shown
    return end if shown and end < total else None


def request(workspace, body):
    action = body["action"]
    if action == "breakpoints":
        return points(workspace, body)
    deadline = monotonic() + min(max(body.get("waitSeconds", 0), 0), MAX_WAIT)
    overview = action == "read" and "stopId" not in body
    session = current(workspace, deadline if overview else 0)
    if not session:
        if overview:
            return dict(connected=False, next=START)
        raise ValueError(START)
    if prefix(body["project"]) not in session.modules.roots:
        raise ValueError("Отладка идёт в другом проекте. Проверьте projectName, база отладки: " + session.application)
    if action == "control":
        return control(workspace, session, body, deadline)
    if not overview:
        return inspect(workspace, session, body)
    session.wait_stop(set(), deadline - monotonic())
    return state(workspace, session, targets=True)


def current(workspace, deadline=0):
    while True:
        session = workspace.platform.debug_session
        if session and session.active():
            return session
        if monotonic() >= deadline:
            return None
        sleep(0.2)


def named(workspace, path):
    """The project and the module path as the other tools take them."""
    key, rel = path[1:].split("/", 1) if path.startswith("@") else ("main", path)
    label = next((p["label"] for p in workspace.state["projects"] if p["id"] == key), "")
    return dict(project=label, modulePath=rel)


def changed(workspace, session, path):
    """1C keeps the lines of the base, the saved module may be newer."""
    try:
        dump, rel, _ = workspace.resolve(path)
        return dump.path(rel).stat().st_mtime > session.started
    except (OSError, ValueError):
        return False


def place(workspace, session, frames, index):
    row = frames[index]
    result = dict(frame=index, method=row["name"], line=row["line"])
    if row["path"]:
        result.update(named(workspace, row["path"]))
        if changed(workspace, session, row["path"]):
            result["moduleChanged"] = True
    return result


def state(workspace, session, known=(), targets=False):
    with session.lock:
        if not session.active():
            return dict(connected=False, next=START)
        found = dict(session.targets)
        connected = set(session.connected)
        paused = [(uid, dict(stop)) for uid, stop in session.stops.items()]
        error = session.listener_error or session.monitor_error or session.error
    # Files are read without the lock of the session: the workspace has a lock of its own.
    paused.sort(key=lambda row: row[1]["id"] in known)
    stops = []
    for uid, stop in paused:
        target = found.get(uid, {})
        row = dict(stopId=stop["id"], target=target.get("kind", ""), user=target.get("user", ""),
                   **place(workspace, session, stop["frames"], 0), depth=len(stop["frames"]))
        if stop["error"]:
            row["error"] = cut(stop["error"], BRIEF)
        stops.append(row)
    result = dict(connected=True, application=session.application, stops=stops)
    if targets:
        stopping = {uid for uid, _ in paused}
        result["targets"] = [dict(kind=t["kind"], user=t["user"], number=t["number"],
                                  connected=uid in connected, stopped=uid in stopping)
                             for uid, t in list(found.items())[:ITEMS]]
        result["targetsTotal"] = len(found)
    if error:
        result["error"] = cut(error, BRIEF)
    if all(row["stopId"] in known for row in stops):
        result["next"] = RUNNING
    return result


def stopped(session, stop_id):
    with session.lock:
        for uid, stop in session.stops.items():
            if stop["id"] == stop_id:
                return uid, stop
    raise ValueError(GONE)


def control(workspace, session, body, deadline):
    if body["do"] == "disconnect":
        if body.get("confirm") is not True:
            raise ValueError("Отладку начал пользователь. Отключайте её с confirm=true и только по его просьбе.")
        session.command(dict(op="disconnect", session=session.http.uid))
        return dict(connected=False)
    with session.lock:
        uid, stop = stopped(session, body.get("stopId"))
        known = {row["id"] for row in session.stops.values()}
        # The window comes to the front at a breakpoint, but not after each step of the agent.
        session.quiet = body["do"] != "continue"
        try:
            session.command(dict(op=STEPS[body["do"]], agent=True, session=session.http.uid, target=uid,
                                 stop=stop["id"], version=session.version))
            session.wait_stop(known, deadline - monotonic())
        finally:
            session.quiet = False
    return state(workspace, session, known)


def inspect(workspace, session, body):
    offset = body.get("offset", 0)
    expression, path, expand = body.get("expression"), body.get("valuePath", []), body.get("expand")
    if expression is None and (path or expand):
        raise ValueError("Укажите expression")
    uid, stop = stopped(session, body["stopId"])
    frames = stop["frames"]
    if expression is None and body.get("frame") is None:
        shown = range(offset, min(offset + ROWS, len(frames)))
        return dict(stopId=stop["id"], stack=[place(workspace, session, frames, i) for i in shown],
                    total=len(frames), nextOffset=following(offset, len(shown), len(frames)))
    if expression is not None:
        require_consent(expression, body)
    view = "context" if expression is None else VIEWS[expand] if expand else "none"
    paged = view in ("collection", "enum")
    reply = session.command(dict(
        op="evaluate", session=session.http.uid, target=uid, stop=stop["id"], frame=body.get("frame") or 0,
        expression=expression, path=path, view=view, offset=offset if paged else 0))
    rows = reply["values"]
    if paged:
        shown = [item(row) for row in rows[:ITEMS]]
        return dict(items=shown, total=reply["count"], nextOffset=following(offset, len(shown), reply["count"]))
    if rows and "path" not in rows[0]:
        return dict(error=rows[0]["value"])
    if view == "none":
        return whole(rows[0], offset)
    shown = [brief(row) for row in rows[offset:offset + ROWS]]
    return dict(variables=shown, total=len(rows), nextOffset=following(offset, len(shown), len(rows)))


def brief(row):
    result = dict(name=row["name"], type=row["type"], value=cut(row["value"], BRIEF))
    modes = ["properties"] if row.get("expandable") else []
    if row.get("collection"):
        modes.append(row["collection"])
    if modes:
        result["expand"] = modes
    return result


def item(row):
    result = brief(row)
    fields = row["fields"]
    if fields:
        result["fields"] = {field["name"]: cut(field["value"], FIELD) for field in fields[:FIELDS]}
    if len(fields) > FIELDS:
        result["fieldsTotal"] = len(fields)
    return result


def whole(row, offset):
    text = row["value"]
    part = text[offset:offset + TEXT]
    result = dict(brief(row), value=part, length=len(text), nextOffset=following(offset, len(part), len(text)))
    if len(text) >= PLATFORM_TEXT:
        result["note"] = f"1С отдаёт первые {PLATFORM_TEXT} знаков. Остальное: Сред(выражение, {PLATFORM_TEXT + 1}, {TEXT})"
    return result


def source(workspace, path):
    dump, rel, _ = workspace.resolve(path)
    if dump.external or rel.rpartition("Ext/")[2][:-4] not in PROPERTIES:
        raise ValueError("Точку останова можно поставить только в модуль конфигурации или расширения")
    file = dump.path(rel)
    if not file.is_file():
        raise ValueError("Нет такого модуля: " + rel)
    return file.read_text("utf-8-sig").split("\n")


def points(workspace, body):
    if body["do"] == "list":
        return listed(workspace, body)
    if not body.get("modulePath") or not body.get("line"):
        raise ValueError("Укажите modulePath и line")
    path, line = prefix(body["project"]) + body["modulePath"], body["line"]
    with workspace.writer:
        stored = next((p for p in breakpoints.read(workspace) if (p["path"], p["line"]) == (path, line)), None)
        if body["do"] == "remove":
            if not stored:
                raise ValueError("В этой строке нет точки останова")
            edit = dict(path=path, line=line, remove=True)
        else:
            lines = source(workspace, path)
            code = lines[line - 1].strip() if line <= len(lines) else ""
            if not code or code.startswith("//"):
                raise ValueError(f"В строке {line} сохранённого модуля нет кода")
            if stored and stored["code"] != code:
                stored = None
            edit = dict(path=path, line=line, code=code, enabled=True, condition="")
            if stored:
                edit.update(enabled=stored["enabled"], condition=stored["condition"])
            edit.update({key: body[key] for key in ("enabled", "condition") if key in body})
            edit["condition"] = edit["condition"].strip()
            if "condition" in body:
                require_consent(edit["condition"], body)
        session = current(workspace)
        active = bool(session and prefix(body["project"]) in session.modules.roots)
        base = (stored or {}).get("base", line)
        if active:
            send(session, edit, base)
        breakpoints.edit(workspace, edit)
    result = dict(project=named(workspace, path)["project"], modulePath=body["modulePath"], line=line, session=active)
    if edit.get("remove"):
        return dict(result, removed=True)
    result.update(code=cut(edit["code"], FIELD), condition=edit["condition"], enabled=edit["enabled"])
    if active and (not base or changed(workspace, session, path)):
        result["warning"] = ("Модуль изменён после начала отладки. Если база не обновлена, строки в ней другие "
                             "и точка сработает только после обновления базы и нового запуска отладки.")
    return result


def send(session, edit, base):
    """The page may be closed, so the session gets the point at once. An open page corrects the line of the base."""
    with session.lock:
        rows = [p for p in session.settings["points"] if (p["path"], p["line"]) != (edit["path"], base)]
        if base and not edit.get("remove"):
            rows.append(dict(path=edit["path"], line=base, condition=edit["condition"], enabled=edit["enabled"]))
        session.command(dict(op="points", agent=True, session=session.http.uid, version=session.version, points=rows))


def listed(workspace, body):
    key, offset = body["project"], body.get("offset", 0)
    scopes = {prefix(p["id"]) for p in workspace.state["projects"]
              if key == p["id"] or p["kind"] == "extension" and p.get("owner") == key}
    rows = []
    for point in breakpoints.read(workspace):
        path = point["path"]
        scope = path.partition("/")[0] + "/" if path.startswith("@") else ""
        if scope in scopes and body.get("modulePath") in (None, path.removeprefix(scope)):
            rows.append(point)
    rows.sort(key=lambda p: (p["path"], p["line"]))
    shown = []
    for point in rows[offset:offset + ROWS]:
        row = dict(named(workspace, point["path"]), line=point["line"], enabled=point["enabled"],
                   condition=point["condition"], code=cut(point["code"], FIELD))
        try:
            found = source(workspace, point["path"])[point["line"] - 1].strip() == point["code"]
        except (OSError, ValueError, IndexError):
            found = False
        if not found:
            row["codeChanged"] = True
        shown.append(row)
    return dict(breakpoints=shown, total=len(rows), nextOffset=following(offset, len(shown), len(rows)))
