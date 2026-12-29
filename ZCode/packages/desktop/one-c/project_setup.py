"""Create new Designer projects or export an infobase without modifying it."""

from language import localized, tr
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager, suppress
import errno
from hashlib import file_digest, sha256
import os
import stat
import sys
from pathlib import Path
import re
import shutil
import subprocess
import threading
from storage import (checked, import_staging, is_service_path, local_dir, move_verified, prepare_private_dir,
                     prepare_external_ignores, publish_base, rename_new, same_inheritance, temporary_directory,
                     workspace_runtime, write_json)
from uuid import uuid4
from xml.sax.saxutils import escape

from reader_core import core
from sync_hashes import stamp_reader, verified_digest
from workspace_mcp import DEFAULT_HASH_THREADS
from process_log import PlatformFailure
from export_progress import count_export
from ibcmd_auth import check_windows_login
from creation import validate_name
from configuration_fields import EXTENSION_PURPOSES, compatibility_modes
from platform1c import arguments, create_temp_base_command
from platform_paths import available, build_number, program
import client_auth
import fast_ibcmd
import server_database
import reader_processes
from platform_execution import current_execution
from sources import EXTERNAL_FOLDER_MARKER, METADATA_DIRS, directory, external_bin, external_member_name, external_tree, identify, linked
import standalone


EXTERNAL = {
    "processor": ("ExternalDataProcessor", "c3831ec8-d8d5-4f93-8a22-f9bfae07327f"),
    "report": ("ExternalReport", "e41aff26-25cf-4bb6-b6c1-3f478a75f374"),
}


def destination(parent, name, *, existing=None):
    if (not name or not name.isprintable() or name.rstrip(". ") != name
            or re.search(r'[<>:"/\\|?*]', name) or name.lower() == ".git"):
        raise ValueError(tr("Укажите допустимое имя папки проекта"))
    target = directory(parent) / name
    if existing is not None and checked(target).is_dir():
        existing.add(target)
    elif target.exists() or target.is_symlink():
        raise ValueError(tr("Папка уже существует. Выберите другое имя проекта или расположение."))
    return target


# 大型配置导出可能持续数小时。默认等待平台完成或用户取消，短查询单独指定超时。
def run(args, cwd, log=None, on_return=None, *, base=None, timeout=None):
    session = current_execution(base).session if base else None
    if session:
        start = args.index("/DisableStartupMessages") + 1
        end = args.index("/Out", start)
        try:
            output = session.execute(args[start:end], timeout)
        except PlatformFailure:
            if on_return:
                on_return(1)
            raise
        if log:
            log.write_text(output, encoding="utf-8-sig")
        if on_return:
            on_return(0)
        return
    try:
        result = reader_processes.run_batch(args, cwd=cwd, capture_output=True, timeout=timeout, client_base=base)
    except subprocess.TimeoutExpired:
        raise ValueError(tr("Превышено время ожидания платформы 1С ({timeout} с). Запрос остановлен.", {'timeout': format(timeout)})) from None
    if on_return:
        on_return(result.returncode)
    if result.returncode:
        details = log.read_text("utf-8-sig", errors="replace") if log and log.is_file() else standalone.command_output(result)
        details = client_auth.redact(base, details)
        check_windows_login(args, details)
        raise PlatformFailure(tr("Ошибка 1С. {value}", {'value': details[-1400:]}), details)


def run_local_ibcmd(exe, tmp, *args):
    timeout = None if args[:2] == ("config", "export") else 600
    run([exe, *args, f"--db-path={tmp}/db", f"--data={tmp}/data"], tmp, timeout=timeout)


def file_base_exists(target, *, require_empty=False, existing_only=False):
    # A late network response must never publish a file or a binding.
    result = Future()

    def probe():
        try:
            if not require_empty and (target / "1Cv8.1CD").is_file():
                result.set_result(True)
            elif existing_only:
                result.set_result(False)
            elif any(target.iterdir()):
                result.set_exception(ValueError(tr("Папка не пуста. Выберите пустую папку для новой базы.")))
            else:
                result.set_result(False)
        except OSError:
            result.set_exception(ValueError(tr("Папка недоступна. Выберите другую папку.")))

    threading.Thread(target=localized(probe), daemon=True).start()
    try:
        return result.result(timeout=3)
    except TimeoutError:
        raise ValueError(tr("Папка базы не отвечает. Проверьте подключение или выберите другую папку.")) from None


def create_file_base(folder, base, activity):
    target = Path(base["folder"])
    file_base_exists(target, require_empty=True)
    with temporary_directory(prefix="bt-create-") as tmp:
        db = Path(tmp) / "db"
        if base.get("useStandalone"):
            activity.step(tr("Создание пустой базы"), "ibcmd infobase create")
            run_local_ibcmd(folder / program("ibcmd"), tmp, "infobase", "create")
        else:
            activity.step(tr("Создание пустой базы"), "1cv8 CREATEINFOBASE")
            log = Path(tmp) / "designer.log"
            run(create_temp_base_command(folder / program("1cv8"), db, log), tmp, log, activity.returned)
        source = db / "1Cv8.1CD"
        if not source.is_file() or not source.stat().st_size:
            raise ValueError(tr("1С не создала файл базы 1Cv8.1CD"))
        file_base_exists(target, require_empty=True)
        activity.control.check()
        publish_base(source, target / source.name)
        activity.done += 1


