"""One MCP launch in the workspace. The open start response belongs to its stdio adapter."""

import json
from contextlib import suppress
from pathlib import Path
from threading import Event
from time import monotonic
from urllib.parse import unquote
from uuid import uuid4

import breakpoints
import client_auth
import debug_agent
import debug_measures
import ide_settings
import server_database
import stop_rules
from base_sessions import designer_busy, lock_error
from language import tr
from storage import root_key
from workspace_mcp import allowed, settings_db


def permission(workspace):
    key = root_key(Path(workspace.state["workspacePath"]))
    with settings_db(workspace.home) as db:
        if not allowed(db, key, "debugStart"):
            raise ValueError(tr('В стартере откройте настройки рабочей области и включите "Разрешить агентам MCP запускать отладку". Затем повторите debug_start.'))


def no_window():
    return tr("Окно IDE не ответило. Проверьте подключение и повторите debug_start.")


def changed():
    return tr("Запуск отладки изменился. Проверьте сеанс через debug_read.")


def available(workspace):
    session = workspace.platform.debug_session
    if session and session.active():
        raise ValueError(tr("Отладка уже запущена. Проверьте сеанс через debug_read."))
    if workspace.busy() or any(p.review for p in workspace.platforms()):
        raise ValueError(tr("База занята. Дождитесь завершения операции в IDE и повторите debug_start."))


def has_drafts(workspace, projects):
    """A language server can retain editor buffers after its page has gone away."""
    for key in projects:
        dump = workspace.dumps.get(key)
        server = workspace.languages.get(dump)
        if not server:
            continue
        root = (server.external_root or dump.root).as_uri() + "/"
        for uri, (_, text) in server.versions.copy().items():
            if uri.startswith(root):
                try:
                    saved = dump.path(unquote(uri[len(root):])).read_text("utf-8-sig")
                except (OSError, ValueError):
                    return True
                if text.replace("\r\n", "\n") != saved:
                    return True
        with server.callers.lock:
            if any(value != server.callers.saved.get(path) for path, value in server.callers.drafts.items()):
                return True
    return False


def saved_points(workspace):
    """Like debugPoints.settle on first load: nearest equal line, first point wins. Ignore old session lines."""
    rows, texts, taken, reset = [], {}, set(), []
    for point in breakpoints.read(workspace):
        # A later window resumes this session without calling tracker.begin().
        if "base" in point:
            reset.append(dict(id=point["id"], base=None))
        path, code, line = point["path"], point["code"], point["line"]
        if path not in texts:
            try:
                texts[path] = debug_agent.source(workspace, path)
            except (OSError, ValueError):
                texts[path] = []
        lines = texts[path]
        if line > len(lines) or lines[line - 1].strip() != code:
            matches = (i for i, text in enumerate(lines, 1) if code and text.strip() == code)
            line = min(matches, key=lambda i: abs(i - point["line"]), default=0)
        if line and (path, line) not in taken:
            taken.add((path, line))
            rows.append(dict(id=point["id"], path=path, line=line, condition=point["condition"], enabled=point["enabled"]))
    if reset:
        breakpoints.apply(workspace, reset, breakpoints.AGENT)
    return rows


