"""One debugger per desktop workspace. Only the listener consumes server events."""

from language import error_text, localized, render, tr
from contextlib import ExitStack
from queue import SimpleQueue
from subprocess import TimeoutExpired
from threading import Condition, Event, RLock, Thread
from time import monotonic, sleep, time
from uuid import uuid4

import debug_measures
from debug_http import DebugHTTP, decode, values
from debug_modules import Modules
from stop_rules import validate, wire
from storage import workspace_runtime

CURSOR_INTERRUPTED = tr.mark("Связь прерывалась, переход до курсора отменён")


def target_info(node):
    return {
        "id": node.findtext("id"),
        "kind": node.findtext("targetType", ""),
        "user": node.findtext("userName", ""),
        "number": node.findtext("seanceNo", ""),
    }


def error_view(event, resolve):
    """The place and the text of the error whose window asks to open the module."""
    records = event.findall("errorInfo")
    # Records go from the outer exception to the inner one. Some have a line only in the exception.
    lines = [(int(row.findtext("lineNo") or 0), row) for row in reversed(records)]
    lines += [(int(row.find("exception").get("line") or 0), row)
              for row in reversed(records) if row.find("exception") is not None]
    line, record = next((item for item in lines if item[0] > 0), (0, event))
    causes = []
    node = event.find("errorInfo/exception")
    while node is not None:
        causes.append(node.findtext("message") or node.findtext("descr", ""))
        node = node.find("inner")
    if not any(causes):
        causes = [decode(row.findtext("descr")) for row in records]
    text = " → ".join(" ".join(cause.split()) for cause in reversed(causes) if cause.strip())
    module = record.find("moduleID")
    return {
        "text": text[:500] or tr.shared("Ошибка 1С"),
        "module": record.findtext("moduleName", ""),
        "line": line,
        "path": resolve(module) if line and module is not None else "",
    }


def matches(target, types, users):
    return target["kind"] in types and (not users or target["user"].casefold() in users)


