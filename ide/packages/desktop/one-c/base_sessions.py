"""Sessions of the application whose platform command failed to acquire a lock."""

from language import tr
import re
import subprocess
import threading
from uuid import UUID, uuid4

import client_auth
import ibcmd_auth
import reader_processes
from platform_paths import build_number, program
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
    version = build_number(folder)
    return bool(re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version)) and tuple(
        map(int, version.split(".")[:3])
    ) >= (8, 3, 23)


def lock_error(message):
    text = message.casefold()
    # Имя в коде и цитата исходной строки в ошибке модуля не говорят о занятой базе.
    said = "\n".join(re.sub(r"\(\w+\)", "", line) for line in text.splitlines() if "<<?>>" not in line)
    return bool(re.search(r"(?<![\w.])монопольн[а-я]{0,3}(?!\w)", said)) or any(part in text for part in (
        "блокировки информационной базы", "блокировка информационной базы",
        "уже открыта конфигуратором", "исключительной блокировки", "exclusive lock",
        "exclusive access", "infobase is locked", "infobase lock",
    ))


def rac(folder, host, *args, activity=None):
    if activity:
        action = " ".join(arg for arg in args if not arg.startswith("--"))
        activity.step(tr("Получение сеансов базы"), "rac " + action)
    try:
        result = reader_processes.run_batch([folder / program("rac"), *args, host], capture_output=True, timeout=6)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(tr("Нет связи с сервером администрирования 1С. Проверьте rac и RAS.")) from exc
    if activity:
        activity.returned(result.returncode)
    text = command_output(result).strip()
    if result.returncode:
        raise ValueError(tr("rac · код {returncode} · {value}", {'returncode': format(result.returncode), 'value': text[:500]}))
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
        raise ValueError(tr("Не удалось однозначно определить кластер и базу. Проверьте доступ к RAS."))
    return ids[0]


def safe_text(base, text):
    try:
        text = client_auth.redact(base, text)
    except (ValueError, OSError):
        return tr("Не удалось прочитать сохранённый пароль 1С. Введите его заново.")
    return hide_passwords(text)


def hide_passwords(text):
    """Only the value is hidden: the agent needs the rest of the 1C error. A quote may be cut off at the end."""
    return re.sub(r'''(?im)((?<![\w.])(?:pwd|password)"?\s*[=:]\s*|(?:^|(?<=\s))/P\s+)'''
                  r'''(?:""[^"\n]*(?:""|$)|"[^"\n]*(?:"|$)|'[^'\n]*(?:'|$)|[^\s;"']+)''', r"\1[…]", text)


def answer_text(base, text, activity):
    """A person reads the text of 1C whole. An agent never gets the password of a connection string."""
    return safe_text(base, text) if activity.database_update else text


def cluster_sessions(folder, base, activity=None, *, for_apply=False):
    host, _, port = base["server"].partition(":")
    endpoint = host + ":1545"
    clusters = records(rac(folder, endpoint, "cluster", "list", activity=activity))
    cluster = unique_id((r for r in clusters if r.get("port") == (port or "1541")), "cluster")
    option = "--cluster=" + cluster
    bases = records(rac(folder, endpoint, "infobase", "summary", "list", option, activity=activity))
    db = unique_id((r for r in bases if r.get("name", "").casefold() == base["ref"].casefold()), "infobase")
    output = rac(folder, endpoint, "session", "list", option, "--infobase=" + db, activity=activity)
    rows = server_rows(output, db, for_apply=for_apply)
    if rows is not None:
        return rows
    if activity and activity.database_update:
        # Designer blocks forced apply. Keep the list for the MCP error, without a question token.
        activity.database_update["blockedSessions"] = server_rows(output, db)
    return None


def server_rows(output, database=None, *, for_apply=False):
    rows = []
    for item in records(output):
        if database and item.get("infobase", "").lower() != database:
            continue
        if not item.get("session"):
            continue
        if for_apply and item.get("app-id", "").casefold() == "designer":
            return None
        rows.append(session_label(item))
    return rows


def session_label(item):
    fields = [item.get(key) for key in ("user-name", "app-id", "host", "started-at")]
    fields.append("№ " + (item.get("session-id") or item["session"]))
    return " · ".join(filter(None, fields))