def export(folder, base, output, *, index=False, extension="", on_return=None):
    if server_database.direct(base) or current_execution(base).ibcmd:
        return standalone.export(folder, base, output, index, extension=extension, on_return=on_return)
    options = []
    if index:
        options = ["-ConfigDumpInfoOnly"]
    elif extension:
        options = ["-Extension", extension]
    with temporary_directory(prefix="bt-designer-") as tmp:
        log = Path(tmp) / "designer.log"
        run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/DisableStartupDialogs",
             "/DisableStartupMessages", "/DumpConfigToFiles", output, *options, "/Out", log], tmp, log, on_return, base=base)


def configuration_changes(folder, base, output, name, previous, on_return=None):
    output.mkdir(parents=True)
    (output / "ConfigDumpInfo.xml").write_text(previous, "utf-8-sig")
    changes = output / "changes.txt"
    log = output / "designer.log"
    run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/DisableStartupDialogs",
         "/DisableStartupMessages", "/DumpConfigToFiles", output, "-GetChanges", changes,
         *(["-Extension", name] if name else []), "/Out", log], output, log, on_return, base=base)
    return changes.read_text("utf-8-sig").strip() if changes.is_file() else None


def export_objects(folder, base, output, name, objects, callback):
    with temporary_directory(prefix="bt-objects-") as tmp:
        listing = Path(tmp) / "objects.txt"
        listing.write_text("\n".join(objects), "utf-8-sig")
        run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/DisableStartupDialogs",
             "/DisableStartupMessages", "/DumpConfigToFiles", output, "-listFile", listing,
             *(["-Extension", name] if name else []), "/Out", Path(tmp) / "designer.log"],
            tmp, None, callback, base=base)


def generation_id(folder, base, name, activity, label, *, timeout=None):
    execution = current_execution(base)
    session = execution.session
    autonomous = execution.ibcmd
    # На файловой ИБ оба локальных агента держат проверенную блокировку конфигурирования.
    if session and base["kind"] == "file" and session.alive() and name in session.generations:
        return session.generations[name]
    command = "ibcmd config generation-id" if autonomous else "1cv8 DESIGNER /GetConfigGenerationID"
    if session:
        command = session.label + " · config generation-id"
    if name:
        command += " --extension" if autonomous else " -Extension"
    if activity:
        activity.step(tr("{label} · Проверка версии в базе", {'label': label}), command)
    callback = activity.returned if activity else None
    try:
        if autonomous:
            opts = ["--extension=" + name] if name else []
            result = standalone.run(folder, base, "config", "generation-id", *opts, on_return=callback, timeout=timeout)
        else:
            with temporary_directory(prefix="bt-generation-") as tmp:
                log = Path(tmp) / "designer.log"
                opts = ["-Extension", name] if name else []
                # 结果写到 /Out，额外的位置参数会让平台忽略后面的扩展名。
                run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/DisableStartupDialogs",
                     "/DisableStartupMessages", "/GetConfigGenerationID", *opts, "/Out", log], tmp, log, callback,
                    base=base, timeout=timeout or 600)
                result = log.read_text("utf-8-sig") if log.exists() else ""
    except PlatformFailure as error:
        if re.search("неизвестн.*(команд|параметр)|unknown (command|option)|unrecognized option", error.output, re.I):
            return None
        raise
    value = result.strip()
    if not re.fullmatch(r"[a-fA-F0-9]{40}", value):
        if session:
            session.generations.pop(name, None)
        return None
    value = value.lower()
    if session:
        session.generations[name] = value
    return value


def read_import_generation(folder, base, name, activity, *, verify=False, scanning=False):
    label = (name or tr("Основная конфигурация")) + (tr(" · Сверка") if verify else "")
    if server_database.direct(base):
        return server_generation(folder, base, name, activity, label, verify=verify)
    if not name and current_execution(base).ibcmd:
        value = fast_ibcmd.generation(folder, base, activity, label, scanning=scanning)
        if value:
            return value
    return generation_id(folder, base, name, activity, label)


def verify_generation(folder, base, name, activity, before, *, scanning=False):
    if before and read_import_generation(folder, base, name, activity, verify=True, scanning=scanning) != before:
        label = name or tr("Основная конфигурация")
        raise ValueError(tr("Во время выгрузки изменились данные в базе · {label}. Повторите импорт.", {'label': format(label)}))


@contextmanager
def import_generation(folder, base, name, activity):
    # 导出期间数据库可能被其他会话更新，不能把旧文件与导出后的新代次配对。
    before = read_import_generation(folder, base, name, activity)
    yield before
    verify_generation(folder, base, name, activity, before)


def export_delta(folder, base, output, name, previous, callback):
    with temporary_directory(prefix="bt-delta-") as tmp:
        log = Path(tmp) / "designer.log"
        if current_execution(base).ibcmd:
            # ibcmd 要求输出目录为空，基线索引必须放在目录外。
            baseline = Path(tmp) / "ConfigDumpInfo.xml"
            baseline.write_text(previous, "utf-8-sig")
            opts = ["--extension=" + name] if name else []
            standalone.run(folder, base, "config", "export", *opts, "--base=" + str(baseline), output,
                           on_return=callback)
        else:
            output.mkdir()
            (output / "ConfigDumpInfo.xml").write_text(previous, "utf-8-sig")
            opts = ["-Extension", name] if name else []
            run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/DisableStartupDialogs", "/DisableStartupMessages",
                 "/DumpConfigToFiles", output, "-update", *opts, "/Out", log], tmp, log, callback, base=base)


