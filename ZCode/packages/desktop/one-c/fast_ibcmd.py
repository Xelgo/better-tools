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


def reader_peak(base):
    size = (Path(base["folder"]) / "1Cv8.1CD").stat().st_size
    return max(1 << 30, size * 3 // 2)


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
    peak = 1 << 30 if server_database.direct(base) else reader_peak(base)
    if available_memory() < peak + (1 << 30):
        raise Unavailable(tr("недостаточно свободной памяти"))


def environment(work):
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
    }}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "TEMP", "TMP", "TMPDIR"):
        env[key] = work
    return env


def _read(base, work, target, on_return, *, extensions=False, on_started=None):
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
    # 并行读取同一文件时，代次查询与导出共享磁盘带宽。服务器查询仍有独立的 60 秒限制。
    timeout = 120 if on_started is not None and not direct else 60
    try:
        result = reader_processes.run_batch(args, capture_output=True, cwd=work, env=environment(work),
                                            db_password=secret, timeout=timeout if target is None else None,
                                            on_started=on_started)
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


def read_generation(base, on_return, on_started=None):
    with temporary_directory(prefix="bt-generation-") as work:
        raw = _read(base, work, None, on_return, on_started=on_started).strip()
        if not re.fullmatch(rb"[a-fA-F0-9]{40}", raw):
            raise Unavailable(tr("не удалось прочитать версию конфигурации"))
        return raw.decode("ascii").lower()


def generation(folder, base, activity, label):
    if not ready(folder, base, activity):
        return None
    if activity:
        activity.step(tr("{label} · Поколение", {"label": label}), server_database.command(base, "ibcmd-rs", "generation-id"))
    try:
        return read_generation(base, activity.returned if activity else None)
    except Unavailable as exc:
        fallback(activity, str(exc))
    except (OSError, subprocess.TimeoutExpired):
        fallback(activity, tr("не удалось получить версию конфигурации"))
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


def normalize_xml(root, *, mac, candidates=None, changed=None):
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

    def xml_files():
        for directory, _, files in os.walk(root, onerror=fail):
            reader_processes.check_batch()
            descriptors = mac and "Ext" not in Path(directory).relative_to(root).parts
            for name in files:
                if name == "Form.xml" or (descriptors and name.endswith(".xml") and name != "ConfigDumpInfo.xml"):
                    yield Path(directory) / name

    paths = xml_files() if candidates is None else (checked(root / rel) for rel in candidates)
    for path in paths:
        reader_processes.check_batch()
        if path.is_symlink():
            raise Unavailable(tr("в выгрузке обнаружена ссылка"))
        data = path.read_bytes()
        normalized = data
        if path.name == "Form.xml" and re.search(EVENT, data):
            normalized = EVENT_NAME.sub(event, data)
        if (mac and "Ext" not in path.relative_to(root).parts
                and b"<Shortcut>" in data and b"<MetaDataObject" in data[:1024]):
            normalized = SHORTCUT.sub(_modifiers, normalized)
        if normalized != data:
            path.write_bytes(normalized)
            if changed is not None:
                changed.add(path.relative_to(root).as_posix())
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


def parallel_export(base, work, out, activity):
    label = tr("Основная конфигурация")
    activity.step(tr("{label} · Поколение", {"label": label}), server_database.command(base, "ibcmd-rs", "generation-id"))
    # 服务器的两个连接不共享快照。先读完代次，再允许导出建立连接。
    # 文件库可并行读取，但需为两个读进程各预留峰值内存，另给系统留 1 GiB。
    if server_database.direct(base) or available_memory() < 2 * reader_peak(base) + (1 << 30):
        before = read_generation(base, activity.returned)
        activity.step(tr("Выгрузка конфигурации"), server_database.command(base, "ibcmd-rs", "export"))
        _read(base, work, out, activity.returned)
        return before

    # 查询失败时等待另一个进程退出，才能切换到独占访问。
    with activity.control.companion() as (_, submit):
        result = None
        codes = []

        def start():
            nonlocal result
            result = submit(_read, base, work, out, codes.append)

        before = read_generation(base, activity.returned, start)
        activity.step(tr("Выгрузка конфигурации"), server_database.command(base, "ibcmd-rs", "export"))
        try:
            result.result()
        finally:
            if codes:
                activity.returned(codes[0])
        return before


def export(folder, base, target, on_return=None, *, prepare=None):
    activity = reader_processes.current_activity()
    if target.exists() or not ready(folder, base, activity):
        return False
    if activity:
        command = server_database.command(base, "ibcmd-rs", "export")
        if prepare is None:
            activity.command(command)
        if server_database.direct(base) and activity.event:
            activity.event("info", command)
    try:
        with temporary_directory(prefix="bt-ibcmd-rs-") as work:
            out = Path(work) / "xml"
            if prepare is None:
                _read(base, work, out, on_return)
            else:
                before = parallel_export(base, work, out, activity)
            for name in ("Configuration.xml", "ConfigDumpInfo.xml"):
                file = out / name
                if not file.is_file() or not file.stat().st_size or file.is_symlink():
                    raise Unavailable(tr("нет файла {name}", {"name": name}))
            candidates = None
            changed = set()
            if prepare:
                inventory, files, candidates = prepare(out, before)
            unknown = normalize_xml(out, mac=sys.platform == "darwin", candidates=candidates, changed=changed)
            for rel, guid in unknown.items():
                restore_form(folder, base, out, rel, guid, activity, on_return)
                if base.get("user"):
                    changed.add(rel.as_posix())
            reader_processes.check_batch()
            move_verified(out, target)
    except (Unavailable, OSError, subprocess.TimeoutExpired) as exc:
        if target.exists():
            raise
        reason = str(exc) if isinstance(exc, Unavailable) else tr("не удалось выполнить выгрузку")
        if server_database.direct(base):
            reason = str(server_database.failure(reason))
        fallback(activity, reason)
        if activity and prepare is None:
            activity.step(activity.current["title"], server_database.command(base, "ibcmd", "export")
                          if server_database.direct(base) else "ibcmd config export")
        return False
    if activity:
        # A stock form export already used the credentials.
        activity.fast_exported = not (unknown and base.get("user"))
    return (before, inventory, files, changed) if prepare else True