def autonomous_session_command(agent, action, *options, activity):
    if not agent.alive():
        raise ValueError(tr("Автономный сервер завершил работу"))
    title = tr("Получение сеансов базы") if action == "list" else tr("Завершение сеанса автономного сервера")
    activity.step(title, "ibcmd session " + action)
    args = [agent.folder / program("ibcmd"), "session", action, *options, f"--pid={agent.process.pid}"]
    # PID 只定位服务器，不会继承现有 SSH 会话的登录身份。
    user = agent.base.get("user")
    password = ibcmd_auth.password_bytes(agent.base) if user else None
    try:
        result = reader_processes.run_batch(args, cwd=agent.root, capture_output=True, timeout=20,
                                            ibcmd_user=user, password=password)
    except ibcmd_auth.LoginError as exc:
        activity.returned(exc.code)
        raise
    except subprocess.TimeoutExpired as exc:
        raise ValueError(tr("ibcmd session {action} · Автономный сервер не ответил за 20 секунд", {'action': format(action)})) from exc
    except OSError as exc:
        raise ValueError(tr("Не удалось запустить ibcmd session {action} · {exc}", {'action': format(action), 'exc': format(exc)})) from exc
    activity.returned(result.returncode)
    output = command_output(result)
    if ibcmd_auth.DENIED.search(output):
        raise ibcmd_auth.LoginError(result.returncode)
    if result.returncode:
        if password:
            output = output.replace(password.decode(), "[скрыто]")
        raise ValueError(tr("ibcmd session {action} · код {returncode} · {value}", {'action': format(action), 'returncode': format(result.returncode), 'value': output[:500]}))
    return output


def autonomous_sessions(agent, activity):
    output = autonomous_session_command(agent, "list", activity=activity)
    entries = list(records(output))
    clients = {str(UUID(item["session"])): session_label(item) for item in entries
               if item.get("session") and item.get("app-id", "").casefold() in {"1cv8c", "webclient"}}
    # Сам агент виден как Designer. Отсутствие HTTP-клиентов ещё не означает, что других сеансов нет.
    alone = not output.strip() or (len(entries) == 1 and entries[0].get("app-id", "").casefold() == "designer")
    if activity.database_update:
        activity.database_update.pop("blockedSessions", None)
        if not alone and not clients:
            activity.database_update["blockedSessions"] = server_rows(output)
    return clients, alone


def autonomous_http_sessions(agent, activity):
    return autonomous_sessions(agent, activity)[0]


def autonomous_apply_sessions(agent, activity, pending):
    if pending is None or not pending.is_file():
        return autonomous_http_sessions(agent, activity), False
    try:
        clients = autonomous_http_sessions(agent, activity)
    except ibcmd_auth.LoginError:
        # Сразу после отмены ibsrv иногда отказывает во входе и команде session list.
        activity.close_step("error")
    else:
        if clients:
            return clients, False

    delay = 8
    activity.step(tr("1С отменила применение. Повторная попытка через {delay} с", {"delay": delay}))
    activity.control.stopped.wait(delay)
    activity.control.check()
    clients, alone = autonomous_sessions(agent, activity)
    return clients, alone and pending.is_file()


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
    message = answer_text(base, str(failure), activity)
    output = failure.output
    if designer_busy(output):
        if activity.database_update:
            activity.database_update["blockedSessions"] = active_sessions(safe_text(base, output))
        return tr("Не удалось открыть базу на конфигурирование.\n{message}", {'message': message}), None
    locked = lock_error(output)
    reported = reports_sessions(output)
    if for_apply and not locked and not reported:
        return message, None
    rows = active_sessions(safe_text(base, output))
    if rows or (for_apply and base["kind"] == "file" and reported):
        return message, rows
    if not locked:
        if reported and activity.database_update:
            activity.database_update["blockedSessions"] = []
        return message, None
    if base["kind"] == "server":
        activity.close_step("question" if for_apply else "error")
        try:
            rows = cluster_sessions(folder, base, activity, for_apply=for_apply)
            activity.close_step("done")
            if rows is None:
                return tr("Не удалось открыть базу на конфигурирование.\n{message}", {'message': message}), None
        except (ValueError, OSError) as error:
            message += tr("\nСписок сеансов недоступен. {str}", {'str': answer_text(base, str(error), activity)})
    elif base.get("useStandalone"):
        message = tr("Не удалось открыть базу на конфигурирование через ibcmd.\n{message}", {'message': message})
    if not rows and activity.database_update:
        activity.database_update.setdefault("blockedSessions", [])
    return message, rows or None
