"""Workspace settings shared by the starter, local reader and CLI."""
from contextlib import ExitStack, closing, contextmanager, suppress
import errno
from concurrent.futures import Future, wait
import json
import os
from pathlib import Path
import select
import socket
import sqlite3
import threading
import time
from uuid import uuid4

from storage import checked, exclusive_lock, known_workspaces, load_registry, profile, root_key, same_name, workspace_path

DEFAULT_HASH_THREADS = 16


def workspace_info(root, name=None):
    title = name.strip() if isinstance(name, str) else ""
    return dict(id=root_key(root), name=title or root.name or str(root), path=str(root))


def current_workspace(current):
    for root, name in known_workspaces():
        with suppress(OSError):
            if root == current or same_name(root, current):
                return workspace_info(current, name)
    return workspace_info(current)


def workspaces(current):
    areas = {root_key(current): workspace_info(current)}
    for root, name in known_workspaces():
        if root.is_dir():
            root = workspace_path(root)
            areas[root_key(root)] = workspace_info(root, name)
    return dict(current=areas[root_key(current)], workspaces=list(areas.values()))


def sources_changed(workspace, dump, paths):
    """Record inputs for the next agent check, including changes to a base configuration."""
    if dump is None or not workspace.languages:
        return
    xml = [dump.root / p for p in paths or () if p.lower().endswith(".xml") and p.lower() != "configdumpinfo.xml"]
    for server in workspace.languages.copy().values():
        if server.state not in ("starting", "ready"):
            continue
        if (paths is None or xml) and dump in (server.dump, server.base_dump, *server.dependencies):
            server.problems.metadata_changed(xml)
        if paths and dump is server.dump and dump.external:
            with server.problems.lock:
                server.problems.external_modules.update(dump.root / p for p in paths if p.lower().endswith(".bsl"))


def saved_sources(workspace, dump, body, payload):
    paths = list(payload.get("paths", ()))
    rel = body["path"]
    if "createdRevision" in payload:
        paths.append(payload["item"]["path"])
    if payload.get("revision") != body.get("revision") and ("revision" in payload or payload.get("saved")):
        paths.append(rel)
    paths.extend(row["path"] for row in payload.get("subsystemsChanged", ()))
    for key, name in (("schedule", "Schedule"), ("picture", "Picture")):
        if key in body and payload[key].get("revision") != body[key].get("revision"):
            paths.append(rel[:-4] + "/Ext/" + name + ".xml")
    if paths:
        sources_changed(workspace, dump, paths)


class ModuleWindows:
    """One event stream per IDE window. MCP compares tabs with saved modules without receiving draft text."""

    timeout = 0.5

    def __init__(self):
        self.lock = threading.Lock()
        self.windows = set()
        self.pending = {}
        self.reconnect_until = 0

    def listen(self, connection):
        # A slow or suspended page must never block the writer. EventSource reconnects on disconnect.
        connection.setblocking(False)
        with self.lock:
            self.windows.add(connection)
        try:
            select.select([connection], [], [])
        finally:
            with self.lock:
                self._disconnected(connection)

    def _disconnected(self, window):
        if window in self.windows:
            self.windows.remove(window)
            # EventSource may reconnect with unsaved drafts still in the window.
            self.reconnect_until = time.monotonic() + 15

    def can_run_headless(self):
        with self.lock:
            return not self.windows and time.monotonic() >= self.reconnect_until

    def _send(self, window, *, topic='', **event):
        try:
            window.sendall(f"{topic}data: {json.dumps(event)}\n\n".encode())
            return True
        except OSError:
            self._disconnected(window)
            with suppress(OSError):
                window.shutdown(socket.SHUT_RDWR)
            return False

    def workspace(self, revision, **command):
        with self.lock:
            return sum(self._send(window, topic="event: workspace\n", revision=revision, **command)
                       for window in self.windows.copy())

    def workspace_changed(self, workspace, body, payload):
        if body.get("op") in ("borrow", "refreshForm") and payload.get("paths"):
            key = payload["project"]
            scope = "@" + key + "/"
            sources_changed(workspace, workspace.dumps.get(key), [p.removeprefix(scope) for p in payload["paths"]])
        if "projects" in payload and "revision" in payload:
            self.workspace(payload["revision"], projectId=payload.get("addedProjectId"))

    def saved(self, workspace, dump, address, body, payload):
        saved_sources(workspace, dump, body, payload)
        if address.lower().endswith(".bsl") and payload["revision"] != body["revision"]:
            self.changed(address, payload["revision"])
        elif "bindCommand" in body:
            current = payload["bindingInfo"]["moduleRevision"]
            if current != body["bindCommand"]["moduleRevision"]:
                self.changed(address[:-4] + "/Module.bsl", current)

    def changed(self, path, revision):
        with self.lock:
            for window in self.windows.copy():
                self._send(window, path=path, revision=revision)

    def debug(self, **request):
        # Only one window may submit the F5 commands for a given launch.
        with self.lock:
            window = next(iter(self.windows), None)
            if window is None:
                return False if time.monotonic() < self.reconnect_until else None
            # A failed delivery must not bypass the draft check in an open window.
            return window if self._send(window, topic="event: debug\n", **request) else False

    def states(self, path, digest):
        replies = {}
        with self.lock:
            for window in self.windows.copy():
                key = uuid4().hex
                if self._send(window, path=path, check=key, digest=digest):
                    self.pending[key] = replies[key] = Future()
        if not replies:
            return []
        wait(replies.values(), timeout=self.timeout)
        with self.lock:
            for key in replies:
                self.pending.pop(key, None)
            states = [f.result() if f.done() else "unknown" for f in replies.values()]
        return sorted(state for state in states if state != "closed")

    def answer(self, key, state):
        with self.lock:
            reply = self.pending.pop(key, None)
            if reply:
                reply.set_result(state if state in ("current", "replaced", "edited", "pending", "closed") else "unknown")