EXTENSION_TIMEOUT = 60


def server_generation(folder, base, name, activity, label, *, verify=False):
    def stock():
        if activity:
            activity.step(tr("{label} · Проверка версии в базе", {"label": label}),
                          server_database.command(base, "ibcmd", "generation-id"))
        return standalone.read_server(folder, base, "generation-id", extension=name, timeout=None if verify else 60,
                                      on_return=activity.returned if activity else None)

    # The pinned reader only implements generation-id for the main configuration.
    if name:
        return stock()
    return fast_ibcmd.server_read(lambda: fast_ibcmd.generation(folder, base, activity, label, scanning=verify),
                                  stock, activity)


def check_database(platform, base):
    folder = platform.platform_folder(base)
    if base.get("fastExport") is not True:
        server_database.validate_stock(base, "ibcmd", reading=True)
    server_database.check_connection(base["database"])
    server_generation(folder, base, "", None, "")


def list_extensions(platform, base):
    folder = platform.platform_folder(base)
    if server_database.direct(base):
        return fast_ibcmd.server_read(lambda: fast_ibcmd.extensions(folder, base),
                                      lambda: standalone.read_server(folder, base, "extension list", timeout=EXTENSION_TIMEOUT))
    if base.get("useStandalone"):
        try:
            # 顶层 extension list 不支持 --user，必须用 config 子命令才能按绑定的用户登录。
            return standalone.run(folder, base, "config", "extension", "list", timeout=EXTENSION_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise ValueError(tr("1С не вернула список расширений за {EXTENSION_TIMEOUT} с. Запрос остановлен.", {'EXTENSION_TIMEOUT': format(EXTENSION_TIMEOUT)})) from None
    # Read extension names directly from Designer to avoid a separate connection per request.
    with temporary_directory(prefix="bt-ext-") as tmp:
        log = Path(tmp) / "designer.log"
        run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/DisableStartupDialogs",
             "/DisableStartupMessages", "/DumpDBCfgList", "-AllExtensions", "/Out", log],
            tmp, log, base=base, timeout=EXTENSION_TIMEOUT)
        try:
            lines = log.read_text("utf-8-sig").splitlines()
        except (FileNotFoundError, UnicodeError):
            raise ValueError(tr("Не удалось прочитать ответ 1С со списком расширений")) from None
        return sorted(name for line in lines if (name := line.strip()))


def external_xml(kind, name):
    tag, class_id = EXTERNAL[kind]
    return f"""<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"
 xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" version="2.20">
 <{tag} uuid="{uuid4()}">
  <InternalInfo>
   <xr:ContainedObject><xr:ClassId>{class_id}</xr:ClassId><xr:ObjectId>{uuid4()}</xr:ObjectId></xr:ContainedObject>
   <xr:GeneratedType name="{tag}Object.{name}" category="Object">
    <xr:TypeId>{uuid4()}</xr:TypeId><xr:ValueId>{uuid4()}</xr:ValueId>
   </xr:GeneratedType>
  </InternalInfo>
  <Properties><Name>{name}</Name><Synonym/><Comment/><DefaultForm/><AuxiliaryForm/></Properties>
  <ChildObjects/>
 </{tag}>
</MetaDataObject>"""


def publication_stamp(info):
    identity = info.st_dev, info.st_ino, info.st_mode
    return identity if stat.S_ISDIR(info.st_mode) else (*identity, info.st_size, info.st_mtime_ns)


def publication_inventory(root, control=None):
    """Only metadata, so a rollback can distinguish our files from subsequent writes."""
    if checked(root).is_file():
        return {"": publication_stamp(root.lstat())}
    entries = {}
    pending = [""]
    while pending:
        relative = pending.pop()
        folder = root / relative
        if control:
            control.check()
        entries[relative] = publication_stamp(checked(folder).lstat())
        with os.scandir(folder) as children:
            for child in children:
                if control:
                    control.check()
                if linked(child):
                    raise ValueError(tr("Ссылка в исходниках внешнего объекта · {name}", {"name": child.name}))
                name = os.path.join(relative, child.name)
                if child.is_dir(follow_symlinks=False):
                    pending.append(name)
                elif child.is_file(follow_symlinks=False):
                    # Windows DirEntry.stat may omit file identity.
                    info = os.lstat(child.path) if os.name == "nt" else child.stat(follow_symlinks=False)
                    entries[name] = publication_stamp(info)
                else:
                    raise ValueError(tr("Недопустимый файл в исходниках внешнего объекта · {name}", {"name": child.name}))
    return entries


def rename_export(staging, target, control):
    if (staging.stat().st_dev != target.parent.stat().st_dev
            or not same_inheritance(staging.parent, target.parent)):
        return False
    for attempt in range(3):
        control.check()
        try:
            rename_new(staging, target)
            return True
        except OSError as error:
            if error.errno in (errno.EXDEV, errno.ENOTSUP, errno.ENOSYS, errno.EINVAL):
                return False
            if getattr(error, "winerror", None) not in (5, 32, 33) or target.exists():
                raise
            if attempt < 2:
                control.stopped.wait(0.05)
    return False


