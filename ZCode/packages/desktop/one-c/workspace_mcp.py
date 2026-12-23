"""Workspace settings shared by the starter, local reader and CLI."""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import socket
import sqlite3

from storage import load_registry, profile, root_key

DEFAULT_HASH_THREADS = 16


@contextmanager
def reader_lock(root):
    # 窗口关闭前用户可能已修改端口，锁定工作区路径才能避免重复启动。
    directory = profile() / "readers"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / (root_key(root) + ".lock")).open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Рабочая область уже открыта. Перезапустите её для применения настроек MCP.") from exc
        yield


def client_config(root, port):
    return {"mcpServers": {"better-tools": {"command": "node", "args": [
        str(Path(__file__).with_name("mcp.mjs").resolve()), f"http://127.0.0.1:{port}", root_key(root)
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


def workspace_threads(home, root, projects):
    # Explicit reader ports must not allocate a persistent MCP port.
    with settings_db(home) as db:
        return resolve_threads(db, root_key(root), projects=projects)


def keep_main_connection(home, root):
    with settings_db(home) as db:
        return bool(db.execute("SELECT 1 FROM persistent_connections WHERE workspace = ?", (root_key(root),)).fetchone())


def settings(root, port=None, enabled=None, *, hash_threads=None, keep_connection=None, forget=False):
    key = root_key(root)
    with settings_db(profile()) as db:
        db.execute("CREATE TABLE IF NOT EXISTS settings (workspace TEXT PRIMARY KEY, "
                   "port INTEGER UNIQUE NOT NULL, enabled INTEGER NOT NULL)")
        if forget:
            db.execute("DELETE FROM settings WHERE workspace = ?", (key,))
            db.execute("DELETE FROM hash_settings WHERE workspace = ?", (key,))
            db.execute("DELETE FROM persistent_connections WHERE workspace = ?", (key,))
            return
        if keep_connection is True:
            db.execute("INSERT OR IGNORE INTO persistent_connections VALUES (?)", (key,))
        elif keep_connection is False:
            db.execute("DELETE FROM persistent_connections WHERE workspace = ?", (key,))
        keep = bool(db.execute("SELECT 1 FROM persistent_connections WHERE workspace = ?", (key,)).fetchone())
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
    return dict(workspacePath=str(root), port=port, enabled=enabled, hashThreads=threads, keepMainConnection=keep)
