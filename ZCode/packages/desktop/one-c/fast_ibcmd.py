"""Optional read-only infobase export. The platform owns all other commands."""

import ctypes
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

from language import tr
from platform_paths import available, build_number, program
import reader_processes
import server_database
from storage import checked, move_verified, temporary_directory

BINARY = Path(__file__).resolve().parent / "native" / program("ibcmd-rs")
PROVEN_FAMILIES = ("8.3.27",)
SYSTEMS = {("linux", "x86_64"), ("darwin", "arm64"), ("win32", "amd64")}


class Unavailable(Exception):
    """A diagnostic suitable for the workspace journal."""


def available_memory():
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                        ("available", ctypes.c_uint64), ("other", ctypes.c_uint64 * 5)]
        info = Status()
        info.size = ctypes.sizeof(info)
        return info.available if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)) else 0
    if sys.platform == "darwin":
        result = reader_processes.run_batch(["/usr/bin/vm_stat"], capture_output=True, timeout=5)
        size = re.search(rb"page size of (\d+)", result.stdout)
        # Free includes speculative pages. Inactive pages can be reclaimed.
        pages = re.findall(rb"Pages (?:free|inactive):\s+(\d+)", result.stdout)
        return int(size[1]) * sum(map(int, pages)) if size and len(pages) == 2 else 0
    data = Path("/proc/meminfo").read_bytes()
    value = re.search(rb"MemAvailable:\s+(\d+) kB", data)
    return int(value[1]) * 1024 if value else 0


def supported_family(build):
    match = re.fullmatch(r"(\d+\.\d+\.\d+)(?:\.\d+)?", build)
    return match[1] if match and match[1] in PROVEN_FAMILIES else None


def check_reader(folder, base):
    build = build_number(folder)
    family = supported_family(build)
    version = base.get("version")
    if not family or version and version != build and not build.startswith(version + "."):
        raise Unavailable(tr("быстрая выгрузка доступна только для платформы {version}",
                             {"version": ", ".join(PROVEN_FAMILIES)}))
    if (sys.platform, platform.machine().lower()) not in SYSTEMS:
        raise Unavailable(tr("система не поддерживается"))
    if sys.platform == "linux":
        libc = platform.libc_ver()
        if libc[0] != "glibc" or tuple(map(int, libc[1].split(".")[:2])) < (2, 34):
            raise Unavailable(tr("требуется glibc 2.34 или новее"))
    if not available(BINARY) or BINARY.is_symlink():
        raise Unavailable(tr("программа недоступна"))
    if os.path.lexists(BINARY.with_name("ibcmd-rs.toml")):
        raise Unavailable(tr("рядом с программой есть ibcmd-rs.toml"))
    # Round a measured 3.2 GB peak for a large server export up to 4 GiB. Reserve 1 GiB for the OS.
    if server_database.direct(base):
        peak = 4 << 30
    else:
        size = (Path(base["folder"]) / "1Cv8.1CD").stat().st_size
        peak = max(1 << 30, size * 3 // 2)
    if available_memory() < peak + (1 << 30):
        if server_database.direct(base):
            raise Unavailable(tr("для быстрой выгрузки серверной базы нужно 5 ГиБ доступной памяти"))
        raise Unavailable(tr("недостаточно свободной памяти"))
    return family


def environment(work):
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
    }}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "TEMP", "TMP", "TMPDIR"):
        env[key] = work
    return env


def _read(family, base, work, target, on_return, *, extensions=False):
    operation = ["extension", "list"] if extensions else ["generation-id" if target is None else "export"]
    args = [BINARY, "infobase", "config", *operation, "--platform=" + family]
    direct = server_database.direct(base)
    secret = None
    if direct:
        params, secret = server_database.parameters(base, fast=True)
        args.extend(params)
    else:
        args.append("--db-path=" + base["folder"])
    if target is not None:
        args.append(target)
    try:
        result = reader_processes.run_batch(args, capture_output=True, cwd=work, env=environment(work),
                                            db_password=secret, timeout=60 if target is None else None)
    except subprocess.TimeoutExpired:
        if direct:
            raise server_database.failure(tr("Сервер СУБД не ответил за 60 секунд.")) from None
        raise
    if on_return:
        on_return(result.returncode)
    streams = result.stdout, result.stderr
    if result.returncode or any(re.search(rb"\[(?:ERROR|FATAL)\s*\]", stream, re.I) for stream in streams):
        if direct:
            server_database.check_error(base, b"\n".join(streams).decode("utf8", errors="replace"))
        if result.returncode:
            raise Unavailable(tr("код завершения {code}", {"code": result.returncode}))
        raise Unavailable(tr("программа сообщила об ошибке"))
    return result.stdout