def rollback_publication(target, published):
    for name, stamp in reversed(published.items()):
        with suppress(OSError, ValueError):
            path = checked(target / name)
            current = path.lstat()
            if publication_stamp(current) != stamp:
                continue
            if stat.S_ISDIR(current.st_mode):
                path.rmdir()
            else:
                path.unlink()


def copy_project(staging, target, inventory, published, activity, progress):
    files = []
    for name, stamp in inventory.items():
        if activity:
            activity.control.check()
        if stat.S_ISDIR(stamp[2]):
            path = checked(target / name)
            path.mkdir()
            published[name] = publication_stamp(path.lstat())
        else:
            files.append(name)

    lock = threading.Lock()

    def copy(name):
        if activity:
            activity.control.check()
        path = checked(target / name)
        digest = sha256()
        with checked(staging / name).open("rb") as source:
            output = path.open("xb")
            original = None
            try:
                with output:
                    original = os.fstat(output.fileno())
                    while chunk := source.read(1024 * 1024):
                        if activity:
                            activity.control.check()
                        digest.update(chunk)
                        output.write(chunk)
            finally:
                current = path.lstat()
                if original and os.path.samestat(current, original):
                    with lock:
                        published[name] = publication_stamp(current)
        with path.open("rb") as result:
            if (not os.path.samestat(os.fstat(result.fileno()), original)
                    or file_digest(result, "sha256").digest() != digest.digest()):
                raise ValueError(tr("Копия не прошла проверку · {dest}", {"dest": str(path)}))

    if not activity:
        for name in files:
            copy(name)
        return
    if progress is None:
        def progress(done):
            activity.files(done, len(files))
    progress(0)
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="import-copy") as pool:
        # 限制排队数量，取消后不再提交剩余的文件。
        for start in range(0, len(files), 64):
            pending = [pool.submit(localized(copy), name) for name in files[start:start + 64]]
            for done, future in enumerate(as_completed(pending), start + 1):
                future.result()
                progress(done)


@contextmanager
def project_publication(staging, target, *, activity=None, retained=None, inventory=None, progress=None, hashes=None):
    """Only the database import owns its export and can consume it by rename."""
    if inventory is None:
        inventory = publication_inventory(staging, activity.control if activity else None)
    moved = activity and rename_export(staging, target, activity.control)
    published = inventory if moved else {}
    try:
        if not moved:
            if hashes is not None:
                # На другом томе у копий новые идентификаторы. Проверяем файлы по месту.
                hashes.clear()
            copy_project(staging, target, inventory, published, activity, progress)
        if activity:
            activity.control.check()
        yield published.clear
    except BaseException:
        if moved and published:
            # 清单检查后仍可能有新文件。先收回目录，再逐项删除本次发布且未改动的文件。
            try:
                if publication_stamp(checked(target).lstat()) == published[""]:
                    rename_new(target, staging)
                    if retained is not None:
                        retained.add(staging)
                    rollback_publication(staging, published)
                    try:
                        staging.lstat()
                    except FileNotFoundError:
                        pass
                    else:
                        rename_new(staging, target)
                    if retained is not None:
                        retained.discard(staging)
            except (OSError, ValueError) as error:
                if retained is not None and staging in retained:
                    raise ValueError(tr("Не удалось вернуть файлы. Они сохранены в {path}", {"path": str(staging)})) from error
        else:
            rollback_publication(target, published)
        raise


def publish_project_tree(staging, target, *, register=None):
    with project_publication(staging, target) as commit:
        if register:
            register(commit)


def create_external_folder(target, version, *, register=None):
    if is_service_path(target):
        raise ValueError(tr("Выберите папку вне служебных каталогов IDE"))
    if external_bin(target) or any((p / EXTERNAL_FOLDER_MARKER).is_file() for p in target.parents):
        raise ValueError(tr("Выберите расположение вне другой папки внешних объектов"))
    with temporary_directory(prefix="bt-external-folder-") as tmp:
        staging = Path(tmp)
        prepare_private_dir(local_dir(staging))
        write_json(staging / EXTERNAL_FOLDER_MARKER, dict(format=1, version=version))
        prepare_external_ignores(staging)
        publish_project_tree(staging, target, register=register)


def external_destination(root, name):
    target = root / external_member_name(name)
    if any(p.name.casefold() == name.casefold() for p in root.iterdir()):
        raise ValueError(tr("Папка или файл «{name}» уже существует", {"name": name}))
    return checked(target)


