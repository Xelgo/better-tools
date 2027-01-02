"""Inspect and control the window's session. Launch ownership is handled by debug_launch."""

import json
import re
from time import monotonic, sleep
from uuid import uuid4

import breakpoints
from debug_modules import PROPERTIES
from language import render, tr
from projects import prefix

START = tr.mark("Отладка не запущена. Вызовите debug_start или попросите пользователя нажать F5 и повторите debug_read с waitSeconds.")
PROXY_START = tr.mark("Отладка не запущена. Попросите пользователя нажать F5 в IDE и повторите debug_read с waitSeconds.")
RUNNING = ("Программа выполняется. Ждите остановки через debug_read с waitSeconds "
           "или попросите пользователя выполнить нужное действие в 1С.")
GONE = "Этой остановки уже нет, программа пошла дальше. Получите новую через debug_read."
CONSENT = ("В выражении есть вызов, он может изменить данные. Покажите выражение пользователю "
           "и после его согласия повторите с confirm=true.")
CHANGED = "Пользователь изменил или снял точку, которую ставили вы. Проверьте debug_breakpoints list."
STEPS = {"continue": "Continue", "over": "Step", "into": "StepIn", "out": "StepOut"}
VIEWS = {"properties": "context", "collection": "collection", "enum": "enum"}
MAX_WAIT = 30
ROWS, ITEMS, FIELDS = 50, 20, 30
PAGE = 16000  # The characters of one page of rows.
BRIEF, FIELD, TEXT = 300, 100, 4000
PLATFORM_TEXT = 16384  # 1C cuts a longer presentation, see debug_http.calculation.

LITERAL = re.compile(r"""\"(?:[^"]|"")*"|'[^'"]*'""")
# A comment, a literal of several lines and an unpaired quote can hide a call.
UNCLEAR = re.compile(r"""["']|//|[\])]\s*\(""")
CALL = re.compile(r"(\.?)\s*([^\W\d]\w*)\s*\(")
OPERATORS = {"и", "или", "не", "and", "or", "not"}
HARMLESS = {"сред", "mid", "лев", "left", "прав", "right", "стрдлина", "strlen", "значениезаполнено", "valueisfilled",
            "типзнч", "typeof", "тип", "type"}


def has_call(expression):
    """If it is not clear, the answer is yes: the user decides."""
    code = LITERAL.sub(" ", expression)
    return len(expression.splitlines()) > 1 or bool(UNCLEAR.search(code)) or any(
        dot or name.casefold() not in OPERATORS | HARMLESS for dot, name in CALL.findall(code))


def require_consent(expression, body, *, stored=False):
    if has_call(expression) and body.get("confirm") is not True:
        raise ValueError(f"{CONSENT}\n{expression}" if stored else CONSENT)


def cut(text, size):
    return text if len(text) <= size else f"{text[:size]}… [всего знаков: {len(text)}]"


def fit(rows):
    """A page of a wide table is shorter, the next offset goes on from it."""
    shown, size = [], 0
    for row in rows:
        size += len(json.dumps(row, ensure_ascii=False))
        if shown and size > PAGE:
            break
        shown.append(row)
    return shown


def following(offset, shown, total):
    end = offset + shown
    return end if shown and end < total else None


def request(workspace, body, launch=None):
    action = body["action"]
    if action == "breakpoints":
        return points(workspace, body)
    deadline = monotonic() + min(max(body.get("waitSeconds", 0), 0), MAX_WAIT)
    overview = action == "read" and "stopId" not in body
    if (overview and launch and not launch.ready.is_set() and launch.owner == body.get("owner")
            and launch.project == body["project"]):
        body = {"operationId": launch.id, **body}
    if action == "read" and "operationId" in body:
        if not launch:
            raise ValueError(tr("Запуск отладки изменился. Проверьте сеанс через debug_read."))
        launch.check_owner(body)
        launch.ready.wait(max(0, deadline - monotonic()) if overview else 0)
        if not launch.session or launch.done.is_set():
            return launch.result
        session = launch.session
    else:
        session = current(workspace, deadline if overview else 0)
    if not session:
        hint = tr(PROXY_START if body.get("sharedAdapter") else START)
        if overview:
            return dict(connected=False, next=hint)
        raise ValueError(hint)
    if prefix(body["project"]) not in session.modules.roots:
        raise ValueError("Отладка идёт в другом проекте. Проверьте projectName, база отладки: " + session.application)
    if action == "control":
        return control(workspace, session, body, deadline)
    if not overview:
        return inspect(workspace, session, body)
    error = session.wait_stop(set(), deadline - monotonic(), body.get("owner"))
    result = state(workspace, session, targets=True, error=error, shared=body.get("sharedAdapter"))
    if launch and launch.session is session and launch.owner == body.get("owner"):
        if not result["connected"]:
            return launch.stop()
        result.update(operationId=launch.id, state="stopped" if result["stops"] else "running",
                      message=launch.result["message"], applicationId=launch.app["id"])
        if "warning" in launch.result:
            result["warning"] = launch.result["warning"]
        if "updateSkipped" in launch.result:
            result["updateSkipped"] = launch.result["updateSkipped"]
    return result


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


