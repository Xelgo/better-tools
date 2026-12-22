"""Sessions of the application whose platform command failed to acquire a lock."""

import re
import subprocess
import threading
from uuid import UUID, uuid4

import reader_processes
from standalone import command_output


class SessionQuestion:
    def __init__(self, base, action, rows, can_terminate):
        self.data = {"name": base["name"], "kind": base["kind"], "action": action, "rows": rows, "token": uuid4().hex,
                     "decision": "terminate" if can_terminate else "retry"}
        self.ready = threading.Event()
        self.answer = "cancel"


def apply_flags(flags, autonomous):
    if autonomous:
        return flags if flags[:2] == ["config", "apply"] else None
    if flags[:1] == ["/UpdateDBCfg"]:
        return flags
    return None


def supports_termination(folder, base):
    if base["kind"] != "server" or base.get("useStandalone"):
        return False
    version = folder.parent.name
    return bool(re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version)) and tuple(
        map(int, version.split(".")[:3])
    ) >= (8, 3, 23)


def lock_error(message):
    text = message.casefold()
    return any(part in text for part in (
        "блокировки информационной базы", "блокировка информационной базы", "монопольн",
        "уже открыта конфигуратором", "исключительной блокировки", "exclusive lock",
        "exclusive access", "infobase is locked", "infobase lock",
    ))


def rac(folder, host, *args, activity=None):
    if activity:
        action = " ".join(arg for arg in args if not arg.startswith("--"))
        activity.step("Получение сеансов базы", "rac " + action)
    try:
        result = reader_processes.run_batch([folder / "rac.exe", *args, host], capture_output=True, timeout=6)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Нет связи с сервером администрирования 1С. Проверьте rac и RAS.") from exc
    if activity:
        activity.returned(result.returncode)
    text = command_output(result).strip()
    if result.returncode:
        raise ValueError(f"rac · код {result.returncode} · " + text[:500])
    return text


def records(output):
    for block in re.split(r"\n\s*\n", output.strip()):
        fields = {}
        for line in block.splitlines():
            key, sep, value = line.partition(":")
            if sep:
                fields[key.strip()] = value.strip().strip('"')
        if fields:
            yield fields


def unique_id(entries, key):
    ids = [str(UUID(r[key])) for r in entries if r.get(key)]
    if len(ids) != 1:
        raise ValueError("Не удалось однозначно определить кластер и базу. Проверьте доступ к RAS.")
    return ids[0]


def cluster_sessions(folder, base, activity=None, *, for_apply=False):
    host, _, port = base["server"].partition(":")
    endpoint = host + ":1545"
    clusters = records(rac(folder, endpoint, "cluster", "list", activity=activity))
    cluster = unique_id((r for r in clusters if r.get("port") == (port or "1541")), "cluster")
    option = "--cluster=" + cluster
    bases = records(rac(folder, endpoint, "infobase", "summary", "list", option, activity=activity))
    db = unique_id((r for r in bases if r.get("name", "").casefold() == base["ref"].casefold()), "infobase")
    output = rac(folder, endpoint, "session", "list", option, "--infobase=" + db, activity=activity)
    return server_rows(output, db, for_apply=for_apply)


def server_rows(output, database=None, *, for_apply=False):
    rows = []
    for item in records(output):
        if database and item.get("infobase", "").lower() != database:
            continue
        if not item.get("session"):
            continue
        if for_apply and item.get("app-id", "").casefold() == "designer":
            return None
        fields = [item.get(key) for key in ("user-name", "app-id", "host", "started-at")]
        fields.append("№ " + (item.get("session-id") or item["session"]))
        rows.append(" · ".join(filter(None, fields)))
    return rows


def designer_busy(message):
    return any(part in message.casefold() for part in (
        "блокировки информационной базы для конфигурирования", "уже открыта конфигуратором", "already open in designer",
        "locked for configuration", "locked for designing", "приложение: конфигуратор", "application: designer",
    ))


def reports_sessions(message):
    return bool(re.search(r"(?:активны сеансы|active sessions)\s*:", message, re.IGNORECASE))


def active_sessions(message):
    # Preserve localized details exactly as 1C supplied them, excluding agent prompt options.
    rows = []
    for line in message.splitlines():
        line = re.sub(r"^\s*\[(?:ERROR|WARN|INFO|FATAL)\s*\]\s*", "", line).strip()
        if re.search(r"(?:^|,\s*)(?:сеанс|session)\s*:\s*\d+", line, re.IGNORECASE):
            rows.append(line)
    return rows


def diagnose(folder, base, failure, activity, for_apply=False):
    """None denotes no session question. A file lock may have an explicit report without details."""
    message = str(failure)
    if designer_busy(failure.output):
        return "Не удалось открыть базу на конфигурирование.\n" + message, None
    locked = lock_error(failure.output)
    reported = reports_sessions(failure.output)
    if for_apply and not locked and not reported:
        return message, None
    rows = active_sessions(failure.output)
    if rows or (for_apply and base["kind"] == "file" and reported):
        return message, rows
    if not locked:
        return message, None
    if base["kind"] == "server":
        activity.close_step("question" if for_apply else "error")
        try:
            rows = cluster_sessions(folder, base, activity, for_apply=for_apply)
            activity.close_step("done")
            if rows is None:
                return "Не удалось открыть базу на конфигурирование.\n" + message, None
        except (ValueError, OSError) as error:
            message += "\nСписок сеансов недоступен. " + str(error)
    elif base.get("useStandalone"):
        message = "Не удалось открыть базу на конфигурирование через ibcmd.\n" + message
    return message, rows or None