def import_external_member(platform, root, source, version):
    if (not source.is_absolute() or source.resolve() != source or source.is_symlink()
            or not source.is_file() or is_service_path(source) or external_bin(source)):
        raise ValueError(tr("Выберите исходный файл .xml, .epf или .erf вне служебных каталогов и bin"))
    with temporary_directory(prefix="bt-external-source-") as tmp:
        staging = Path(tmp) / "src"
        file = source
        if source.suffix.lower() in (".epf", ".erf"):
            file = platform.import_processor(source, Path(tmp) / "import", version)
        item = identify(file.parent, file)
        name = external_member_name(item["name"])
        target = external_destination(root, name)
        staging.mkdir()
        shutil.copyfile(file, staging / (name + ".xml"))
        subtree = file.with_suffix("")
        if subtree.exists() and not subtree.is_dir():
            raise ValueError(tr("Ожидается каталог исходников · {name}", {"name": subtree.name}))
        for entry in external_tree(subtree):
            output = staging / name / entry.relative_to(subtree)
            if entry.is_dir():
                output.mkdir()
            else:
                shutil.copyfile(entry, output)
        publish_project_tree(staging, target)
    return target / (name + ".xml")


def new_project(platform, body, target, *, compatibility=None, external_member=False, register=None, base=None):
    kind, name = body["kind"], validate_name(body["name"])
    folder = platform.version_folder(body["version"])
    if kind not in ("configuration", "extension", *EXTERNAL):
        raise ValueError(tr("Выберите вид проекта"))
    values = dict(Name=name, Comment=escape(body["comment"]), Synonym="")
    if body["synonym"]:
        values["Synonym"] = ("<v8:item><v8:lang>ru</v8:lang><v8:content>" +
                             escape(body["synonym"]) + "</v8:content></v8:item>")
    if kind == "extension":
        values["NamePrefix"] = validate_name(body["prefix"])
        if "purpose" in body:
            purpose = body["purpose"]
            if not isinstance(purpose, str) or purpose not in EXTENSION_PURPOSES:
                raise ValueError(tr("Выберите назначение расширения: Patch, Customization или AddOn"))
            values["ConfigurationExtensionPurpose"] = purpose
        if compatibility:
            build = build_number(folder)
            release = tuple(map(int, build.split(".")[:3]))
            modes = compatibility_modes(build.startswith("8.5."))
            if (compatibility not in modes or compatibility.startswith("Version")
                    and tuple(map(int, compatibility[7:].split("_"))) > release):
                raise ValueError(tr("Режим совместимости базовой конфигурации недоступен в выбранной платформе"))
            values["ConfigurationExtensionCompatibilityMode"] = compatibility
    exe = folder / program("ibcmd")
    if kind not in EXTERNAL and not available(exe):
        raise ValueError(tr("В платформе 1С {build} нет ibcmd. "
                            "Для создания проекта выберите установленную версию с ibcmd.",
                            {"build": build_number(folder)}))

    with temporary_directory(prefix="bt-project-") as staging:
        output = Path(staging) / "src"
        if kind in EXTERNAL:
            output.mkdir()
            file = output / (name + ".xml")
            raw = external_xml(kind, name)
            module = output / name / "Ext/ObjectModule.bsl"
            module.parent.mkdir(parents=True)
            module.write_text("", "utf-8-sig")
        else:
            with temporary_directory(prefix="bt-new-") as tmp:
                run_local_ibcmd(exe, tmp, "infobase", "create")
                extra = []
                if kind == "extension":
                    run_local_ibcmd(exe, tmp, "extension", "create", "--name=" + name, "--name-prefix=" + values["NamePrefix"])
                    extra = ["--extension=" + name]
                run_local_ibcmd(exe, tmp, "config", "export", *extra, output)
            file = output / "Configuration.xml"
            raw = file.read_text("utf-8-sig")
            # The empty database index refers to the original name and revisions.
            (output / "ConfigDumpInfo.xml").unlink(missing_ok=True)

        for key, value in values.items():
            raw, count = re.subn(fr"<{key}(?:\s*/>|>.*?</{key}>)", lambda _: f"<{key}>{value}</{key}>",
                                 raw, count=1, flags=re.S)
            if not count:
                raise ValueError(tr("В выгрузке платформы нет свойства {key}", {'key': key}))
        file.write_text(raw, "utf-8-sig")
        if kind == "extension" and base:
            from extension_borrow import initialize_language
            from metadata import Dump
            initialize_language(base, Dump(output))
        source = identify(output, file if kind in EXTERNAL else output)
        if source["name"] != name or source["kind"] != ("external" if kind in EXTERNAL else kind):
            raise ValueError(tr("Проверьте вид и имя созданного проекта"))
        if register:
            prepare_private_dir(local_dir(output))
            publish_project_tree(output, target, register=lambda commit: register(source, commit))
        elif external_member:
            publish_project_tree(output, target)
        else:
            move_verified(output, target)
        return source


def export_object(folder, base, output, path, name, activity, before_write=None):
    autonomous = base.get("useStandalone") or server_database.direct(base)
    command = "ibcmd config export" if autonomous else "1cv8 DESIGNER /DumpConfigToFiles"
    if server_database.direct(base):
        command = server_database.command(base, "ibcmd", "export")
    if name:
        activity.step(tr("Выгрузка расширения · {name}", {'name': name}), command + (" --extension" if autonomous else " -Extension"))
    else:
        activity.step(tr("Выгрузка конфигурации"), command)
    with count_export(activity, path):
        if before_write:
            before_write(path)
        export(folder, base, path, extension=name, on_return=activity.returned)
    return exported_source(output, path, name, activity)


def exported_source(output, path, name, activity):
    source = identify(output, path)
    if source["kind"] != ("extension" if name else "configuration") or (name and source["name"] != name):
        raise ValueError(tr("Не удалось проверить выгрузку из базы"))
    activity.done += 1
    return source