def window_file(root):
    return profile() / "readers" / (root_key(root) + ".window")


def lock_busy(error):
    return isinstance(error.__cause__, OSError) and error.__cause__.errno in (errno.EACCES, errno.EAGAIN)


def window_open(root):
    # После закрытия IDE файл остаётся. Проверяем блокировку, не создавая новый файл.
    file = checked(window_file(workspace_path(Path(root))))
    if not file.is_file():
        return False
    try:
        with exclusive_lock(file, ""):
            return False
    except ValueError as error:
        return lock_busy(error)


@contextmanager
def reader_lock(root, *, desktop=False):
    # 窗口关闭前用户可能已修改端口，锁定工作区路径才能避免重复启动。
    busy = "Рабочая область уже открыта. Перезапустите её для применения настроек MCP."
    files = [profile() / "readers" / (root_key(root) + ".lock")]
    # Отдельный сервер MCP не может принять файл вместо окна IDE.
    if desktop:
        files.append(window_file(root))
    with ExitStack() as locks:
        for file in files:
            # 退出中的进程或窗口探测可能短暂持锁。只重试加锁，不重复执行调用方代码。
            for delay in (0.01, 0.02, 0.04, 0.08, None):
                try:
                    locks.enter_context(exclusive_lock(file, busy))
                    break
                except ValueError as error:
                    if delay is None or not lock_busy(error):
                        raise
                    time.sleep(delay)
        yield


def server_url(port):
    return f"http://127.0.0.1:{port}"


def client_config(root, port):
    return {"mcpServers": {"better-tools": {"command": "node", "args": [
        str(Path(__file__).with_name("mcp.mjs").resolve()), server_url(port), root_key(root)
    ]}}}


def available_port(db, port):
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Укажите порт MCP от 1 до 65535.")
    for _ in range(100):
        with socket.socket() as sock:
            # 与 WorkspaceServer 一致：POSIX 上 TIME_WAIT 不算占用，Windows 上此选项会允许抢占端口。
            if port and os.name != "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port or 0))
            except OSError as exc:
                raise ValueError(f"Порт MCP {port} занят или недоступен. Укажите другой порт.") from exc
            candidate = sock.getsockname()[1]
            if not db.execute("SELECT 1 FROM settings WHERE port = ?", (candidate,)).fetchone():
                return candidate
            if port:
                raise ValueError(f"Порт MCP {port} закреплён за другой рабочей областью.")
    raise ValueError("Не удалось подобрать свободный порт MCP. Укажите порт вручную.")


def legacy_threads(projects):
    for kind in ("configuration", "extension"):
        for project in projects:
            count = project.get("hashThreads")
            if project.get("kind", "configuration") == kind and type(count) is int and 1 <= count <= 32:
                if count != DEFAULT_HASH_THREADS:
                    return count
    return DEFAULT_HASH_THREADS