class DebugSession:
    def __init__(self, alias, app, projects, *, on_stop=None, agent=None):
        self.alias = alias
        self.resources = ExitStack()
        self.modules = Modules(app["owner"], projects)
        self.rebuilt = SimpleQueue()
        self.client = None
        self.mcp_owned = False
        self.base = app["base"].copy()
        self.application = self.base["name"]
        self.agent = agent
        self.on_stop = on_stop
        self.lock = RLock()
        self.calculated = Condition(self.lock)
        self.pending = {}
        self.done = Event()
        self.targets = {}
        self.connected = set()
        self.excluded = set()
        self.stops = {}
        self.recheck_stops = False
        self.failures = {}
        self.error_view = None
        self.error = ""
        self.monitor_error = ""
        self.listener_error = ""
        self.reported = {"listener": {}, "monitor": {}, "runtime": {}}
        self.measure_id = ""
        self.measure_error = ""
        self.recording = False
        self.rows = {}
        self.version = 0
        self.started = time()
        self.settings = {}
        self.point_groups = {}  # Latest permanent points, even if a module has since disappeared.
        self.cursor = None
        self.restore_pending = False
        self.quiet = set()  # The targets that an agent steps through.
        self.kept = None  # The last value that an agent reads in parts.

    def start(self, server, settings, password):
        try:
            address = self.resources.enter_context(server)
            self.http = DebugHTTP(address, self.alias)
            self.http.attach(password)
            # 仅在注册成功后才需要断开，先断开再释放本会话启动的服务器。
            self.resources.callback(self.detach)
            self.http.initial()
            self.configure(settings)
            if settings.get("measure"):
                self.measure(True)
            self.discover()
            Thread(target=localized(self.listen), daemon=True, name="1C debug events").start()
            Thread(target=localized(self.monitor), daemon=True, name="1C debug targets").start()
            return address
        except Exception:
            self.close()
            raise

    def send_points(self, groups):
        if self.cursor:
            key, line = self.cursor["key"], self.cursor["line"]
            # Only the wire copy replaces a condition. None means a temporary point.
            groups = groups.copy()
            groups[key] = [p for p in groups.get(key, []) if p[0] != line] + [(line, None)]
        self.http.breakpoints(groups)
        self.restore_pending = False

    def set_points(self, rows):
        self.point_groups = self.modules.points(rows)
        self.settings["points"] = rows
        # 发送失败时保留最新列表，下一次心跳或单步前重试。
        self.restore_pending = True
        self.send_points(self.point_groups)

    def check_cursor(self, detached=None):
        if not self.cursor:
            return
        uid, number = self.cursor["target"], self.cursor["number"]
        # A server call can end before execution reaches the cursor in the client.
        if uid == detached:
            self.cancel_cursor()
        elif uid not in self.connected and not any(
            number and t["number"] == number for key, t in self.targets.items() if key in self.connected
        ):
            self.cancel_cursor()

    def cancel_cursor(self, *, interrupted=False):
        if not self.cursor:
            return
        self.cursor = None
        self.restore_pending = True
        if interrupted:
            # The server may still be silent. Wait for a successful ping.
            self.error = CURSOR_INTERRUPTED
        else:
            self.restore_points()

    def restore_points(self):
        if self.restore_pending:
            try:
                self.send_points(self.point_groups)
            except ValueError as exc:
                # Do not lose other events in this reply. Retry after the next successful ping.
                self.listener_error = error_text(exc)
                self.calculated.notify_all()

    def run_to_cursor(self, uid, body):
        line, path = body.get("line"), body.get("path")
        if not isinstance(path, str) or type(line) is not int or line < 1:
            raise ValueError(tr("Выберите строку в модуле"))
        groups = self.modules.points([dict(path=path, line=line, condition="", enabled=True)])
        if not groups:
            raise ValueError(tr("Этот модуль не входит в отлаживаемую конфигурацию"))
        self.cursor = dict(target=uid, number=self.targets[uid]["number"], key=next(iter(groups)), path=path, line=line)
        try:
            self.send_points(self.point_groups)
            self.http.step(uid, "Continue")
        except ValueError:
            self.cancel_cursor()
            raise

    def configure(self, changes):
        """Rules for errors come without the other settings, which stay as they are."""
        settings = {**self.settings, **changes}
        types = settings["types"]
        if not types or not all(isinstance(t, str) and t.isalnum() for t in types):
            raise ValueError(tr("Выберите типы предметов отладки"))
        users = {u.strip().casefold() for u in settings["users"] if u.strip()}
        validate(settings)
        if "points" in changes:
            self.set_points(settings["points"])
        # A type-only subscription must never attach another user's session.
        self.http.auto([] if users else types)
        # The last one: after a refusal 1C has the old rules, as the window shows.
        self.http.errors(*wire(settings))
        self.types, self.users = types, users
        self.settings = settings

    def accept(self, target):
        return matches(target, self.types, self.users)

    def remember_client(self, node):
        if self.agent and node.findtext("targetType") in {"ManagedClient", "WebClient"}:
            self.agent.remember_debug_client(node.findtext("seanceId", ""), self.client)

    def discover(self):
        items = self.http.send("getDbgTargets").findall("id")
        available = {node.findtext("id"): target_info(node) for node in items}
        self.targets = {uid: t for uid, t in available.items() if uid and self.accept(t)}
        self.connected.intersection_update(available)
        self.excluded.intersection_update(available)
        for uid in self.stops.keys() - self.targets.keys():
            self.stops.pop(uid)
        # Keep the connection until 1C accepts the request, so the next poll retries it.
        unwanted = self.connected - self.targets.keys()
        if unwanted:
            self.http.connect_targets(unwanted, False)
            self.connected.difference_update(unwanted)
            for uid in unwanted:
                self.check_cursor(detached=uid)
        pending = self.targets.keys() - self.connected - self.excluded
        if pending:
            self.http.connect_targets(pending, True)
            self.connected.update(pending)
        self.check_cursor()
        if self.agent:
            for node in items:
                if node.findtext("id") in self.connected:
                    self.remember_client(node)

    def refresh_stops(self):
        # Even two targets with stopByBP=true can resume together. Only 1C knows which still wait.
        if self.stops:
            resumed = self.stops.keys() - self.http.halted()
            for uid in resumed:
                self.stops.pop(uid)
            if resumed:
                self.calculated.notify_all()

    def monitor(self):
        while not self.done.wait(0.35 if self.users else 2):
            try:
                with self.lock:
                    if not self.active():
                        return
                    self.discover()
                    if self.recheck_stops:
                        self.refresh_stops()
                        self.recheck_stops = False
                    self.monitor_error = ""
                    self.reported["monitor"].clear()
            except ValueError as exc:
                with self.lock:
                    self.monitor_error = error_text(exc)
                    self.cancel_cursor(interrupted=True)
                    self.calculated.notify_all()

    def listen(self):
        while not self.done.is_set():
            try:
                reply = self.http.send("pingDebugUIParams")
                with self.lock:
                    if self.done.is_set():
                        return
                    self.listener_error = ""
                    # 发布回调持有工作区锁，网络请求只由调试线程发起。
                    while not self.rebuilt.empty():
                        project = self.rebuilt.get()
                        if "@" + project + "/" in self.modules.roots:
                            self.modules.rebuilt(project)
                            self.restore_pending = True
                    self.restore_points()
                    self.failures.clear()
                    for event in reply.findall("result"):
                        self.event(event)
                    if not self.listener_error:
                        self.reported["listener"].clear()
                if not len(reply):
                    self.done.wait(0.08)
            except (ValueError, OSError, AttributeError, KeyError, ArithmeticError) as exc:
                if not self.done.is_set():
                    with self.lock:
                        self.listener_error = error_text(exc)
                        self.cancel_cursor(interrupted=True)
                        self.calculated.notify_all()
                    self.done.wait(1)

    def event(self, event):
        command = event.findtext("cmdID")
        if command == "exprEvaluated":
            result = event.find("evalExprResBaseData")
            ticket = result.findtext("expressionResultID")
            if ticket in self.pending:
                self.pending[ticket] = result
                self.calculated.notify_all()
            return
        if command == "measureResultProcessing":
            version = self.version
            for report in event.findall("measure"):
                self.report(report)
            # The stop command can return before the reports from one or more targets.
            if not self.recording and version != self.version:
                self.save_measure()
            return
        node = event.find("targetID")
        if node is None:
            return
        target = target_info(node)
        uid = target["id"]
        if command == "targetQuit":
            self.connected.discard(uid)
            self.targets.pop(uid, None)
            self.stops.pop(uid, None)
            self.check_cursor()
            return
        if uid in self.excluded or not self.accept(target):
            if command in ("targetStarted", "callStackFormed"):
                self.http.connect_targets([uid], False)
            return
        if command == "errorViewInfo":
            # The target may have ended already, so it is not added to the list.
            self.error_view = error_view(event, self.modules.resolve)
            if self.on_stop:
                self.on_stop(error_view=True)
            return
        self.connected.add(uid)
        self.targets[uid] = target
        self.remember_client(node)
        if command == "callStackFormed":
            frames = []
            for row in event.findall("callStack"):
                module = row.find("moduleID")
                frames.append(
                    {
                        "name": decode(row.findtext("presentation")),
                        "line": int(row.findtext("lineNo", "0")),
                        "path": self.modules.resolve(module) if module is not None else "",
                    }
                )
            if frames:
                # The wire stack starts at the caller. Evaluation levels count from the callee.
                frames.reverse()
                newly_stopped = uid not in self.stops
                # Another target can reach the cursor before we observe it running.
                reached = self.cursor and (frames[0]["path"], frames[0]["line"]) == (self.cursor["path"], self.cursor["line"])
                if newly_stopped or reached:
                    self.cancel_cursor()
                    if self.error == CURSOR_INTERRUPTED:
                        self.error = ""
                self.stops[uid] = {"id": str(uuid4()), "frames": frames, "error": self.failures.pop(uid, "")}
                # The error of this stop belongs to its line, not to the whole session.
                if self.error == self.stops[uid]["error"]:
                    self.error = ""
                self.calculated.notify_all()
                if newly_stopped and self.on_stop and uid not in self.quiet:
                    self.on_stop()
        elif command in ("rteProcessing", "rteOnBPConditionProcessing"):
            message = event.findtext(".//descr") or event.findtext(".//message", tr.shared("Ошибка 1С"))
            # 1C sends the stack and its error as two events of one reply, in any order.
            self.failures[uid] = message
            if uid in self.stops:
                self.stops[uid]["error"] = message
            else:
                self.error = message
                # Two runtime exceptions can have exactly the same text.
                self.reported["runtime"].clear()
                self.calculated.notify_all()

    def measure(self, enable):
        if enable == self.recording:
            return
        uid = str(uuid4()) if enable else ""
        self.http.measure(uid)
        self.recording = enable
        if enable:
            self.measure_id = uid
            self.measure_runtime = workspace_runtime()
            self.measure_date = time()
            self.measure_saved = False
            self.measure_error = ""
            self.rows.clear()
            self.version += 1
        else:
            self.finish_measure()

    def finish_measure(self):
        self.recording = False
        self.measure_duration = max(0, time() - self.measure_date)
        self.save_measure()

    def save_measure(self):
        if not self.rows or self.measure_runtime is None:
            return
        try:
            debug_measures.save(self.measure_runtime, self.measure_id.replace("-", ""), self.application,
                                self.measure_date, self.measure_duration, list(self.rows.values()),
                                update=self.measure_saved)
            self.measure_saved = True
            self.measure_error = ""
        except (ValueError, OSError) as exc:
            self.measure_error = tr.shared("Не удалось сохранить замер. {exc}", {"exc": error_text(exc)})

    def report(self, report):
        if not self.measure_id or report.findtext("sessionID") != self.measure_id:
            return
        target = target_info(report.find("targetID"))
        if not self.accept(target):
            return
        frequency = int(report.findtext("performanceFrequency", "0"))
        if frequency <= 0:
            return
        for module in report.findall("moduleData"):
            mid = module.find("moduleID")
            path = self.modules.resolve(mid)
            name = path or (mid.findtext("objectID", "") + " · " + mid.findtext("propertyID", ""))
            lines = module.findall("lineInfo")
            source = self.modules.source(path, {int(line.findtext("lineNo")) for line in lines})
            for line in lines:
                number = int(line.findtext("lineNo"))
                key = (name, number, target["kind"])
                row = self.rows.setdefault(
                    key,
                    {
                        "name": name,
                        "path": path,
                        "line": number,
                        "kind": target["kind"],
                        "code": source.get(number, ""),
                        "count": 0,
                        "pure": 0,
                        "total": 0,
                        "calls": 0,
                    },
                )
                row["count"] += int(line.findtext("frequency", "0"))
                row["pure"] += int(line.findtext("pureDurability", "0")) / frequency
                row["total"] += int(line.findtext("durability", "0")) / frequency
                row["calls"] += int(line.findtext("serverCallSignal", "0"))
        self.version += 1

    def evaluate(self, uid, stop, frame, expression, path, view, offset):
        # 1С может вернуть результат прямо в ответе или отдельным событием.
        ticket = str(uuid4())
        self.pending[ticket] = None
        try:
            result = self.http.evaluate(uid, frame, expression, path, ticket, view, offset)
            if result is None:
                self.calculated.wait_for(
                    lambda: (
                        self.pending[ticket] is not None
                        or self.done.is_set()
                        or self.stops.get(uid) is not stop
                    ),
                    timeout=6,
                )
                result = self.pending[ticket]
            if self.done.is_set() or self.stops.get(uid) is not stop:
                raise ValueError(tr("Остановка уже неактуальна"))
            if result is None or result.findtext("expressionResultID") != ticket:
                raise ValueError(tr("Нет результата вычисления от 1С"))
            return values(result, expression, path, view, offset)
        finally:
            self.pending.pop(ticket)

    def wait_stop(self, known, seconds, reader=None):
        """Wake once per error and MCP connection. Keep server failures visible until recovery."""
        def unread():
            for source, error in (("listener", self.listener_error), ("monitor", self.monitor_error), ("runtime", self.error)):
                if error and error is not CURSOR_INTERRUPTED and self.reported[source].get(reader) != error:
                    return source, error

        with self.lock:
            self.calculated.wait_for(
                lambda: self.done.is_set() or unread()
                or any(stop["id"] not in known for stop in self.stops.values()),
                timeout=max(0, seconds),
            )
            pending = unread()
            if pending:
                source, error = pending
                self.reported[source][reader] = error
                return error
            return self.listener_error or self.monitor_error

    def command(self, body):
        with self.lock:
            op = body["op"]
            if op == "state" and not self.active():
                return {}
            if self.done.is_set() or (op != "state" and body.get("session") != self.http.uid):
                raise ValueError(tr("Сеанс отладки изменился"))
            if op == "terminate":
                if not self.can_terminate():
                    raise ValueError(tr("У сеанса нет работающего клиента, запущенного отладчиком"))
                self.terminate_client()
            if op in ("disconnect", "terminate"):
                self.close()
                return {}
            if op != "state" and self.error == CURSOR_INTERRUPTED:
                self.error = ""
            if op == "configure":
                self.configure(body["settings"])
                if "types" in body["settings"]:
                    try:
                        self.discover()
                    except ValueError as exc:
                        self.monitor_error = error_text(exc)
                        self.calculated.notify_all()
            elif op == "target":
                uid = body["target"]
                if uid not in self.targets:
                    raise ValueError(tr("Предмет отладки больше не доступен"))
                enable = body["enabled"] is True
                self.http.connect_targets([uid], enable)
                if enable:
                    self.excluded.discard(uid)
                    self.connected.add(uid)
                else:
                    self.excluded.add(uid)
                    self.connected.discard(uid)
                    self.stops.pop(uid, None)
                    self.check_cursor(detached=uid)
                    self.calculated.notify_all()
            elif op == "cancelCursor":
                self.cancel_cursor()
            elif op == "points":
                self.set_points(body["points"])
            elif op == "measure":
                self.measure(body["enabled"] is True)
            elif op in ("Step", "StepIn", "StepOut", "Continue", "RunToCursor", "evaluate", "modify"):
                uid = body["target"]
                stop = self.stops.get(uid)
                if not stop or body.get("stop") != stop["id"]:
                    raise ValueError(tr("Остановка уже неактуальна"))
                if op in ("evaluate", "modify"):
                    frame = body["frame"]
                    if type(frame) is not int or not 0 <= frame < len(stop["frames"]):
                        raise ValueError(tr("Выберите кадр стека"))
                    expression = body.get("expression")
                    path = body.get("path", [])
                    if expression is not None and (not isinstance(expression, str) or not expression.strip()):
                        raise ValueError(tr("Укажите выражение BSL"))
                    if not isinstance(path, list) or any(
                        not (isinstance(segment, str) and segment or type(segment) is int and segment >= 0)
                        for segment in path
                    ):
                        raise ValueError(tr("Недопустимый путь к значению"))
                    if op == "modify":
                        new_expression = body.get("newExpression")
                        if expression is None or not isinstance(new_expression, str) or not new_expression.strip():
                            raise ValueError(tr("Укажите выражение для нового значения"))
                        self.http.modify(uid, frame, expression, path, new_expression)
                        return {"modified": True}
                    view = body.get("view", "context" if expression is None else "none")
                    offset = body.get("offset", 0)
                    if view not in ("none", "context", "collection", "enum") or type(offset) is not int or offset < 0:
                        raise ValueError(tr("Недопустимый режим просмотра значения"))
                    if expression is None and (path or view != "context"):
                        raise ValueError(tr("Укажите выражение BSL"))
                    return self.evaluate(uid, stop, frame, expression, path, view, offset)
                if op == "RunToCursor":
                    self.run_to_cursor(uid, body)
                else:
                    if self.restore_pending:
                        self.send_points(self.point_groups)
                    self.http.step(uid, op)
                self.error = ""
                self.stops.pop(uid)
                self.calculated.notify_all()
                try:
                    self.refresh_stops()
                except ValueError as exc:
                    # The command succeeded. Keep unconfirmed stops until the next target poll.
                    self.monitor_error = error_text(exc)
                # A target may not have picked up the command yet.
                self.recheck_stops = bool(self.stops)
            elif op != "state":
                raise ValueError(tr("Неизвестная команда отладчика"))
            result = {
                "session": self.http.uid,
                "address": self.http.address,
                "application": self.application,
                "targets": [dict(t, connected=uid in self.connected) for uid, t in self.targets.items()],
                "stops": {uid: dict(stop, error=render(stop["error"])) for uid, stop in self.stops.items()},
                "error": render(self.listener_error or self.monitor_error or
                                (tr(CURSOR_INTERRUPTED) if self.error is CURSOR_INTERRUPTED else self.error)),
                "recording": self.recording,
                "measureError": render(self.measure_error),
                "measureId": self.measure_id.replace("-", ""),
                "canTerminate": self.can_terminate(),
                "version": self.version,
            }
            if self.mcp_owned:
                result["mcpOwned"] = True
            if self.cursor and not body.get("agent"):
                result["cursor"] = dict(path=self.cursor["path"], line=self.cursor["line"])
            if self.error_view and not body.get("agent"):
                # Given out once: a reload of the page must not open the module again.
                result["errorView"] = dict(self.error_view, text=render(self.error_view["text"]))
                self.error_view = None
            if op == "measure" or body.get("version") != self.version or body.get("session") != self.http.uid:
                result["rows"] = [dict(row) for row in self.rows.values()]
            if body.get("session") != self.http.uid:
                result["settings"] = self.settings.copy()
            return result

    def can_terminate(self):
        return self.client is not None and self.client.poll() is None

    def terminate_client(self):
        try:
            self.client.terminate()
            try:
                self.client.wait(timeout=5)
            except TimeoutExpired:
                self.client.kill()
                self.client.wait(timeout=5)
        except (OSError, TimeoutExpired) as exc:
            if self.client.poll() is None:
                raise ValueError(tr("Не удалось завершить клиент 1С")) from exc

    def terminate_for_update(self, activity):
        with self.lock:
            if not self.can_terminate():
                return
            activity.step(tr("Завершение клиента отладки"))
            if self.agent and not self.done.is_set():
                try:
                    self.discover()
                except ValueError as exc:
                    self.monitor_error = error_text(exc)
            self.terminate_client()
            self.close()

    def active(self):
        # F5 and connection checks hold the workspace guard. A busy session still owns its resources.
        if not self.lock.acquire(blocking=False):
            return True
        try:
            if self.client is not None and self.client.poll() is not None:
                self.close()
            return not self.done.is_set()
        finally:
            self.lock.release()

    def detach(self):
        """1C does not go on by itself from a stop, and the local debug server ends right after this."""
        self.http.deadline = monotonic() + 3
        # First of all nothing may stop 1C again.
        actions = [lambda: self.http.breakpoints({}), lambda: self.http.errors(False, []), self.release]
        if self.client is not None and self.client.poll() is not None:
            # The user has ended the client: its code on the server must not run on from the stop.
            actions = actions[:1] if self.cursor or self.restore_pending else []
        for action in (*actions, lambda: self.http.send("detachDebugUI")):
            try:
                action()
            except ValueError:
                pass

    def release(self):
        """Continue all stopped targets. The second look finds those that were just stopping.
        The pause also gives 1C the time to take the command from the server."""
        halted, quiet = set(self.stops), 0
        for _ in range(5):
            for uid in halted:
                try:
                    self.http.step(uid, "Continue")
                except ValueError:
                    pass  # The target may have ended.
            sleep(0.1)
            halted = self.http.halted()
            quiet = 0 if halted else quiet + 1
            if quiet == 2:
                return

    def close(self):
        with self.lock:
            if self.done.is_set():
                return
            if self.mcp_owned and self.can_terminate():
                self.terminate_client()
            self.done.set()
            if self.recording:
                self.finish_measure()
            self.calculated.notify_all()
            self.resources.close()
            self.cursor = None
            self.restore_pending = False