def check_export_path(path):
    if (not path.is_absolute() or path == path.parent or is_service_path(path)
            or any(part.lower() == ".git" or part.endswith((" ", ".")) or not part.isprintable()
                   or re.search(r'[<>:"/\\|?*]', part) for part in path.parts[1:])):
        raise ValueError(tr("Укажите полный путь к папке XML вне служебных каталогов · {path}", {'path': format(path)}))
    checked(path)
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise ValueError(tr("Выберите новую или пустую папку XML · {path}", {'path': format(path)}))
    if any(parent.exists() and not parent.is_dir() for parent in path.parents):
        raise ValueError(tr("Проверьте родительскую папку · {path}", {'path': format(path)}))


def export_paths(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError(tr("Выберите основную конфигурацию или расширение"))
    paths, names = {}, set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            raise ValueError(tr("Укажите папку для каждого объекта"))
        name = "" if row.get("name") == "" else validate_name(row.get("name"))
        if name.casefold() in names:
            raise ValueError(tr("Объект выбран повторно"))
        names.add(name.casefold())
        path = Path(row["path"].strip())
        check_export_path(path)
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in paths.values()):
            raise ValueError(tr("Папки выгрузки не должны совпадать или находиться одна внутри другой"))
        paths[name] = path
    return paths


def export_xml(folder, base, paths, activity):
    # До проверки всей партии и подтверждения записи пользовательские папки не меняются.
    with temporary_directory(prefix="bt-export-") as staging:
        output = Path(staging)
        for index, name in enumerate(paths):
            export_object(folder, base, output, output / str(index), name, activity)
        for target in paths.values():
            check_export_path(target)
        activity.control.commit()
        for index, target in enumerate(paths.values()):
            activity.step(tr("Запись XML · {str}", {'str': (str(target))}))
            check_export_path(target)
            source = output / str(index)
            if target.exists():
                for child in list(source.iterdir()):
                    move_verified(child, target / child.name)
            else:
                move_verified(source, target)
            activity.done += 1


def import_layout(existing, paths, removing):
    """Admit only empty destinations and the settings left by a previous detach."""
    layout = {}
    pending = list(existing)
    while pending:
        folder = pending.pop()
        entries = set(checked(folder).iterdir()) - removing
        for child in entries:
            if child.name == ".DS_Store" and checked(child).is_file():
                continue
            if folder in paths.values() and child == local_dir(folder) and child.is_dir():
                continue
            if not checked(child).is_dir() or not any(p.is_relative_to(child) for p in paths.values()):
                raise ValueError(tr("Папка уже существует. Выберите другое имя проекта или расположение."))
            pending.append(child)
        layout[folder] = (publication_stamp(folder.lstat()), entries)
    return layout


def without_finder(layout):
    # Finder 可能在导出期间写入视图设置。只忽略普通文件的出现与消失，不移除它。
    return {folder: (stamp, entries - {folder / ".DS_Store"}) for folder, (stamp, entries) in layout.items()}


def add_inventory(prepared, output, path, inventory, control):
    # Исходники лежат либо в отдельной папке, либо в общей с подкаталогами cf и cfe.
    root = output / path.relative_to(output).parts[0]
    if root == path:
        prepared[root] = inventory
        return
    entries = prepared.setdefault(root, {})
    for folder in (root, path.parent):
        key = "" if folder == root else str(folder.relative_to(root))
        if key not in entries:
            entries[key] = publication_stamp(checked(folder).lstat())
    prefix = str(path.relative_to(root))
    for i, (name, stamp) in enumerate(inventory.items()):
        if i % 1024 == 0:
            control.check()
        entries[prefix + os.sep + name if name else prefix] = stamp


def publication_parts(source, target, layout, prepared):
    if target not in layout or not layout[target][1]:
        yield source, target
        return
    if source in prepared:
        # При повторном импорте корень уже существует. Разделяем опись без повторного чтения.
        parts = {}
        for name, stamp in prepared.pop(source).items():
            if name:
                child, _, rest = name.partition(os.sep)
                parts.setdefault(child, {})[rest] = stamp
        prepared.update((source / child, entries) for child, entries in parts.items())
    # Сохраняем настройки отключённого проекта. Каждая новая цель по-прежнему создаётся исключительно.
    for child in source.iterdir():
        output = target / child.name
        if child.name not in (".BetterTools", ".DS_Store") or output not in layout[target][1]:
            yield from publication_parts(child, output, layout, prepared)


@contextmanager
def release_empty(target, expected):
    if publication_stamp(checked(target).lstat()) != expected:
        raise ValueError(tr("Путь изменился после подтверждения"))
    target.rmdir()
    try:
        yield
    except BaseException:
        with suppress(FileExistsError):
            checked(target).mkdir()
        raise


