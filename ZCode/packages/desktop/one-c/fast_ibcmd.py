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
from storage import move_verified, temporary_directory

BINARY = Path(__file__).resolve().parent / "native" / program("ibcmd-rs")
PLATFORM = "8.3.27"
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


def check_reader(folder, base):
    build = build_number(folder)
    version = base.get("version")
    if (not re.fullmatch(r"8\.3\.27(?:\.\d+)?", build)
            or version and version != build and not build.startswith(version + ".")):
        raise Unavailable(tr("быстрая выгрузка доступна только для платформы 8.3.27"))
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
    size = 0 if server_database.direct(base) else (Path(base["folder"]) / "1Cv8.1CD").stat().st_size
    # Estimate peak usage from the file size and reserve 1 GiB for the system.
    if available_memory() < max(1 << 30, size * 3 // 2) + (1 << 30):
        raise Unavailable(tr("недостаточно свободной памяти"))


def environment(work):
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
    }}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "TEMP", "TMP", "TMPDIR"):
        env[key] = work
    return env


def _read(base, work, target, on_return, *, extensions=False):
    operation = ["extension", "list"] if extensions else ["generation-id" if target is None else "export"]
    args = [BINARY, "infobase", "config", *operation, "--platform=" + PLATFORM]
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
            server_database.check_error(b"\n".join(streams).decode("utf8", errors="replace"))
            if result.returncode:
                raise Unavailable(server_database.exit_message("ibcmd-rs", result.returncode))
        if result.returncode:
            raise Unavailable(tr("код завершения {code}", {"code": result.returncode}))
        raise Unavailable(tr("программа сообщила об ошибке"))
    return result.stdout


def fallback(activity, reason):
    reader_processes.check_batch()
    if activity:
        activity.fast_export_failed = True
        if activity.event:
            activity.event("info", tr("Вместо ibcmd-rs используется ibcmd · {reason}", {"reason": reason}))


def ready(folder, base, activity):
    file = base.get("kind") == "file" and base.get("useStandalone")
    if (not (file or server_database.direct(base)) or base.get("fastExport") is False
            or activity and activity.fast_export_failed):
        return False
    try:
        check_reader(folder, base)
        return True
    except Unavailable as exc:
        fallback(activity, str(exc))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        fallback(activity, tr("не удалось проверить доступность программы или памяти"))
    return False


def extensions(folder, base):
    if not ready(folder, base, None):
        return None
    try:
        with temporary_directory(prefix="bt-extensions-") as work:
            raw = _read(base, work, None, None, extensions=True)
            return server_database.extension_names(raw.decode("utf-8-sig"))
    except (Unavailable, OSError, UnicodeError, subprocess.TimeoutExpired):
        reader_processes.check_batch()
        return None


def generation(folder, base, activity, label):
    if not ready(folder, base, activity):
        return None
    if activity:
        activity.step(tr("{label} · Поколение", {"label": label}), server_database.command(base, "ibcmd-rs", "generation-id"))
    try:
        with temporary_directory(prefix="bt-generation-") as work:
            raw = _read(base, work, None, activity.returned if activity else None).strip()
            if not re.fullmatch(rb"[a-fA-F0-9]{40}", raw):
                raise Unavailable(tr("не удалось прочитать версию конфигурации"))
            return raw.decode("ascii").lower()
    except Unavailable as exc:
        fallback(activity, str(exc))
    except (OSError, subprocess.TimeoutExpired):
        fallback(activity, tr("не удалось получить версию конфигурации"))
    return None


SHORTCUT = re.compile(rb"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<Shortcut>((?:(?:Ctrl|Alt|Shift)\+)+)([^<]+)</Shortcut>", re.S)


def _modifiers(match):
    if not match[1]:
        return match[0]
    keys = match[1].replace(b"Ctrl+", b"Cmd+").replace(b"Alt+", b"Option+")
    return b"<Shortcut>" + keys + match[2] + b"</Shortcut>"


def mac_shortcuts(root):
    # Only metadata descriptors contain the command shortcuts. Leave template content intact.
    def fail(error):
        raise error

    for directory, subdirs, files in os.walk(root, onerror=fail):
        reader_processes.check_batch()
        if "Ext" in subdirs:
            subdirs.remove("Ext")
        for name in files:
            if not name.endswith(".xml") or name == "ConfigDumpInfo.xml":
                continue
            reader_processes.check_batch()
            path = Path(directory) / name
            if path.is_symlink():
                raise Unavailable(tr("в выгрузке обнаружена ссылка"))
            data = path.read_bytes()
            if b"<Shortcut>" in data and b"<MetaDataObject" in data[:1024]:
                normalized = SHORTCUT.sub(_modifiers, data)
                if normalized != data:
                    path.write_bytes(normalized)


def export(folder, base, target, on_return=None):
    activity = reader_processes.current_activity()
    if target.exists() or not ready(folder, base, activity):
        return False
    if activity:
        activity.command(server_database.command(base, "ibcmd-rs", "export"))
        if server_database.direct(base) and activity.event:
            activity.event("info", activity.current["command"])
    try:
        with temporary_directory(prefix="bt-ibcmd-rs-") as work:
            out = Path(work) / "xml"
            _read(base, work, out, on_return)
            for name in ("Configuration.xml", "ConfigDumpInfo.xml"):
                file = out / name
                if not file.is_file() or not file.stat().st_size or file.is_symlink():
                    raise Unavailable(tr("нет файла {name}", {"name": name}))
            if sys.platform == "darwin":
                mac_shortcuts(out)
            reader_processes.check_batch()
            move_verified(out, target)
    except (Unavailable, OSError, subprocess.TimeoutExpired) as exc:
        if target.exists():
            raise
        reason = str(exc) if isinstance(exc, Unavailable) else tr("не удалось выполнить выгрузку")
        if server_database.direct(base):
            reason = str(server_database.failure(reason))
        fallback(activity, reason)
        if activity:
            activity.step(activity.current["title"], server_database.command(base, "ibcmd", "export")
                          if server_database.direct(base) else "ibcmd config export")
        return False
    if activity:
        activity.fast_exported = True
    return True