@contextmanager
def settings_db(home):
    home.mkdir(parents=True, exist_ok=True)
    # Serialize first use across simultaneous starter, CLI and desktop launches.
    with closing(sqlite3.connect(home / "workspace-mcp.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS hash_settings (workspace TEXT PRIMARY KEY, "
                   "threads INTEGER NOT NULL CHECK(threads BETWEEN 1 AND 32))")
        db.execute("CREATE TABLE IF NOT EXISTS persistent_connections (workspace TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS designer_password_args (workspace TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS mcp_permissions (workspace TEXT, action TEXT, "
                   "allowed INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(workspace, action))")
        # In the original table every existing row was an explicit grant.
        if not db.execute("SELECT 1 FROM pragma_table_info('mcp_permissions') WHERE name = 'allowed'").fetchone():
            db.execute("ALTER TABLE mcp_permissions ADD COLUMN allowed INTEGER NOT NULL DEFAULT 1")
        yield db


def resolve_threads(db, key, *, count=None, projects=None):
    saved = db.execute("SELECT threads FROM hash_settings WHERE workspace = ?", (key,)).fetchone()
    if count is None:
        if saved:
            return saved[0]
        if projects is None:
            index = profile() / "workspaces" / (key + ".json")
            projects = load_registry(index)[1]["projects"] if index.is_file() else []
        count = legacy_threads(projects)
    if type(count) is not int or not 1 <= count <= 32:
        raise ValueError("Укажите целое число потоков SHA-256 от 1 до 32")
    if saved != (count,):
        db.execute("INSERT INTO hash_settings VALUES (?, ?) ON CONFLICT(workspace) DO UPDATE "
                   "SET threads=excluded.threads", (key, count))
    return count


def password_in_args(db, key):
    return db.execute("SELECT 1 FROM designer_password_args WHERE workspace = ?", (key,)).fetchone() is not None


def workspace_options(home, root, projects):
    # Explicit reader ports must not allocate a persistent MCP port.
    key = root_key(root)
    with settings_db(home) as db:
        return resolve_threads(db, key, projects=projects), password_in_args(db, key)


def keep_main_connection(home, root):
    """Legacy workspace value, written by older starters. The setting now belongs to each base."""
    with settings_db(home) as db:
        return bool(db.execute("SELECT 1 FROM persistent_connections WHERE workspace = ?", (root_key(root),)).fetchone())


def allowed(db, key, action, default=False):
    row = db.execute("SELECT allowed FROM mcp_permissions WHERE workspace = ? AND action = ?", (key, action)).fetchone()
    return row == (1,) if row else default


def disabled_tools(db, key):
    """Only the tools that the person has turned off are stored, so a new tool of a later version is on."""
    return [name for name, in db.execute(
        "SELECT substr(action, 6) FROM mcp_permissions "
        "WHERE workspace = ? AND action GLOB 'tool:*' AND allowed = 0 ORDER BY action", (key,))]


def settings(root, port=None, enabled=None, *, hash_threads=None, designer_password_in_args=None, forget=False, create=False):
    key = root_key(root)
    with settings_db(profile()) as db:
        db.execute("CREATE TABLE IF NOT EXISTS settings (workspace TEXT PRIMARY KEY, "
                   "port INTEGER UNIQUE NOT NULL, enabled INTEGER NOT NULL)")
        if forget or create:
            db.execute("DELETE FROM mcp_permissions WHERE workspace = ?", (key,))
        if forget:
            db.execute("DELETE FROM settings WHERE workspace = ?", (key,))
            db.execute("DELETE FROM hash_settings WHERE workspace = ?", (key,))
            db.execute("DELETE FROM persistent_connections WHERE workspace = ?", (key,))
            db.execute("DELETE FROM designer_password_args WHERE workspace = ?", (key,))
            return
        threads = resolve_threads(db, key, count=hash_threads)
        saved = db.execute("SELECT port, enabled FROM settings WHERE workspace = ?", (key,)).fetchone()
        if not saved or port is not None and port != saved[0]:
            port = available_port(db, port)
        else:
            port = saved[0]
        if enabled is None:
            enabled = not saved or bool(saved[1])
        if saved != (port, enabled):
            db.execute("INSERT INTO settings VALUES (?, ?, ?) ON CONFLICT(workspace) DO UPDATE "
                       "SET port=excluded.port, enabled=excluded.enabled", (key, port, enabled))
        in_args = password_in_args(db, key)
        if designer_password_in_args is not None:
            if type(designer_password_in_args) is not bool:
                raise ValueError("Укажите логическое значение для передачи пароля через /P")
            if designer_password_in_args != in_args:
                in_args = designer_password_in_args
                db.execute("INSERT INTO designer_password_args VALUES (?)" if in_args else
                           "DELETE FROM designer_password_args WHERE workspace = ?", (key,))
        permissions = {action: allowed(db, key, action) for action in ("debugStart", "terminateSessions")}
        tools = disabled_tools(db, key)
    return dict(workspacePath=str(root), port=port, enabled=enabled, hashThreads=threads, designerPasswordInArgs=in_args,
                mcpPermissions=permissions, mcpDisabledTools=tools)
