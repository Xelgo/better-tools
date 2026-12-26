"""Bounded local history for the workspace reader, its platform queue and renderer."""

from pathlib import Path
import re
import sqlite3
from threading import Lock
from time import time_ns
import traceback

from storage import checked, migrate_folder, prepare_private_dir, runtime

LIMIT = 5000
SCHEMA = """CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, time INTEGER NOT NULL, level TEXT NOT NULL,
    source TEXT NOT NULL, message TEXT NOT NULL, details TEXT NOT NULL
)"""
WORKSPACE_ACTIONS = {
    "databaseExport": "Начата выгрузка XML",
    "newProject": "Создан проект", "databaseImport": "Начат импорт из базы",
    "import": "Импортированы проекты", "project": "Сохранены настройки проекта",
    "detach": "Проект отключён", "bind": "Сохранена привязка базы",
    "unbind": "Удалена привязка базы", "default": "Выбрано приложение по умолчанию",
    "updates": "Изменён состав обновления", "merge": "Завершено объединение",
}
SOURCES = {
    "/api/workspace": "Проекты", "/api/discover": "Проекты", "/api/bsl": "BSL",
    "/api/save": "Сохранение", "/api/document": "Документы", "/api/support": "Поддержка",
    "/api/create": "Метаданные", "/api/preview": "Предпросмотр", "/api/validate": "1С",
}


def now_ms():
    return time_ns() // 1_000_000


def clean(value):
    # Keep source locations for diagnostics, never browser origins or connection arguments.
    text = value[:8192].encode("utf-8", "replace").decode().replace("\0", "")
    text = re.sub(r"https?://127\.0\.0\.1:\d+/([\w./-]+\.js:\d+:\d+)", r"\1", text)
    text = re.sub(r"(?i)\b(?:https?|wss?|file)://\S+", "[адрес]", text)
    text = re.sub(
        r"""(?im)(?:\b(?:password|пароль|pwd|token|authorization|usr|srvr|ref|file|user|db-path)["']?\s*[:=]"""
        r"""|(?:^|\s)(?:/[NPFS]|--(?:password|user|db-path))\s+|bearer\s+).*""", " [скрыто]", text)
    text = re.sub(r"""(?:[A-Za-z]:[\\/]|\\\\|/(?:home|Users|tmp)/)[^"'\n]*""", "[путь]", text)
    return text[:4096] + ("…" if len(text) > 4096 else "")