class Launch:
    def __init__(self, server, body):
        self.workspace = ws = server.workspace
        self.windows = server.modules
        self.owner = body.get("owner")
        self.project = body["project"]
        self.id = uuid4().hex
        self.revision = ws.state["revision"]
        self.ready = Event()
        self.done = Event()
        self.stopping = False
        self.skip_update = body.get("skipUpdate") is True
        self.session = self.chain = None
        self.deadline = monotonic() + 30
        if not self.owner or not server.mcp_enabled:
            raise ValueError(tr("Подключитесь к MCP рабочей области и повторите debug_start."))
        permission(ws)
        if self.skip_update and body.get("confirm") is not True:
            raise ValueError(tr("Для запуска без обновления базы получите согласие пользователя и передайте confirm=true."))
        previous = server.debug_launch
        if previous and previous.stopping and not previous.done.is_set():
            raise ValueError(tr("Отладка завершается. Дождитесь завершения и повторите debug_start."))
        if (previous and previous.done.is_set() and previous.session and previous.session is ws.platform.debug_session
                and previous.result["state"] == "error" and previous.session.active()):
            raise ValueError(previous.result["error"])
        available(ws)
        if previous and not previous.done.is_set():
            raise ValueError(tr("Отладка уже запускается. Вызовите debug_read с waitSeconds."))
        project = ws.require(ws.state["projects"], self.project)
        owner = project["owner"] if project["kind"] == "extension" else self.project
        key = body.get("applicationId", ws.state["defaults"].get(owner))
        self.app = next((a for a in ws.state["apps"] if a["id"] == key and a["owner"] == owner), None)
        if not self.app:
            raise ValueError(tr("Проверьте привязку приложения в IDE и передайте applicationId из list_projects в debug_start."))
        base = self.app["base"]
        app = dict(id=key, updates=self.app["updates"],
                   base={k: base.get(k) for k in ("kind", "useStandalone", "keepConnection")})
        self.result = dict(state="starting", operationId=self.id, applicationId=key, connected=False,
                           next="debug_read", message=tr("Ожидание ответа окна IDE"))
        self.window = self.windows.debug(app=app, operationId=self.id, revision=self.revision, skipUpdate=self.skip_update)
        if self.window is False:
            raise ValueError(no_window())
        if self.window is None:
            self.result["message"] = tr("Подготовка проверки перед отладкой")
            if has_drafts(ws, self.app["updates"]):
                self.result["warning"] = tr("В службе IDE остались черновики BSL. Для отладки используются сохранённые файлы.")

    def saved_command(self):
        if self.windows.windows:
            raise ValueError(tr("Окно IDE открылось во время запуска. Повторите debug_start для проверки черновиков."))
        if not self.chain:
            saved = ide_settings.load(self.workspace)
            index = saved.get("lastLaunched", saved["selected"])
            self.profile = saved["profiles"][index] if saved["profiles"] else None
            base = self.app["base"]
            if base["kind"] == "server" and not server_database.held(base) and not (self.profile or {}).get("url"):
                raise ValueError(tr("Укажите сервер отладки в конфигурации запуска."))
            if (self.profile or {}).get("client") != "attach":
                return dict(command="debugCheck")
        types = ide_settings.DEBUG_TYPES.copy()
        target = ide_settings.DEBUG_TARGETS[(self.profile or {}).get("client", "thin")]
        if target and target not in types:
            types.append(target)
        settings = dict(stop_rules.load(self.workspace), types=types, users=[], measure=False,
                        points=saved_points(self.workspace))
        return dict(command="debug", profile=self.profile, debugSettings=settings)

    def check_owner(self, body):
        if (self.owner, self.project, self.id) != (body.get("owner"), body["project"], body.get("operationId")):
            raise ValueError(tr("Укажите operationId своего запуска из debug_start. Чужой сеанс остановить нельзя."))

    def finish(self, state, message="", next_call="debug_start"):
        if self.done.is_set():
            return
        if message:
            try:
                message = client_auth.redact(self.app["base"], message)
            except (OSError, ValueError):
                message = tr("Проверьте пароль в свойствах приложения.")
        self.result = dict(self.result, state=state, connected=False, message=message, next=next_call)
        if state == "error":
            self.result["error"] = message
        self.ready.set()
        self.done.set()

    def stop(self):
        with self.workspace.guard:
            if self.done.is_set():
                return self.result
            worker = self.workspace.platform
            if not self.ready.is_set() and self.chain and self.chain == worker.chain_id and worker.busy():
                if self.window is None and worker.question:
                    worker.answer_sessions(worker.question.data["token"], "cancel")
                elif worker.active:
                    with suppress(ValueError):  # The check may already have committed its result.
                        worker.stop_operation(worker.active.token)
            if not self.session:
                self.finish("ended")
                return self.result
            closing = self.stopping
            self.stopping = True
        # The owner, the stream and service shutdown can all request the same stop.
        if closing:
            self.done.wait()
        else:
            error = ""
            try:
                self.session.close()
            except (ValueError, OSError):
                error = tr("Не удалось завершить клиент 1С. Закройте его вручную и повторите debug_start.")
            finally:
                self.finish("error" if error else "ended", error)
        return self.result

    def check_progress(self):
        if not self.chain or self.ready.is_set():
            return
        worker = self.workspace.platform
        job = worker.progress
        if self.chain != worker.chain_id:
            self.finish("error", changed())
        elif job["state"] == "running":
            self.deadline = monotonic() + 30
            self.result = dict(self.result, state="checking", message=job["message"])
        elif self.window is None and (job["state"] == "question" or job.get("sessions")):
            if worker.question:
                worker.answer_sessions(worker.question.data["token"], "cancel")
            self.finish("error", tr("База занята. Дождитесь завершения сеансов и повторите debug_start."))
        elif job["state"] != "done" or "debugReason" not in job:
            message = job.get("platformDetails") or job.get("message") or changed()
            if self.window is None and (lock_error(message) or designer_busy(message)):
                message += "\n" + tr("База занята. Дождитесь завершения сеансов и повторите debug_start.")
            self.finish("error", message)
        elif job["debugReason"] and not self.skip_update:
            self.finish("updateRequired", job["debugReason"], "update_database")
        elif job["debugReason"]:
            # The base runs older code: the agent must know that the lines may differ.
            self.result = dict(self.result, updateSkipped=job["debugReason"])

    def submit(self, body=None):
        """Only the initiating window or the headless watcher can continue its own check."""
        ws = self.workspace
        with ws.writer, ws.guard:
            if self.ready.is_set() or (body is None) != (self.window is None):
                raise ValueError(changed())
            if body is not None and body["operationId"] != self.id:
                raise ValueError(changed())
            self.check_progress()
            if self.done.is_set():
                return {}
            if body and body.get("error"):
                self.finish("error", body["error"])
                return {}
            if body and body["command"] == "points":
                return breakpoints.news(ws, body["seen"])
            try:
                permission(ws)
                available(ws)
                if body is None:
                    body = self.saved_command()
                elif body["revision"] != self.revision or self.window not in self.windows.windows:
                    raise ValueError(changed())
                command = body["command"]
                request = dict(op="run", id=self.app["id"], revision=self.revision, command=command)
                if command == "debugCheck" and not self.chain:
                    result = ws.change(request)
                    self.chain = result["selectedChain"]
                    self.check_progress()
                    return result
                profile = body.get("profile")
                if command != "debug" or not self.chain and (profile or {}).get("client") != "attach":
                    raise ValueError(changed())
                if profile:
                    request["profile"] = profile
                result = ws.change(dict(request, debugSettings=body["debugSettings"]))
                self.session = ws.platform.debug_session
                self.session.mcp_owned = True
                self.result = dict(self.result, state="running", connected=True, message=result["message"])
                self.ready.set()
                return result
            except (ValueError, OSError) as exc:
                self.finish("error", str(exc))
                raise ValueError(self.result["error"]) from None

    def advance(self):
        with self.workspace.guard:
            self.check_progress()
            if self.ready.is_set():
                return
            if self.window is not None:
                if self.window not in self.windows.windows or monotonic() >= self.deadline:
                    self.finish("error", no_window())
                return
            if self.chain and self.workspace.platform.busy():
                return
        # Acquire the writer before the guard, just like a window submission.
        try:
            self.submit()
        except ValueError as exc:
            self.finish("error", str(exc))

    def watch(self, handler):
        try:
            handler.start_stream()
            handler.wfile.write((json.dumps(self.result) + "\n").encode())
            while not self.done.wait(0.2):
                if handler.gone():
                    break
                if self.session:
                    if not self.session.active():
                        break
                else:
                    self.advance()
        finally:
            self.stop()


def request(handler, body):
    server = handler.server
    if body["op"] == "measures":
        handler.reply(debug_measures.command(server.workspace.runtime, body))
        return
    if body["op"] == "agent" and body["action"] not in ("start", "stop"):
        handler.reply(debug_agent.request(server.workspace, body, server.debug_launch))
        return
    if body.get("action") == "start":
        with server.workspace.guard:
            launch = server.debug_launch = Launch(server, body)
        launch.watch(handler)
        return
    with server.workspace.guard:
        launch = server.debug_launch
    if not launch:
        raise ValueError(changed())
    if body.get("op") == "launch":
        handler.reply(launch.submit(body))
    else:
        launch.check_owner(body)
        handler.reply(launch.stop())