def state(workspace, session, known=(), targets=False, *, error=None, shared=False):
    with session.lock:
        if not session.active():
            return dict(connected=False, next=tr(PROXY_START if shared else START))
        found = dict(session.targets)
        connected = set(session.connected)
        paused = [(uid, dict(stop)) for uid, stop in session.stops.items()]
        if error is None:
            error = session.listener_error or session.monitor_error or session.error
    # Files are read without the lock of the session: the workspace has a lock of its own.
    paused.sort(key=lambda row: row[1]["id"] in known)
    stops = []
    for uid, stop in paused:
        target = found.get(uid, {})
        row = dict(stopId=stop["id"], target=target.get("kind", ""), user=target.get("user", ""),
                   number=target.get("number", ""), depth=len(stop["frames"]),
                   **place(workspace, session, stop["frames"], 0))
        if stop["error"]:
            row["error"] = cut(render(stop["error"]), BRIEF)
        stops.append(row)
    result = dict(connected=True, application=session.application, stops=stops)
    if targets:
        stopping = {uid for uid, _ in paused}
        result["targets"] = [dict(kind=t["kind"], user=t["user"], number=t["number"],
                                  connected=uid in connected, stopped=uid in stopping)
                             for uid, t in list(found.items())[:ITEMS]]
        result["targetsTotal"] = len(found)
    if error:
        result["error"] = cut(render(error), BRIEF)
    if breakpoints.overridden(workspace):
        result["breakpointsChanged"] = CHANGED
    if not error and all(row["stopId"] in known for row in stops):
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
        if session.mcp_owned:
            raise ValueError(tr("Для остановки своего сеанса вызовите debug_stop с operationId из debug_start."))
        if body.get("confirm") is not True:
            raise ValueError("Отладку начал пользователь. Отключайте её с confirm=true и только по его просьбе.")
        session.command(dict(op="disconnect", session=session.http.uid))
        return dict(connected=False)
    with session.lock:
        uid, stop = stopped(session, body.get("stopId"))
        known = {row["id"] for row in session.stops.values()}
        # The window comes to the front at a breakpoint, but not after each step of the agent.
        if body["do"] != "continue":
            session.quiet.add(uid)
        try:
            session.command(dict(op=STEPS[body["do"]], agent=True, session=session.http.uid, target=uid,
                                 stop=stop["id"], version=session.version))
            error = session.wait_stop(known, deadline - monotonic(), body.get("owner"))
        finally:
            session.quiet.discard(uid)
    return state(workspace, session, known, error=error, shared=body.get("sharedAdapter"))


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
    view = "context" if expression is None else VIEWS[expand] if expand else "none"
    paged = view in ("collection", "enum")
    start, reply = evaluated(session, uid, stop, body, dict(
        frame=body.get("frame") or 0, expression=expression, path=path, view=view, offset=offset if paged else 0))
    rows = reply["values"]
    if paged:
        shown = fit(item(row) for row in rows[offset - start:][:ITEMS])
        return dict(items=shown, total=reply["count"], nextOffset=following(offset, len(shown), reply["count"]))
    if rows and "path" not in rows[0]:
        return dict(error=cut(rows[0]["value"], TEXT))
    if view == "none":
        return whole(rows[0], offset)
    shown = fit(brief(row) for row in rows[offset:offset + ROWS])
    return dict(variables=shown, total=len(rows), nextOffset=following(offset, len(shown), len(rows)))


def evaluated(session, uid, stop, body, request):
    """The parts of one value come from one calculation: a call in the expression does not run again."""
    key = [stop["id"], *(request[name] for name in ("frame", "expression", "path", "view"))]
    with session.lock:
        if body.get("offset") and session.kept and session.kept[0] == key:
            _, start, reply = session.kept
            if start <= request["offset"] < start + len(reply["values"]) or "count" not in reply:
                return start, reply
        for text in (request["expression"] or "", *request["path"]):
            if isinstance(text, str):
                require_consent(text, body)
        try:
            reply = session.command(dict(request, op="evaluate", session=session.http.uid, target=uid, stop=stop["id"]))
        except ValueError as exc:
            raise ValueError(cut(str(exc), TEXT)) from exc
        session.kept = key, request["offset"], reply
        return request["offset"], reply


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
    if rel.rpartition("Ext/")[2][:-4] not in PROPERTIES:
        raise ValueError("Точку останова можно поставить только в модуль BSL")
    file = dump.path(rel)
    if not file.is_file():
        raise ValueError("Нет такого модуля: " + rel)
    return file.read_text("utf-8-sig").split("\n")