class EventLog:
    def __init__(self, root):
        self.lock = Lock()
        self.warning = ""
        self.last_failure = None
        self.db = None
        try:
            folder = runtime(root) / "logs"
            old = checked(root / ".better-tools" / "logs")
            if old.is_dir() and not folder.exists():
                migrate_folder(old, folder)
            prepare_private_dir(folder)
            path = folder / "events.sqlite3"
            for suffix in ("-journal", "-wal", "-shm"):
                checked(folder / (path.name + suffix))
            self.db = sqlite3.connect(checked(path), check_same_thread=False, timeout=0.5)
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute(SCHEMA)
        except (ValueError, OSError, sqlite3.Error):
            if self.db:
                self.db.close()
            self.warning = "Файл журнала недоступен. События сохраняются только до закрытия IDE."
            self.db = sqlite3.connect(":memory:", check_same_thread=False)
            self.db.execute(SCHEMA)
        self.db.row_factory = sqlite3.Row
        self.add("info", "IDE", "Рабочая область открыта")

    def close(self):
        with self.lock:
            self.db.close()

    def add(self, level, source, message, details=""):
        message, details = clean(message), clean(details)
        with self.lock:
            stamp = now_ms()
            # The status bar can repeat an HTTP failure already recorded by the reader.
            if source == "Интерфейс" and level == "warning" and self.last_failure:
                when, failure = self.last_failure
                if message == failure and stamp - when < 2000:
                    return
            if source != "Интерфейс" and level != "info":
                self.last_failure = stamp, message
            try:
                with self.db:
                    row = self.db.execute(
                        "INSERT INTO events(time,level,source,message,details) VALUES(?,?,?,?,?)",
                        (stamp, level, source, message, details),
                    )
                    self.db.execute("DELETE FROM events WHERE id <= ?", (row.lastrowid - LIMIT,))
            except sqlite3.Error:
                self.warning = "Не удалось записать событие. История может быть неполной."

    def read(self, after):
        if not 0 <= after < 2**63:
            raise ValueError("Неверный номер события")
        with self.lock:
            try:
                rows = self.db.execute("SELECT id,time,level,source,message,details FROM events "
                                       "WHERE id > ? ORDER BY id LIMIT ?", (after, LIMIT))
                entries = [dict(row) for row in rows]
            except sqlite3.Error:
                raise ValueError("Не удалось прочитать журнал рабочей области") from None
            return dict(entries=entries, limit=LIMIT, warning=self.warning)

    def renderer(self, body):
        message, details = body.get("message"), body.get("details", "")
        if (set(body) - {"level", "message", "details"} or body.get("level") not in ("warning", "error")
                or not isinstance(message, str) or not message.strip() or not isinstance(details, str)
                or max(len(message), len(details)) > 8192):
            raise ValueError("Недопустимая запись журнала")
        self.add(body["level"], "Интерфейс", message, details)

    def failure(self, route, status, exc, message):
        frames = traceback.extract_tb(exc.__traceback__, limit=-12)
        stack = [f"{type(exc).__name__} · HTTP {status}"]
        stack.extend(f"{Path(f.filename).name}:{f.lineno} · {f.name}" for f in frames)
        self.add("warning" if status == 409 else "error", SOURCES.get(route, "Сервер IDE"),
                 message, "\n".join(stack))

    def platform(self, result):
        # Record one command outcome before queued builds can replace the progress snapshot.
        process = result["process"]
        commands = [step["command"] + (f" · код {step['code']}" if "code" in step else "")
                    for step in process["steps"] if "command" in step]
        if result["state"] == "cancelled":
            level, message = "info", "Операция отменена пользователем"
        elif result["state"] == "review":
            level, message = "warning", "Требуется сравнение. База не изменена."
        elif result["state"] == "error":
            level = "error"
            message = result["message"].removeprefix(process["title"] + " · ").split("\nВыполнено ранее")[0]
            if result.get("sessions"):
                message = "База занята. Сведения о сеансах доступны в «Процессах»."
            elif result.get("platformDetails"):
                message = message.split("\n", 1)[0]
                commands.insert(0, result["platformDetails"])
        else:
            level, message = "info", "Команда платформы выполнена"
            if "workspaceRevision" in result:
                message = "База создана и привязана" if result.get("createdBase") else "Завершён импорт из базы"
            if commands:
                message += " · " + commands[-1].split(" · ")[0]
        self.add(level, "1С", message, "\n".join(commands))

    def completed(self, route, body, result):
        if route == "/api/workspace":
            title = WORKSPACE_ACTIONS.get(body.get("op"))
            if title and not (body.get("op") == "merge" and "count" not in result):
                self.add("info", "Проекты", title)
            if result.get("removalError"):
                self.add("error", "Проекты", result["removalError"])
        elif route == "/api/save":
            self.add("info", "Сохранение", "Сохранён документ · " + body["path"])
        elif route == "/api/create":
            self.add("info", "Метаданные", "Создан объект · " + result["item"]["path"])
        elif route == "/api/remove-object":
            self.add("info", "Метаданные", "Удалён объект · " + body["path"])
        elif route == "/api/support":
            self.add("info", "Поддержка", "Сохранены правила поддержки")
        elif route == "/api/validate":
            self.add("info", "1С", "Пробная загрузка завершена")
            if result.get("warnings"):
                self.add("warning", "1С", "Предупреждения при загрузке", "\n".join(result["warnings"]))