def scan_export(folder, base, name, activity, path, before, threads, *, fast=False):
    prepare_private_dir(local_dir(path))
    args = checked(path), METADATA_DIRS, threads, fast, sys.platform == "darwin"
    label = name or tr("Основная конфигурация")

    # Пока основной поток проверяет поколение, счётчик не должен попасть в шаг проверки.
    lock = threading.Lock()
    visible = False
    completed = 0

    def report(done):
        nonlocal completed
        with lock:
            if done > completed:
                completed = done
                if visible:
                    # Общее число файлов станет известно только к концу обхода.
                    activity.files(done, 0, reused=0)

    def show():
        nonlocal visible
        activity.step(tr("Контрольные суммы файлов · {value} · SHA-256 · Потоков: {threads}",
                         {"value": label, "threads": str(threads)}))
        with lock:
            visible = True
            if completed:
                activity.files(completed, 0, reused=0)

    def scan(control):
        try:
            return core.export_tree(*args, control, progress=report)
        except core.ExportLink:
            raise fast_ibcmd.Unavailable(tr("в выгрузке обнаружена ссылка")) from None
        except RuntimeError as exc:
            raise ValueError(tr("Не удалось проверить выгрузку из базы")) from exc

    if before:
        with activity.control.companion() as (child, submit):
            pending = submit(scan, child)
            verify_generation(folder, base, name, activity, before, scanning=True)
            show()
            result = pending.result()
    else:
        show()
        result = scan(activity.control)
    entries, files, candidates = result
    inventory = {}
    for i, (rel, stamp) in enumerate(entries):
        if i % 1024 == 0:
            activity.control.check()
        inventory[rel.replace("/", os.sep)] = stamp[:3] if stat.S_ISDIR(stamp[2]) else stamp
    activity.files(len(files), len(files), reused=0)
    return inventory, files, candidates


def prepare_export(folder, base, output, path, name, activity, threads, before_write=None):
    if not hasattr(core, "export_tree") or not hasattr(core, "ExportLink"):
        with import_generation(folder, base, name, activity) as generation:
            source = export_object(folder, base, output, path, name, activity, before_write)
        prepare_private_dir(local_dir(path))
        return source, generation, None, None

    def scan_fast(root, before):
        return scan_export(folder, base, name, activity, root, before, threads, fast=True)

    # Временная выгрузка ibcmd-rs целиком исчезает при переходе на штатный ibcmd.
    fast = None
    if (not name and reader_processes.current_activity() is activity
            and (server_database.direct(base) or current_execution(base).ibcmd)):
        fast = fast_ibcmd.export(folder, base, path, activity.returned, prepare=scan_fast, before_write=before_write)
    if fast:
        generation, inventory, files, changed = fast
        if not activity.fast_exported:
            # Неизвестное событие потребовало ещё одного чтения из базы после сверки.
            verify_generation(folder, base, name, activity, generation)
        source = exported_source(output, path, name, activity)
        if changed:
            stamp = stamp_reader(path)
            for rel in changed:
                activity.control.check()
                file = checked(path / rel)
                if rel in files:
                    value, info, _ = verified_digest(str(file), stamp, stop=activity.control.stopped)
                    files[rel] = info, value
                inventory[rel.replace("/", os.sep)] = publication_stamp(file.lstat())
    else:
        # Штатные команды могут требовать монопольного доступа к базе.
        generation = read_import_generation(folder, base, name, activity)
        source = export_object(folder, base, output, path, name, activity, before_write)
        inventory, files, _ = scan_export(folder, base, name, activity, path, generation, threads)
    return source, generation, inventory, files


@contextmanager
def export_projects(folder, base, parent, paths, activity, *, layout=None, removing=frozenset(),
                    hashes=None, threads=DEFAULT_HASH_THREADS):
    layout = layout or {}
    if (any(entries for _, entries in layout.values())
            or any(old.is_relative_to(target) for old in removing for target in paths.values())):
        with staged_export_projects(folder, base, parent, paths, activity, layout=layout, removing=removing,
                                    hashes=hashes, threads=threads) as result:
            yield result
        return

    # 先独占整批目标。用户确认后才出现的空目录也不能接管。
    reserved = {}
    started = {}
    sources, generations = [], {}

    def verify(path):
        if publication_stamp(checked(path).lstat()) != reserved[path]:
            raise ValueError(tr("Путь изменился после подтверждения"))

    def before_write(path):
        activity.control.check()
        verify(path)
        if any(path.iterdir()):
            raise ValueError(tr("Путь изменился после подтверждения"))
        started[path] = None

    try:
        for target in paths.values():
            if is_service_path(target) or any(part.lower() == ".git" for part in target.parts):
                raise ValueError(tr("Выберите расположение вне служебных каталогов IDE"))
            path = parent
            for part in target.relative_to(parent).parts:
                path = path / part
                if path in reserved:
                    verify(path)
                elif path in layout:
                    if publication_stamp(checked(path).lstat()) != layout[path][0] or any(path.iterdir()):
                        raise ValueError(tr("Путь изменился после подтверждения"))
                    reserved[path] = layout[path][0]
                else:
                    destination(path.parent, path.name)
                    checked(path).mkdir()
                    reserved[path] = publication_stamp(path.lstat())

        for name, path in paths.items():
            source, generations[name], inventory, files = prepare_export(
                folder, base, parent, path, name, activity, threads, before_write)
            verify(path)
            started[path] = inventory if inventory is not None else publication_inventory(path, activity.control)
            sources.append(source)
            if hashes is not None and files is not None:
                hashes[name] = files

        for path in reserved:
            verify(path)
            if path not in started and any(child not in reserved for child in path.iterdir()):
                raise ValueError(tr("Папка уже существует. Выберите другое имя проекта или расположение."))
        activity.control.check()
        yield sources, generations
    except BaseException:
        for path, inventory in reversed(started.items()):
            try:
                verify(path)
                recover_export(path, inventory, activity, keep_root=path in layout)
            except (OSError, ValueError) as error:
                if activity.event:
                    activity.event("warning", tr("Не удалось вернуть файлы. Они сохранены в {path}",
                                                 {"path": str(path)}) + " · " + str(error))
        for path in reversed(reserved):
            if path not in layout:
                with suppress(OSError, ValueError):
                    verify(path)
                    path.rmdir()
        raise