def points(workspace, body):
    if body["do"] == "list":
        return listed(workspace, body)
    if not body.get("modulePath") or not body.get("line"):
        raise ValueError("Укажите modulePath и line")
    path, line, remove = prefix(body["project"]) + body["modulePath"], body["line"], body["do"] == "remove"
    with workspace.writer:
        try:
            lines = source(workspace, path)
        except (OSError, ValueError):
            if not remove:
                raise
            lines = []
        places = [(breakpoints.located(lines, p), p) for p in breakpoints.read(workspace) if p["path"] == path]
        found = [p for at, p in places if (at or remove and p["line"]) == line]
        if remove:
            if not found:
                raise ValueError("В этой строке нет точки останова")
            changes = [dict(id=p["id"], remove=True) for p in found]
        else:
            code = lines[line - 1].strip() if line <= len(lines) else ""
            if not code or code.startswith("//"):
                raise ValueError(f"В строке {line} сохранённого модуля нет кода")
            found = sorted(found, key=lambda p: p["line"] != line)[:1]
            change = {key: body[key] for key in ("enabled", "condition") if key in body}
            if "condition" in change:
                change["condition"] = change["condition"].strip()
                require_consent(change["condition"], body)
            elif change.get("enabled") is True and found and not found[0]["enabled"]:
                require_consent(found[0]["condition"], body, stored=True)
            if not found:
                change = dict(dict(path=path, condition="", enabled=True), **change)
            changes = [dict(change, id=found[0]["id"] if found else str(uuid4()), line=line, code=code)]
        ids = [change["id"] for change in changes]
        breakpoints.apply(workspace, changes, breakpoints.AGENT, len(lines))
        saved = breakpoints.read(workspace)
        breakpoints.told(workspace, saved, ids)
        point = next((p for p in saved if p["id"] == ids[0]), None)
    # 1C may answer slowly, so the window saves its files meanwhile.
    session = current(workspace)
    active = bool(session and prefix(body["project"]) in session.modules.roots)
    warning = send(workspace, session, ids) if active else ""
    result = dict(project=named(workspace, path)["project"], modulePath=body["modulePath"], line=line, session=active)
    if remove:
        result["removed"] = True
    else:
        result.update(code=cut(point["code"], FIELD), condition=point["condition"], enabled=point["enabled"])
        if active and not warning and changed(workspace, session, path):
            warning = ("Модуль изменён после начала отладки. Если база не обновлена, строки в ней другие "
                       "и точка сработает только после обновления базы и нового запуска отладки.")
    return dict(result, warning=warning) if warning else result


def send(workspace, session, ids):
    """The page may be closed or hidden, so the session gets the points at once. An open page corrects the lines of the base.
    The points are taken under the lock of the session: of two changes at a time the last one reaches 1C."""
    with session.lock:
        lines = {p.get("id"): p["line"] for p in session.settings["points"]}
        rows = [p for p in session.settings["points"] if p.get("id") not in ids]
        warning = ""
        for point in filter(None, (breakpoints.last(workspace, uid) for uid in ids)):
            line = lines.get(point["id"], point.get("base", point["line"]))
            if not line or point["enabled"] and any(
                    p["enabled"] and (p["path"], p["line"]) == (point["path"], line) for p in rows):
                warning = ("Точка сохранена, но в 1С не отправлена: модуль изменён после начала отладки, и её строка в базе "
                           "неизвестна. Её уточнит открытое окно IDE, иначе точка сработает после обновления базы "
                           "и нового запуска отладки.")
                continue
            rows.append(dict(id=point["id"], path=point["path"], line=line, condition=point["condition"],
                             enabled=point["enabled"]))
        try:
            session.command(dict(op="points", agent=True, session=session.http.uid, version=session.version, points=rows))
        except ValueError as exc:
            warning = f"Изменение сохранено, но 1С его не получила. IDE повторит отправку. {cut(str(exc), BRIEF)}"
    return warning


def listed(workspace, body):
    key, offset = body["project"], body.get("offset", 0)
    scopes = {prefix(p["id"]) for p in workspace.state["projects"]
              if key == p["id"] or p["kind"] in ("extension", "external") and p.get("owner") == key}
    rows, texts, saved = [], {}, breakpoints.read(workspace)
    hidden = {point["id"] for point in saved}
    for point in saved:
        path = point["path"]
        scope = path.partition("/")[0] + "/" if path.startswith("@") else ""
        if scope not in scopes or body.get("modulePath") not in (None, path.removeprefix(scope)):
            continue
        if path not in texts:
            try:
                texts[path] = source(workspace, path)
            except (OSError, ValueError):
                texts[path] = []
        line = breakpoints.located(texts[path], point)
        rows.append(dict(point, line=line or point["line"], found=line > 0))
        hidden.remove(point["id"])
    breakpoints.told(workspace, saved, workspace.agent_points.keys() - hidden)
    rows.sort(key=lambda p: (p["path"], p["line"]))
    shown = []
    for point in rows[offset:offset + ROWS]:
        row = dict(named(workspace, point["path"]), line=point["line"], enabled=point["enabled"],
                   condition=point["condition"], code=cut(point["code"], FIELD))
        if not point["found"]:
            row["codeChanged"] = True
        shown.append(row)
    return dict(breakpoints=shown, total=len(rows), nextOffset=following(offset, len(shown), len(rows)))