def server_read(fast, stock, activity=None):
    """Keep the reason for a fallback even in requests without a process log."""
    try:
        result = fast()
    except Unavailable as exc:
        reader_processes.check_batch()
        reason = str(exc)
    else:
        if result is not None and result is not False:
            return result
        reason = activity.fast_export_reason if activity else ""
    try:
        return stock()
    except ValueError as exc:
        if not reason:
            raise
        raise ValueError("ibcmd-rs · " + reason + "\n" + str(exc)) from None


def fallback(base, activity, reason):
    reader_processes.check_batch()
    if activity:
        activity.fast_export_failed = True
        activity.fast_export_reason = reason
        if activity.event:
            if server_database.direct(base):
                reason = str(server_database.failure(reason))
            activity.event("info", tr("Вместо ibcmd-rs используется ibcmd · {reason}", {"reason": reason}))
    elif server_database.direct(base):
        raise Unavailable(reason)


def ready(folder, base, activity):
    file = base.get("kind") == "file" and base.get("useStandalone")
    if (not (file or server_database.direct(base)) or base.get("fastExport") is False
            or activity and activity.fast_export_failed):
        return False
    try:
        return check_reader(folder, base)
    except Unavailable as exc:
        fallback(base, activity, str(exc))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        fallback(base, activity, tr("не удалось проверить доступность программы или памяти"))
    return False


def extensions(folder, base):
    family = ready(folder, base, None)
    if not family:
        return None
    try:
        with temporary_directory(prefix="bt-extensions-") as work:
            raw = _read(family, base, work, None, None, extensions=True)
            names = server_database.extension_names(raw.decode("utf-8-sig"))
            if names is not None:
                return names
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        reader_processes.check_batch()
    raise Unavailable(tr("не удалось прочитать список расширений"))


def generation(folder, base, activity, label):
    family = ready(folder, base, activity)
    if not family:
        return None
    if activity is None and server_database.direct(base):
        import sql_certificate

        db = base["database"]
        if (db["dbms"] == server_database.SQL_SERVER and not db.get("trustServerCertificate")
                and sql_certificate.untrusted(db["server"])):
            raise server_database.failure("ibcmd-rs · " + server_database.certificate_error())
    if activity:
        activity.step(tr("{label} · Поколение", {"label": label}), server_database.command(base, "ibcmd-rs", "generation-id"))
    try:
        with temporary_directory(prefix="bt-generation-") as work:
            raw = _read(family, base, work, None, activity.returned if activity else None).strip()
            if not re.fullmatch(rb"[a-fA-F0-9]{40}", raw):
                raise Unavailable(tr("не удалось прочитать версию конфигурации"))
            return raw.decode("ascii").lower()
    except Unavailable as exc:
        fallback(base, activity, str(exc))
    except (OSError, subprocess.TimeoutExpired):
        fallback(base, activity, tr("не удалось получить версию конфигурации"))
    return None


SHORTCUT = re.compile(rb"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<Shortcut>((?:(?:Ctrl|Alt|Shift)\+)+)([^<]+)</Shortcut>", re.S)
ON_CHANGE = b"fe115cc8-9e33-4684-a166-bd5136fe7a9f"
EVENT = rb'<Event name="([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"'
EVENT_NAME = re.compile(rb"<!\[CDATA\[.*?\]\]>|<!--.*?-->|" + EVENT, re.S)


def _modifiers(match):
    if not match[1]:
        return match[0]
    keys = match[1].replace(b"Ctrl+", b"Cmd+").replace(b"Alt+", b"Option+")
    return b"<Shortcut>" + keys + match[2] + b"</Shortcut>"