def recover_export(path, inventory, activity, *, keep_root):
    """1C has no per-file write log. Keep uncertain files in the workspace, never delete them."""
    runtime = workspace_runtime()
    if runtime is None:
        return
    recovery = checked(runtime / "imports" / uuid4().hex / path.name)
    try:
        if inventory is None:
            # 中断时可能有任意名称的半成品。完整保留，已有空目录本身仍属于用户。
            if keep_root:
                for child in list(path.iterdir()):
                    move_verified(child, recovery / child.name)
            elif any(path.iterdir()):
                move_verified(path, recovery)
            return
        for name, stamp in reversed(inventory.items()):
            if not name:
                continue
            top = name.split(os.sep, 1)[0]
            if (top.lower() not in METADATA_DIRS and top not in ("Configuration.xml", "ConfigDumpInfo.xml")
                    and name not in (".BetterTools", os.path.join(".BetterTools", ".gitignore"))):
                continue
            file = checked(path / name)
            try:
                if publication_stamp(file.lstat()) != stamp:
                    continue
                if stat.S_ISDIR(stamp[2]):
                    with suppress(OSError):
                        file.rmdir()
                else:
                    move_verified(file, recovery / name)
            except FileNotFoundError:
                continue
    finally:
        if activity.event and recovery.exists():
            # 日志会隐去绝对路径。相对工作区记录，便于找回中断时的文件。
            relative = recovery.relative_to(runtime.parent.parent)
            activity.event("warning", tr("Файлы незавершённого импорта сохранены в {path}", {"path": str(relative)}))


@contextmanager
def staged_export_projects(folder, base, parent, paths, activity, *, layout=None, removing=frozenset(),
                           hashes=None, threads=DEFAULT_HASH_THREADS):
    with import_staging() as (staging, retained), ExitStack() as published:
        layout = layout or {}
        output = Path(staging) / "src"
        output.mkdir()
        sources = []
        generations = {}
        prepared = {}
        for name, target in paths.items():
            path = output / target.relative_to(parent)
            path.parent.mkdir(parents=True, exist_ok=True)
            source, generations[name], inventory, files = prepare_export(folder, base, output, path, name, activity, threads)
            sources.append(source)
            if inventory is not None:
                add_inventory(prepared, output, path, inventory, activity.control)
                if hashes is not None:
                    hashes[name] = files
        activity.step(tr("Перенос файлов в проект"))
        # 独立扩展可能有多个目标目录，整批校验成功后再发布。
        staged = list(dict.fromkeys(output / target.relative_to(parent).parts[0] for target in paths.values()))
        existing = set()
        for child in staged:
            target = parent / child.name
            if target in layout:
                existing.add(target)
            else:
                destination(parent, child.name)
        current = import_layout(existing, paths, removing)
        if without_finder(layout) != without_finder(current):
            raise ValueError(tr("Путь изменился после подтверждения"))
        # 每个扩展和保留设置的子目录共用一次进度统计，不重复遍历文件。
        parts = []
        total = done = 0
        for child in staged:
            for source, target in publication_parts(child, parent / child.name, current, prepared):
                inventory = prepared.pop(source, None)
                if inventory is None:
                    inventory = publication_inventory(source, activity.control)
                count = sum(stat.S_ISREG(stamp[2]) for stamp in inventory.values())
                parts.append((source, target, inventory, count))
                total += count

        def progress(offset):
            activity.files(done + offset, total)

        for source, target, inventory, count in parts:
            if target in current:
                published.enter_context(release_empty(target, current[target][0]))
            published.enter_context(project_publication(source, target, activity=activity, retained=retained,
                                                        inventory=inventory, progress=progress, hashes=hashes))
            done += count
            activity.files(done, total)
        yield sources, generations


def export_supplier(platform, root, output, version):
    """Only the attached single-supplier CF can be loaded here, always into a new database."""
    from metadata import Dump

    rules = Dump(root).support
    if rules.store_mode != "File" or not rules.name.isidentifier() or rules.error:
        raise ValueError(tr("Нет отдельной поставки. Выберите папку типовой конфигурации или коммит."))
    source = checked(root/"Ext/ParentConfigurations"/(rules.name+".cf"))
    if not source.is_file() or not source.stat().st_size:
        raise ValueError(tr("Файл поставщика не найден"))
    exe = platform.version_folder(version) / program("ibcmd")
    with temporary_directory(prefix="bt-supplier-") as tmp:
        run_local_ibcmd(exe, tmp, "infobase", "create")
        run_local_ibcmd(exe, tmp, "config", "load", source)
        run_local_ibcmd(exe, tmp, "config", "export", output)