def normalize_xml(root, *, mac):
    """Correct the staging tree before either index or snapshot can see it."""
    unknown = {}

    def fail(error):
        raise error

    def event(match):
        if not match[1]:
            return match[0]
        if match[1].lower() == ON_CHANGE:
            return b'<Event name="OnChange"'
        unknown.setdefault(path.relative_to(root), match[1].decode("ascii"))
        return match[0]

    for directory, _, files in os.walk(root, onerror=fail):
        reader_processes.check_batch()
        descriptors = mac and "Ext" not in Path(directory).relative_to(root).parts
        for name in files:
            if name != "Form.xml" and not (descriptors and name.endswith(".xml") and name != "ConfigDumpInfo.xml"):
                continue
            reader_processes.check_batch()
            path = Path(directory) / name
            if path.is_symlink():
                raise Unavailable(tr("в выгрузке обнаружена ссылка"))
            data = path.read_bytes()
            normalized = data
            if name == "Form.xml" and re.search(EVENT, data):
                normalized = EVENT_NAME.sub(event, data)
            if descriptors and b"<Shortcut>" in data and b"<MetaDataObject" in data[:1024]:
                normalized = SHORTCUT.sub(_modifiers, normalized)
            if normalized != data:
                path.write_bytes(normalized)
    return unknown


def restore_form(folder, base, root, rel, guid, activity, on_return):
    from incremental import record_name
    import standalone

    reader_processes.check_batch()
    path = rel.as_posix()
    if not base.get("user"):
        if activity and activity.event:
            activity.event("warning", tr("ibcmd-rs · Неизвестное событие {guid} в {path}. "
                                         "Укажите логин 1С и повторите выгрузку формы.", {"guid": guid, "path": path}))
        return
    # The version record names the layout. The stock command takes its owning form.
    form = record_name(path, "").removesuffix(".Form")
    if not form or not all(part.isidentifier() for part in form.split(".")):
        raise Unavailable(tr("не удалось определить имя формы · {path}", {"path": path}))
    if activity:
        activity.step(tr("Повторная выгрузка формы · {path}", {"path": path}),
                      server_database.command(base, "ibcmd", "export objects"))
    with temporary_directory(prefix="bt-form-") as temp:
        out = Path(temp) / "xml"
        standalone.export_form(folder, base, out, form, on_return)
        source = checked(out / rel)
        if not source.is_file() or not source.stat().st_size:
            raise Unavailable(tr("нет файла {name}", {"name": path}))
        (root / rel).write_bytes(source.read_bytes())


def export(folder, base, target, on_return=None):
    activity = reader_processes.current_activity()
    family = ready(folder, base, activity)
    if not family:
        return False
    existing = target.exists()
    if existing and (not checked(target).is_dir() or any(target.iterdir())):
        raise ValueError(tr("Выберите новую или пустую папку XML · {path}", {"path": str(target)}))
    publishing = False
    if activity:
        activity.command(server_database.command(base, "ibcmd-rs", "export"))
        if server_database.direct(base) and activity.event:
            activity.event("info", activity.current["command"])
    try:
        with temporary_directory(prefix="bt-ibcmd-rs-") as work:
            out = Path(work) / "xml"
            _read(family, base, work, out, on_return)
            for name in ("Configuration.xml", "ConfigDumpInfo.xml"):
                file = out / name
                if not file.is_file() or not file.stat().st_size or file.is_symlink():
                    raise Unavailable(tr("нет файла {name}", {"name": name}))
            unknown = normalize_xml(out, mac=sys.platform == "darwin")
            for rel, guid in unknown.items():
                restore_form(folder, base, out, rel, guid, activity, on_return)
            reader_processes.check_batch()
            publishing = True
            if existing:
                for child in list(out.iterdir()):
                    move_verified(child, target / child.name)
            else:
                move_verified(out, target)
    except (Unavailable, OSError, subprocess.TimeoutExpired) as exc:
        if publishing or (target.exists() and (not existing or any(checked(target).iterdir()))):
            raise
        reason = str(exc) if isinstance(exc, Unavailable) else tr("не удалось выполнить выгрузку")
        fallback(base, activity, reason)
        if activity:
            activity.step(activity.current["title"], server_database.command(base, "ibcmd", "export")
                          if server_database.direct(base) else "ibcmd config export")
        return False
    if activity:
        # A stock form export already used the credentials.
        activity.fast_exported = not (unknown and base.get("user"))
    return True
