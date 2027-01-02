"""1C launcher entries, native path selection and allow-listed platform commands."""

from contextlib import ExitStack, contextmanager, nullcontext, suppress
from hashlib import file_digest
import json
from itertools import chain
import os
import re
import socket
import subprocess
import sys
import threading
import time
from uuid import uuid4
from pathlib import Path
from xml.etree import ElementTree as ET

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# The isolated native path picker runs this file without sibling imports.
if __name__ != "__main__":
    from language import current, error_text, localized, tr, using
    from storage import (atomic_write, checked, external_build_records, in_workspace, move_verified, process_env, project_data, project_lock,
                         publish_base, replace_file, temporary_directory, write_json)
    from platform_paths import installed, available, bases_file, program
    import client_auth
    import ibcmd_auth
    from ide_settings import validate_profile
    import reader_processes
    import server_database
    from ibcmd_auth import check_windows_login
    from platform_execution import current_execution, execution_for


def text(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or '"' in value:
        raise ValueError(tr("Проверьте обязательные поля подключения"))
    return value.strip()


def connection(row):
    kind = row["kind"]
    version = row.get("version", "")
    if version and not re.fullmatch(r"\d+(?:\.\d+){1,3}", version):
        raise ValueError(tr("Неверная версия платформы"))
    base = dict(name=text(row["name"]), kind=kind, version=version)
    if row.get("windowsAuth") is True and row.get("useStandalone") is not True:
        base["windowsAuth"] = True
    elif row.get("user"):
        base["user"] = text(row["user"])
    if kind == "file":
        path = Path(text(row["folder"]))
        if not path.is_absolute():
            raise ValueError(tr("Укажите полный путь к каталогу файловой базы"))
        base["folder"] = str(path)
    elif kind == "server":
        server, ref = text(row["server"]), text(row["ref"])
        if not re.fullmatch(r"[\w.-]+(?::\d{1,5})?", server) or any(x in ref for x in "/\\;="):
            raise ValueError(tr("Укажите сервер в формате хост[:порт] и имя базы"))
        base.update(server=server, ref=ref)
    else:
        raise ValueError(tr("Выберите файловую или серверную базу"))
    if "fastExport" in row:
        base["fastExport"] = row["fastExport"] is True
    if row.get("useStandalone") is True:
        base["useStandalone"] = True
    if row.get("keepConnection") is True:
        base["keepConnection"] = True
    return base


def command_connection(row, body):
    """Resolve a one-command override without changing the saved binding."""
    base = connection(row)
    transfer = body["command"] in ("update", "extension", "import", "importExtension", "cf", "backup", "restore")
    server = server_database.autonomous(base) and transfer
    eligible = transfer and (base["kind"] == "file" or server)
    if server:
        if body.get("engine", "ibcmd") != "ibcmd":
            raise ValueError(tr("Способ работы с серверной базой задаётся в свойствах приложения."))
        # Take the protected connection from the binding only. directRead belongs to the import wizard.
        base["database"] = row.get("database")
        server_database.validate_stock(base, "ibsrv" if server_database.held(base) else "ibcmd")
    engine = body.get("engine", "ibcmd" if eligible and base.get("useStandalone") else "designer")
    if engine == "designer":
        base.pop("useStandalone", None)
    elif engine == "ibcmd" and eligible:
        base["useStandalone"] = True
        base.pop("windowsAuth", None)
    else:
        raise ValueError(tr("Неподдерживаемый режим команды платформы"))
    if base.get("user") and row.get("protectedPassword"):
        base["protectedPassword"] = row["protectedPassword"]
    return base


def connections():
    ini = bases_file()
    try:
        raw = ini.read_bytes()
    except OSError:
        return []
    try:
        content = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeError:
        content = raw.decode("cp1251", "replace")
    rows = []
    sections = re.split(r"(?m)^\[([^\r\n]+)\]\s*$", content)
    for name, body in zip(sections[1::2], sections[2::2]):
        lines = {k.lower(): v for k, v in re.findall(r"(?im)^(Connect|Version)=(.*)$", body)}
        values = {
            m[1].lower(): m[2] if m[2] is not None else m[3].strip()
            for m in re.finditer(
                r'(?:^|;)\s*(File|Srvr|Ref)\s*=\s*(?:"([^"]*)"|([^;]*))', lines.get("connect", ""), re.I
            )
        }
        if not ("file" in values or ("srvr" in values and "ref" in values)):
            continue
        try:
            rows.append(
                connection(
                    dict(
                        name=name,
                        kind="file" if "file" in values else "server",
                        folder=values.get("file"),
                        server=values.get("srvr"),
                        ref=values.get("ref"),
                        version=lines.get("version", "").strip(),
                    )
                )
            )
        except ValueError:
            continue
    return rows


def choose_path(mode):
    if mode not in ("folder", "backup", "cf", "cfe", "restore", "processor"):
        raise ValueError(tr("Неизвестный режим выбора пути"))
    label = {"processor": tr("Внешние обработки и отчёты 1С"), "restore": tr("Выгрузка базы")}.get(
        mode, tr("Файл платформы"))
    reply = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", __file__, mode, label], capture_output=True, creationflags=HIDDEN, env=process_env()
    )
    if reply.returncode:
        raise ValueError(tr("Не удалось открыть диалог выбора. Введите путь вручную."))
    return dict(path=reply.stdout.decode("utf8").strip())


def create_temp_base_command(designer, db, log):
    # Windows 上 1С 无法解析 argv 中转义的引号。两个调用方都以 db.parent 为工作目录，只传固定的子目录名。
    return [designer, "CREATEINFOBASE", f"File={db.name};", "/DisableStartupDialogs", "/DisableStartupMessages",
            "/Out", log]


def arguments(base):
    args = ["/F", base["folder"]] if base["kind"] == "file" else ["/S", base["server"] + "\\" + base["ref"]]
    if base.get("windowsAuth"):
        if os.name != "nt":
            raise ValueError(tr("Вход Windows недоступен. Укажите пользователя 1С в свойствах приложения."))
        args.append("/WA+")
    elif base.get("user"):
        args.extend(["/N", base["user"]])
    return args


def extension_name(path):
    root = ET.parse(path / "Configuration.xml")
    name = root.findtext("./{*}Configuration/{*}Properties/{*}Name", "")
    if not re.fullmatch(r"[^\W\d]\w*", name):
        raise ValueError(tr("Не найдено имя расширения"))
    return name


def update_targets(app, body):
    if "fullTarget" in body:
        if body.get("syncMode") != "full" or body["command"] != "update" or body["fullTarget"] != app["owner"]:
            raise ValueError(tr("Проверьте цель полного обновления"))
        return [app["owner"]]
    if body["command"] == "extension":
        return [body.get("extension")]
    return [app["owner"]] if body.get("syncMode") == "compare" else app["updates"]


def configuration_dump_flags(path, *, extension="", autonomous=False):
    if autonomous:
        options = ["--extension=" + extension] if extension else []
        return ["config", "save", *options, path]
    options = ["-Extension", extension] if extension else []
    return ["/DumpCfg", str(path), *options]


def batch(app, projects, body, autonomous=False):
    if autonomous:
        # The isolated native path picker runs this module without sibling imports.
        import standalone

    cmd = body["command"]
    sync = cmd in ("update", "extension")
    mode = body.get("syncMode", "auto")
    if mode != "auto" and (not sync or mode not in ("full", "compare")):
        raise ValueError(tr("Неизвестный режим обновления"))
    if (cmd == "restore" or (sync and mode != "compare")) and body.get("confirm") != app["id"]:
        raise ValueError(tr("Не подтверждена запись в выбранную базу"))
    if sync:
        ids = update_targets(app, body)
        allowed = [
            p
            for p in projects
            if (p["kind"] == "extension" and p["owner"] == app["owner"])
            or (cmd == "update" and p["id"] == app["owner"])
        ]
        plan = []
        loaded = set()
        for p in sorted(allowed, key=lambda x: bool(x["owner"])):
            if p["id"] not in ids:
                continue
            path = Path(p["path"])
            if path.resolve() != path or not (path / "Configuration.xml").is_file():
                raise ValueError(tr("Проверьте папку проекта {value}", {'value': p["label"]}))
            config = ET.parse(path / "Configuration.xml")
            is_extension = (
                config.find("./{*}Configuration/{*}Properties/{*}ConfigurationExtensionPurpose") is not None
            )
            if bool(p["owner"]) != is_extension:
                raise ValueError(
                    tr("Вид проекта не совпадает с XML. Проверьте настройки проекта {value}", {'value': p["label"]})
                )
            name = extension_name(path) if is_extension else ""
            if name.casefold() in loaded:
                raise ValueError(tr("Повторяется имя расширения {name}", {'name': name}))
            loaded.add(name.casefold())
            plan.append((name, path))
        if not plan or len(loaded) != len(ids):
            raise ValueError(tr("Проверьте состав обновляемых проектов"))
        return plan
    if cmd == "checkModules":
        return [(tr("Проверка модулей"), [
            "/CheckModules", "-ThinClient", "-WebClient", "-Server", "-ExternalConnection",
            "-ExternalConnectionServer", "-ThickClientManagedApplication", "-ThickClientServerManagedApplication",
            "-ThickClientOrdinaryApplication", "-ThickClientServerOrdinaryApplication",
        ])]
    if cmd == "check":
        return [(tr("Проверка конфигурации"), ["/CheckConfig", "-ConfigLogicalIntegrity"])]
    if cmd == "integrity":
        return [(tr("Проверка базы без исправлений"), ["/IBCheckAndRepair", "-LogIntegrity", "-TestOnly"])]
    path = Path(text(body.get("path")))
    if not path.is_absolute():
        raise ValueError(tr("Укажите полный путь"))
    if cmd in ("import", "importExtension"):
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise ValueError(tr("Для импорта нужна новая или пустая папка"))
        name = ""
        if cmd == "importExtension":
            name = body.get("name", "")
            if not re.fullmatch(r"[^\W\d]\w*", name):
                raise ValueError(tr("Укажите имя расширения в базе"))
        if autonomous:
            args = standalone.export_args(path, extension=name)
        else:
            args = ["/DumpConfigToFiles", str(path)]
            if name:
                args.extend(["-Extension", name])
        return [(tr("Импорт в {str}", {'str': (str(path))}), args)]
    flag = {"backup": "/DumpIB", "restore": "/RestoreIB"}.get(cmd)
    if not flag or path.suffix.lower() != ".dt":
        raise ValueError(tr("Проверьте команду и расширение файла"))
    if cmd == "restore":
        if not path.is_file():
            raise ValueError(tr("Файл DT не найден"))
    elif path.exists() or not path.parent.is_dir():
        raise ValueError(tr("Выберите новое имя файла в существующей папке"))
    if autonomous:
        return [(str(path), ["infobase", "dump" if cmd == "backup" else "restore", path])]
    return [(str(path), [flag, str(path)])]


class Platform:
    def __init__(self, guard=None, events=None, *, versions=None, on_debug_stop=None, before_update=None,
                 on_finish=None):
        self.guard = guard or threading.RLock()
        self.events = events
        self.pending = {}
        self.active = None
        self.versions = installed() if versions is None else versions
        self.sync_app = None
        self.agent_base = None
        self.chain_id = uuid4().hex
        self.merging = False
        self.debug_session = None
        self.on_debug_stop = on_debug_stop
        self.before_update = before_update
        self.on_finish = on_finish
        self.updating = set()
        self.update_ticket = None
        self.review = None
        self.question = None
        self.closed = False
        self.progress = dict(state="idle", message="")

    def chain(self):
        job = self.progress
        info = {"chainId": self.chain_id}
        if self.sync_app and not job.get("build"):
            info["applicationId"] = self.sync_app["id"]
            info["operation"] = self.sync_label
        return dict(job, **info)

    def busy(self):
        return self.progress["state"] in ("running", "question")

    def _event(self, level, message, details=""):
        if self.events:
            self.events.add(level, tr("1С"), message, details)

    def import_processor(self, source, destination, version=""):
        from metadata import EXTERNAL_FORMATS, external_object
        from sources import external_bin
        from standalone import command_output

        if external_bin(source):
            raise ValueError(tr("Файлы из bin общей папки уже собраны и недоступны для повторного импорта"))
        # 高版本导出的 XML 可能无法由绑定应用的低版本平台重新加载。
        preferred = next((p for p in self.versions.values() if available(p / program("ibcmd"))
                          and available(p / program("1cv8"))), None) if not version else None
        folder = preferred or self.version_folder(version)
        designer = folder / program("1cv8")
        if not available(designer):
            raise ValueError(tr("Для импорта .epf и .erf нужен установленный Конфигуратор"))
        with temporary_directory(prefix="bt-epf-") as temp, temporary_directory(prefix="bt-import-") as staging:
            db = Path(temp) / "db"
            log = Path(temp) / "designer.log"
            output = Path(staging) / (source.stem + ".xml")
            ibcmd = folder / program("ibcmd")
            create = ([ibcmd, "infobase", "create", f"--db-path={db}", f"--data={temp}/data"] if available(ibcmd) else
                      create_temp_base_command(designer, db, log))
            for args in (
                create,
                [designer, "DESIGNER", "/F", db, "/DisableStartupDialogs", "/DisableStartupMessages",
                 "/DumpExternalDataProcessorOrReportToFiles", output, source, "/Out", log],
            ):
                try:
                    result = reader_processes.run_batch(args, cwd=temp, capture_output=True, timeout=120)
                except subprocess.TimeoutExpired:
                    raise ValueError(tr("Истекло время ожидания импорта внешнего объекта")) from None
                if result.returncode:
                    details = log.read_text("utf-8-sig", errors="replace") if log.is_file() else command_output(result)
                    raise ValueError(tr("Не удалось импортировать внешний объект. {value}", {'value': details[-1200:]}))
            if not output.is_file() or EXTERNAL_FORMATS[external_object(output).tag] != source.suffix.lower():
                raise ValueError(tr("1С не выгрузила внешнюю обработку или отчёт нужного вида"))
            target = destination / uuid4().hex
            move_verified(Path(staging), target)
            return target / output.name

    @staticmethod
    @contextmanager
    def local_debug_server(folder):
        # 按应用缓存会让断开的会话遗留 dbgs。服务随会话释放，并由 reader 兜底回收。
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        exe = folder / program("dbgs")
        proc = reader_processes.start_service(
            [exe, "--addr=127.0.0.1", f"--port={port}", f"--ownerPID={os.getpid()}"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(80):
                if proc.poll() is not None:
                    break
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
                except OSError:
                    time.sleep(0.05)
                    continue
                yield f"http://127.0.0.1:{port}"
                return
            raise ValueError(tr("Не удалось запустить локальный сервер отладки"))
        finally:
            reader_processes.stop_service(proc)

    def version_folder(self, version):
        folder = next(
            (
                d
                for v, d in self.versions.items()
                if not version or v == version or v.startswith(version + ".")
            ),
            None,
        )
        if not folder:
            raise ValueError(
                tr(
                    "Платформа {version} не найдена. Выберите установленную версию в свойствах приложения.", {
                    'version': version})
            )
        return folder

    def platform_folder(self, base):
        folder = self.version_folder(base["version"])
        if base["kind"] == "file" and not (Path(base["folder"]) / "1Cv8.1CD").is_file():
            raise ValueError(tr("Файл 1Cv8.1CD не найден в каталоге базы"))
        return folder

    def discard_review(self):
        self.update_ticket = None
        self.agent_base = None
        if self.review:
            self.review.close()
            self.review = None
            if self.progress.get("review"):
                self.progress = dict(state="idle", message="")

    def _activity(self, title, total, previous=None, **context):
        from process_log import ProcessLog

        activity = ProcessLog(lambda data: self._running(data, **context), title, total, previous, event=self._event)
        self.active = activity.control
        return activity

    def stop_operation(self, token):
        with self.guard:
            if self.progress["state"] != "running" or not self.active or self.active.token != token:
                raise ValueError(tr("Операция уже завершена или сменилась"))
            self.active.stop()
            with using(self.active.language):
                self.progress = dict(self.progress, stopping=True, message=tr("Остановка операции…"))
            return self.progress

    @staticmethod
    def _cancelled(activity, *, creating=False):
        if creating:
            return dict(state="cancelled", message=tr.shared(
                "{title} · Создание остановлено. Привязка не изменилась.", {"title": activity.title}))
        return {
            "state": "cancelled",
            "message": tr.shared("{title} · Операция остановлена принудительно. Изменения могут быть записаны частично. Проверьте результат перед повторным запуском.", {
                'title': activity.title}),
        }

    def start(self, app, projects, body, update=None, *, publish=None, debug_execution=None, external_file=None):
        base = update.base if update else command_connection(app["base"], body)
        folder = self.platform_folder(base)
        cmd = body["command"]
        profile = validate_profile(body["profile"]) if cmd == "debug" and "profile" in body else None
        if profile:
            body = dict(body, debugUrl=profile["url"], debugAlias=profile["alias"],
                        attachOnly=profile["client"] == "attach")
            if profile["auth"] != "application":
                base = dict(base, windowsAuth=False, user=profile["user"] if profile["auth"] == "named" else "")
                base.pop("protectedPassword", None)
        common = arguments(base)
        if cmd in ("launch", "designer", "debug"):
            self.sync_app = None
            self.chain_id = uuid4().hex
            thin = program("1cv8c")
            exe = thin if cmd != "designer" and available(folder / thin) else program("1cv8")
            agent = None
            address = ""
            if cmd == "debug":
                address = body.get("debugUrl", "").strip()
                alias = body.get("debugAlias", "").strip()
                if external_file and body.get("attachOnly"):
                    raise ValueError(tr("Выберите профиль с запуском клиента 1С."))
            if cmd == "debug" and server_database.held(app["base"]):
                if body.get("attachOnly"):
                    raise server_database.work_error("ibsrv", tr("Для подключения к запущенному сеансу нужен кластер 1С."))
                if not debug_execution or not debug_execution.ibsrv:
                    raise server_database.hold_error()
            if cmd == "debug" and not body.get("attachOnly"):
                kind = profile["client"] if profile else "thin"
                execution = debug_execution or execution_for(app["base"], None)
                address, alias, agent = execution.debug_target(folder, kind, common, address, alias)
                exe = thin if kind == "thin" else program("1cv8")
                if not available(folder / exe):
                    raise ValueError(tr("Не установлен выбранный клиент 1С · {exe}", {'exe': exe}))
                if kind != "thin":
                    common.append("/RunModeManagedApplication" if kind == "managed" else "/RunModeOrdinaryApplication")
                if profile and profile["auth"] != "application":
                    common.append("/WA-")
                if profile and profile["parameter"]:
                    common.extend(["/C", profile["parameter"]])
            args = [folder / exe, "DESIGNER" if cmd == "designer" else "ENTERPRISE", *common]
            if cmd == "debug":
                if address and not re.fullmatch(r"https?://[\w.-]+:\d{1,5}", address):
                    raise ValueError(tr("Пример адреса сервера отладки — http://localhost:1550"))
                if self.debug_session and self.debug_session.active():
                    raise ValueError(tr("Сначала отключите активный отладчик"))
                if not address and (base["kind"] == "server" or body.get("attachOnly")):
                    raise ValueError(tr("Укажите адрес сервера отладки"))
                from debug_session import DebugSession
                alias = alias or base.get("ref", "DefAlias")
                server = nullcontext(address) if address else self.local_debug_server(folder)
                session = DebugSession(alias, app, projects, on_stop=self.on_debug_stop, agent=agent)
                address = session.start(server, body["debugSettings"], body.get("debugPassword", ""))
                args += ["/Debug", "-http", "/DebuggerURL", address]
                # /Execute 把 ERF 当成处理打开，导致空白窗体。报表由客户端的“打开”命令加载。
                if external_file and external_file.suffix.lower() == ".epf":
                    args += ["/Execute", str(external_file)]
            if cmd == "debug" and body.get("attachOnly"):
                self.debug_session = session
                self.progress = dict(state="done", message=tr("{value} · отладчик подключён {address}", {'value': base["name"], 'address': address}))
                return self.progress
            try:
                client = client_auth.spawn(
                    args, base, creationflags=getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0),
                    start_new_session=sys.platform.startswith("linux"),
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            except Exception:
                if cmd == "debug":
                    session.close()
                raise
            if cmd == "debug":
                session.client = client
                self.debug_session = session
            self.progress = dict(
                state="done", message=tr("{value} · команда запуска передана платформе {address}", {'value': base["name"], 'address': address})
            )
            self._event("info", tr("Команда запуска передана платформе"), args[1])
        else:
            check_only = update and update.check_only
            plan = [] if check_only else batch(app, projects, body, base.get("useStandalone", False))
            if cmd in ("update", "extension") and update is None:
                raise ValueError(tr("Обновление требует проверки синхронизации"))
            self.sync_app = app if update else None
            self.chain_id = uuid4().hex
            if update:
                self.sync_label = tr("Проверка перед отладкой") if check_only else {"auto": tr("Обновление"), "compare": tr("Сравнение"), "full": tr("Полное обновление")}[update.mode]
            self.updating = set(update_targets(app, body)) if update else set()
            total = len(plan) if not update else 2 if update.mode == "compare" else 2 * len(plan) + 2
            activity = self._activity(base["name"], total + (2 if publish else 0))
            if check_only:
                activity.step(tr("Подготовка проверки перед отладкой"))
            else:
                self.progress = {"state": "running", "message": tr("{value} · подготовка", {'value': base["name"]}), "process": activity.snapshot()}
            try:
                threading.Thread(target=in_workspace(localized(self.execute)), args=(folder, base, common, plan, update),
                                 kwargs={"activity": activity, "publish": publish}, daemon=True).start()
            except RuntimeError as exc:
                self.updating = set()
                self.progress = dict(state="error", message=tr("Не удалось запустить команду · {str}", {'str': (str(exc))}))
                self._event("error", self.progress["message"])
        return self.progress

    def start_merge(self, view, selection, resume, writer, update_identities):
        update = view.update
        base = update.base
        activity = self._activity(base["name"], 1)

        def merge():
            try:
                groups, _ = selection
                if update.connection:
                    # 比较时若回退到批处理，确认时也不能静默切换到刚刚重连的代理。
                    session = current_execution(base).session
                    if session is not update.connection_session or (session is not None and not session.alive()):
                        raise ValueError(tr("Сеанс базы изменился. Повторите сравнение."))
                if update.body.get("verifyReview"):
                    update.verify_review(self.platform_folder(base), activity)
                count = view.apply_selection(selection, activity, writer, update_identities)
                if count:
                    activity.merged_projects = sorted({key for key, _ in groups})
                    if activity.database_update:
                        activity.database_update.update(projectFilesWritten=count, backupToken=view.token)
                    activity.step(tr("Перенесено файлов в проект · {count}", {'count': format(count)}))
                if resume:
                    update.accept_review(view, activity)
                    return batch(update.app, list(update.projects.values()), update.body, base.get("useStandalone"))
            finally:
                view.close()

        # 接收决定后由队列独占临时目录，HTTP 请求只返回初始进度。
        previous = self.progress
        self.review = None
        ticket, self.update_ticket = self.update_ticket, None
        self.merging = True
        self.updating = {p["id"] for p in update.projects.values()}
        activity.step(tr("Подготовка объединения"))
        initial = self.progress
        try:
            threading.Thread(target=in_workspace(localized(self.execute)), args=(None, base, None, [], update),
                             kwargs={"merge": merge, "activity": activity}, daemon=True).start()
        except RuntimeError as exc:
            self.updating = set()
            self.merging = False
            self.review = view
            self.update_ticket = ticket
            self.progress = previous
            raise ValueError(tr("Не удалось запустить объединение · {str}", {'str': (str(exc))})) from exc
        return initial

    def dump_configuration(self, folder, base, output, extension, activity):
        flags = configuration_dump_flags(output, extension=extension, autonomous=base.get("useStandalone", False))
        title = (tr("Выгрузка расширения · {name}", {"name": extension}) if extension
                 else tr("Выгрузка основной конфигурации"))
        return self._plan_step(folder, base, arguments(base), title, flags, None, activity)

    def start_transfer(self, title, total, operation, *, files_only=False, create_base=False, import_new=False,
                       on_result=None, connection=None):
        def execute():
            try:
                revision = operation(activity)
                if files_only:
                    result = dict(state="done", message=tr("{title} · Выгрузка завершена", {'title': title}))
                elif create_base:
                    result = dict(state="done", message=tr("{title} · База создана и привязана", {'title': title}),
                                  createdBase=True, workspaceRevision=revision)
                else:
                    result = dict(state="done", message=tr("{title} · Импорт завершён", {'title': title}), workspaceRevision=revision)
            except Exception as exc:
                creating = create_base or (import_new and not activity.done)
                message, details = str(exc), {}
                if connection and not activity.control.stopped.is_set():
                    with suppress(reader_processes.OperationStopped):
                        message, details = self._diagnosed(*connection, exc, activity)
                result = (self._cancelled(activity, creating=creating) if activity.control.stopped.is_set()
                          else {"state": "error", "message": title + " · " + message, **details})
                if result["state"] == "error" and (
                    isinstance(exc, (ibcmd_auth.LoginError, ibcmd_auth.WindowsLoginError))
                    or ibcmd_auth.DENIED.search(str(getattr(exc, "output", "") or message))
                ):
                    result["loginError"] = True
            result["process"] = activity.finish(result["state"])
            if on_result:
                with self.guard:
                    on_result(result)
            self.drain_builds(result)

        self.discard_review()
        self.sync_app = None
        self.chain_id = uuid4().hex
        self.updating = set()
        activity = self._activity(title, total)
        initial = dict(state="running", message=tr("{title} · Подготовка", {'title': title}),
                       process=activity.snapshot())
        self.progress = initial
        try:
            threading.Thread(target=in_workspace(localized(activity.control.run)), args=(execute,), daemon=True).start()
        except RuntimeError as exc:
            self.updating = set()
            self.progress = dict(state="error", message=tr("Не удалось запустить операцию · {str}", {'str': (str(exc))}))
            raise ValueError(self.progress["message"]) from exc
        return initial

    def _running(self, process, build=False, **context):
        self.progress = dict(state="running", message=process["title"] + " · " + process["steps"][-1]["title"],
                             process=process, build=build, **context)

    def answer_sessions(self, token, decision):
        with self.guard:
            question = self.question
            if not question or question.data["token"] != token:
                raise ValueError(tr("Запрос устарел. Проверьте состояние обновления."))
            if decision not in ("cancel", question.data["decision"]):
                raise ValueError(tr("Выберите доступное действие для сеансов."))
            self.question = None
            with using(self.active.language):
                message = tr("Отмена обновления…") if decision == "cancel" else tr("Продолжение обновления…")
            self.progress = {"state": "running", "process": self.progress["process"], "message": message}
            question.answer = decision
            question.ready.set()
            return self.progress

    def ask_sessions(self, question, activity):
        with self.guard:
            if self.closed or activity.control.stopped.is_set():
                return "cancel"
            self.question = question
            self.progress = {
                "state": "question", "process": activity.snapshot(), "sessions": question.data,
                "message": tr("{title} · Активные сеансы. Ожидается решение.", {'title': activity.title}),
            }
        question.ready.wait()
        return question.answer

    def _plan_step(self, folder, base, common, title, flags, update, activity, target=None):
        from base_sessions import (
            SessionQuestion,
            apply_flags,
            autonomous_apply_sessions,
            autonomous_http_sessions,
            autonomous_session_command,
            answer_text, diagnose,
            supports_termination,
        )
        from process_log import PlatformFailure, command_name
        execution = current_execution(base)
        session = execution.session
        apply = apply_flags(flags, execution.ibcmd) if update else None
        action = title
        expected = None
        retried = False
        while True:
            http_sessions = {}
            command = command_name(flags, execution.ibcmd)
            activity.step(action, command.replace("1cv8 DESIGNER ", session.label + " · ", 1) if session else command)
            # Список мешающих сеансов относится только к прошлой попытке.
            activity.database_update.pop("blockedSessions", None)
            try:
                return execution.run(folder, base, common, title, flags, activity, self._event)
            except PlatformFailure as exc:
                if server_database.autonomous(base) or not apply or retried:
                    raise
                if execution.ibsrv and exc.reason in {"canceled", "cancel"}:
                    # 旧版本遇到 HTTP 会话时会直接取消应用，需从同一 ibsrv 读取会话。
                    activity.close_step("question")
                    message = answer_text(base, str(exc), activity)
                    pending = update.pending_file(target) if target is not None else None
                    try:
                        http_sessions, retried = autonomous_apply_sessions(session, activity, pending)
                        activity.close_step("done")
                    except ValueError as error:
                        activity.close_step("error")
                        message += tr("\nСписок сеансов недоступен. {str}", {'str': answer_text(base, str(error), activity)})
                    if retried:
                        action = tr("{title} · Повторное применение", {'title': title})
                        continue
                    rows = list(http_sessions.values()) or None
                else:
                    message, rows = diagnose(folder, base, exc, activity, for_apply=True)
                if rows is None:
                    raise ValueError(message) from exc
            activity.close_step("question")
            can_terminate = bool(http_sessions) or (expected is None and supports_termination(folder, base))
            if can_terminate and expected is None:
                expected = update.checkpoint(folder, base, activity)
                activity.close_step("done")
            question = SessionQuestion(base, title, rows, can_terminate)
            decision = self.ask_sessions(question, activity)
            if decision == "cancel":
                return None
            if expected is not None and update.checkpoint(folder, base, activity) != expected:
                raise ValueError(tr("За время ожидания база или проект изменились. Запустите обновление заново."))
            # 授权仅用于本次应用。后续重试及下一项目均不继承强制结束会话参数。
            target = None
            flags = apply
            action = tr("{title} · Повторное применение", {'title': title})
            if decision == "terminate":
                action = tr("{title} · Завершение сеансов и применение", {'title': title})
                if http_sessions:
                    live = autonomous_http_sessions(session, activity)
                    for uid in http_sessions:
                        if uid in live:
                            autonomous_session_command(session, "terminate", "--session=" + uid, activity=activity)
                else:
                    flags = [*apply, "-SessionTerminate", "force"]

    def execute(self, folder, base, common, plan, update=None, *, merge=None, activity=None, publish=None):
        if activity is None:
            activity = self._activity(base["name"], 2 * len(plan) + 2 if update else len(plan))
        activity.control.run(self._execute, folder, base, common, plan, update, merge, activity, publish)

    @staticmethod
    def _diagnosed(folder, base, exc, activity):
        """The text of a failure and the sessions or the answer of the platform for its window."""
        from base_sessions import diagnose
        from process_log import PlatformFailure

        if not isinstance(exc, PlatformFailure):
            return str(exc), {}
        if server_database.autonomous(base):
            return str(exc), {"platformDetails": exc.details} if exc.details else {}
        message, rows = diagnose(folder, base, exc, activity)
        if rows:
            return message, {"sessions": {"name": base["name"], "rows": rows}}
        return message, {"platformDetails": exc.details} if exc.details else {}

    def _execute(self, folder, base, common, plan, update, merge, activity, publish):
        from process_log import PlatformFailure

        completed = []
        flags = []
        archives = None
        scope = ExitStack()
        summary = {}
        tracking = update is not None and getattr(update, "body", {}).get("mcpUpdate") is True
        if tracking:
            summary = activity.database_update
            summary.update(stage="comparison", mainConfiguration="notStarted", databaseConfiguration="notStarted",
                           syncState="notStarted", moduleCheck="notRun", needsApply=None)
        try:
            if update and update.connection:
                from platform_session import session_scope

                report_connection = (lambda: activity.step(tr("Подключение к базе"))) if update.check_only else None
                connection = update.connection.ensure(folder or self.platform_folder(base), base,
                                                      on_connect=report_connection)
                if server_database.held(base) and not connection:
                    raise server_database.hold_error()
                scope.enter_context(session_scope(connection))
                if not merge:
                    update.connection_session = connection
            if update and update.check_only:
                reason = update.debug_status(folder, update.inspection_base(), activity)
                activity.control.commit()
                self.drain_builds(dict(state="done", process=activity.finish("done"), debugReason=reason,
                                       message=base["name"] + " · " + (reason or tr("База актуальна"))))
                return
            if merge:
                summary.update(stage="merge")
                plan = merge()
                if plan is None:
                    summary.update(stage="done", mainConfiguration="unchanged", databaseConfiguration="unchanged")
                    activity.control.commit()
                    self.drain_builds(dict(state="done", process=activity.finish("done"),
                                           message=tr("{value} · Файлы проекта записаны. База не изменена.", {'value': base["name"]})))
                    return
                folder = self.platform_folder(base)
                common = arguments(base)
            elif update and update.mode == "compare":
                activity.total = activity.completed = 2
                self.review = update.compare_only(folder, update.inspection_base(), activity)
                activity.control.commit()
                if self.review:
                    self.drain_builds(dict(state="review", review=self.review.token, process=activity.finish("review"),
                                           message=tr("{value} · Найдены различия. База не изменена.", {'value': base["name"]})))
                else:
                    self.drain_builds(dict(state="done", process=activity.finish("done"), identical=True,
                                           message=tr("{value} · Различий нет", {'value': base["name"]})))
                return
            if update:
                review = None if merge else update.before(folder, update.inspection_base(), activity)
                if review:
                    self.review = review
                    activity.control.commit()
                    self.drain_builds(dict(state="review", review=review.token,
                                           process=activity.finish("review"),
                                           message=tr("{value} · Требуется сравнение. База не изменена.", {'value': base["name"]})))
                    return
                archives = temporary_directory(prefix="bt-update-", ignore_cleanup_errors=True)
                summary.update(stage="prepare")
                plan = update.prepare(plan, Path(archives.name), activity, folder=folder)
                if tracking and "" in update.projects and "" not in update.apply_steps.values():
                    summary.update(mainConfiguration="unchanged", databaseConfiguration="unchanged", needsApply=False)
                if not plan:
                    summary.update(stage="done", syncState="upToDate")
                activity.total = activity.completed = len(plan) + 2 if plan else 1
                activity.done += 1
                if not plan:
                    completed.append(tr("Нет изменений. Загрузка не требуется."))
                elif self.before_update:
                    self.before_update(base, activity, tracking)
            with publish(folder, base, activity) if publish else nullcontext() as attach:
                for number, (title, flags) in enumerate(plan):
                    if update and server_database.autonomous(base) and number in update.load_steps:
                        update.loading(update.load_steps[number])
                    target = update.apply_steps.get(number) if update else None
                    if tracking:
                        # Each series of imports ends with an apply step for the same target.
                        name = next(name for index, name in update.apply_steps.items() if index >= number)
                        summary.update(stage="apply" if target is not None else "import", target=name or "Configuration")
                        if not name:
                            if target is None:
                                summary.update(mainConfiguration="running")
                            else:
                                summary.update(mainConfiguration="imported" if name in update.inputs else "alreadyImported",
                                               databaseConfiguration="running", needsApply=True)
                    if target is not None:
                        update.loaded(target)
                    report = self._plan_step(folder, base, common, title, flags, update, activity, target)
                    if report is None:
                        self.drain_builds({
                            "state": "cancelled", "process": activity.finish("cancelled"),
                            "message": tr("{value} · Обновление отменено. Ранее выполненные шаги сохранены.", {'value': base["name"]}),
                        })
                        return
                    if target is not None:
                        if target == "":
                            summary.update(databaseConfiguration="applied", needsApply=False)
                        update.applied(target)
                    completed.extend(report)
                    activity.done += 1
            if update and plan:
                summary.pop("target", None)
                summary.update(stage="sync", syncState="running")
                update.after(folder, base, activity)
                summary.update(stage="done", syncState="verified")
            result = dict(state="done", message=tr("{value} · Готово\n{join}", {'value': base["name"], 'join': ("\n".join(completed))}))
            if update:
                result.update(synchronized=True, updated=[p["id"] for p in update.projects.values()])
            if attach:
                activity.step(tr("Подключение к Workspace"))
                result["workspaceRevision"] = attach()
            else:
                activity.control.commit()
        except Exception as exc:
            if summary:
                for field in ("mainConfiguration", "databaseConfiguration", "syncState"):
                    if summary.get(field) == "running":
                        summary[field] = "error"
            if activity.control.stopped.is_set():
                if self.review:
                    self.review.close()
                    self.review = None
                self.drain_builds(dict(self._cancelled(activity), process=activity.finish("cancelled")))
                return
            try:
                message, details = self._diagnosed(folder, base, exc, activity)
                if update and flags and isinstance(exc, PlatformFailure):
                    from load_references import update_references
                    locations = update_references(exc, update, number)
                    if locations:
                        details["loadReferences"] = locations
            except reader_processes.OperationStopped:
                self.drain_builds(dict(self._cancelled(activity), process=activity.finish("cancelled")))
                return
            if (isinstance(exc, PlatformFailure) and message == str(exc)
                    and details.get("loadReferences", {}).get("exists") is not False
                    and {"-partial", "--partial"} & set(flags)):
                message += tr("\nЕсли ошибка повторится, выберите \"Полное обновление из проекта\".")
            if activity.merged_projects:
                completed.insert(0, tr("Выбранные изменения уже записаны в проект."))
            result = {
                "state": "error",
                "message": base["name"] + " · " + message
                + (tr("\nВыполнено ранее\n{join}", {'join': ("\n".join(completed))}) if completed else ""),
            }
            result.update(details)
        finally:
            try:
                if archives:
                    archives.cleanup()
            finally:
                scope.close()
        result["process"] = activity.finish(result["state"])
        self.drain_builds(result)

    def enqueue_build(self, source, base, *, report, **options):
        with self.guard:
            self.pending[source] = base, options, report, current.get()
            if not self.busy():
                self.update_ticket = None
                self.chain_id = uuid4().hex
                self.sync_app = None
                self.progress = dict(state="running", build=True, message=tr("Сохранено · Сборка {name}", {'name': source.name}))
                try:
                    threading.Thread(target=in_workspace(localized(self.drain_builds)), daemon=True).start()
                except RuntimeError as exc:
                    self.pending.pop(source)
                    self.progress = dict(state="error", build=True, message=tr.shared(
                        "Не удалось запустить сборку · {str}", {"str": error_text(exc)}))
                    report("error", self.progress["message"])
                    self._event("error", self.progress["message"])
            return self.progress

    def _finish(self, progress):
        self.progress = progress
        if self.on_finish:
            self.on_finish()

    def drain_builds(self, previous=None):
        with using(current.get()):
            self._drain_builds(previous)

    def _drain_builds(self, previous):
        # One outcome per command, including an early stop for comparison.
        if previous and self.events:
            self.events.platform(previous)
        # 命令结束与取下一项必须在同一把锁下完成，避免保存请求丢失。
        results = {}
        process = previous.get("process") if previous else None
        # 后续自动构建可能早于下一次轮询，保留已发布的工作区版本。
        published = {"workspaceRevision": previous["workspaceRevision"]} if previous and "workspaceRevision" in previous else {}
        while True:
            with self.guard:
                self.updating = set()
                self.active = None
                self.merging = False
                if not self.pending:
                    if not results:
                        self._finish(previous)
                        return
                    reports = list(results.values())
                    if previous:
                        reports.append(previous)
                    reports.sort(key=lambda r: r["state"] not in ("error", "cancelled"))
                    summary = dict(state=reports[0]["state"], build=reports[0] is not previous,
                                   process=process, message="\n".join(r["message"] for r in reports), **published)
                    if previous:
                        for key in ("debugReason", "synchronized", "updated", "loginError"):
                            if key in previous:
                                summary[key] = previous[key]
                    if previous and previous.get("review"):
                        summary.update(state="review", review=previous["review"])
                    if previous and previous.get("sessions"):
                        summary["sessions"] = previous["sessions"]
                    self._finish(summary)
                    return
                source = next(iter(self.pending))
                base, options, report, lang = self.pending.pop(source)
                current.set(lang)
                name = base["name"] if base else source.stem
                title = tr.shared("{value} · Сборка {name}", {"value": name, "name": source.name})
                report("running", title)
                activity = self._activity(name, 1, process, build=True, **published)
                activity.step(tr("Сборка {name}", {"name": source.name}), "1cv8 DESIGNER /LoadExternalDataProcessorOrReportFromFiles")
            try:
                output = activity.control.run(self.build_external, source, base, activity.returned,
                                              on_publish=lambda path: report("done", tr.shared("Сборка завершена"), path),
                                              **options)
                process = activity.finish("done")
                if output:
                    if self.events:
                        # 普通日志会隐藏绝对路径，只有发布成功的目标文件单独传给事件日志。
                        message = (tr("Внешний отчёт {name} успешно обновлён.", {"name": output.name})
                                   if output.suffix == ".erf" else
                                   tr("Внешняя обработка {name} успешно обновлена.", {"name": output.name}))
                        self.events.add("info", tr("1С"), message, output=output)
                    results[source] = dict(state="done", message=tr("{value} · Собрано · {output}", {'value': name, 'output': format(output)}))
            except reader_processes.OperationStopped:
                process = activity.finish("cancelled")
                results[source] = self._cancelled(activity)
                with self.guard:
                    report("cancelled", results[source]["message"])
            except (ValueError, OSError, ET.ParseError, RuntimeError) as exc:
                process = activity.finish("error")
                self._event("error", tr("Ошибка сборки · {name}", {'name': source.name}), str(exc))
                with self.guard:
                    if source not in self.pending:
                        results[source] = dict(state="error", message=tr.shared(
                            "{title} · {error}", {"title": title, "error": error_text(exc)}))
                        report("error", results[source]["message"])

    def build_external(self, source, base, on_return=None, *, root=None, version="", bound=False, on_publish=None):
        from base_sessions import designer_busy
        from metadata import EXTERNAL_FORMATS, external_object
        from sources import external_folder, external_member, external_tree

        if bound and not base:
            raise ValueError(tr.shared("Для папки недоступно приложение сборки. Проверьте приложения базовой конфигурации и настройки папки"))
        if base:
            base = command_connection(base, {"command": "build"})
            folder, connection_args = self.platform_folder(base), arguments(base)
        else:
            folder, connection_args = self.version_folder(version), []
        if not available(folder / program("1cv8")):
            raise ValueError(tr("Не найден Конфигуратор выбранной платформы"))
        if source.resolve(strict=True) != source or source.with_suffix("").resolve() != source.with_suffix(""):
            raise ValueError(tr("Изменился путь исходников"))
        if root:
            external_folder(root)
            external_member(root, source)
            subtree = source.with_suffix("")
            if subtree.exists() and not subtree.is_dir():
                raise ValueError(tr("Ожидается каталог исходников · {name}", {"name": subtree.name}))
            for _ in external_tree(subtree):
                pass
        obj = external_object(source)
        suffix = EXTERNAL_FORMATS[obj.tag]
        target = checked((root or project_data(source)) / "bin")
        if target == source.with_suffix(""):
            raise ValueError(tr("Недопустимый каталог bin"))
        if root and any(p.name.casefold() == "bin" and p.name != "bin" for p in root.iterdir()):
            raise ValueError(tr("Зарезервированное имя bin уже занято"))
        destination = target / (source.stem + suffix)
        with temporary_directory(prefix="bt-build-") as tmp:
            # A second Designer cannot open the same infobase. Only retry that
            # particular failure, in a clean directory and without credentials.
            for session in ([base, None] if base else [None]):
                work = Path(tmp) / ("bound" if session else "standalone")
                work.mkdir()
                output, log = work / destination.name, work / "build.log"
                args = [folder / program("1cv8"), "DESIGNER", *(connection_args if session else []),
                        "/DisableStartupDialogs", "/DisableStartupMessages",
                        "/LoadExternalDataProcessorOrReportFromFiles", source, output, "/Out", log]
                try:
                    process = reader_processes.run_batch(args, cwd=work, timeout=180, client_base=session)
                except subprocess.TimeoutExpired:
                    raise ValueError(tr("Истекло время ожидания сборки")) from None
                success = not process.returncode and output.is_file() and output.stat().st_size
                details = log.read_text("utf-8-sig", errors="replace") if not success and log.is_file() else ""
                if session and designer_busy(details):
                    self._event("warning", tr("База открыта в Конфигураторе. Повторная сборка без подключения к базе."))
                    continue
                if on_return:
                    on_return(process.returncode)
                if success:
                    break
                details = client_auth.redact(session, details)[-2500:]
                check_windows_login(args, details)
                message = tr("1С не создала {name} · код {returncode} {details}", {
                    "name": destination.name, "returncode": process.returncode, "details": details})
                if not base:
                    message += " " + tr("Для типов конфигурации выберите базовую конфигурацию в настройках папки.")
                elif not session:
                    message += " " + tr("База занята Конфигуратором. Сборка без базы не удалась. Если нужны типы конфигурации, освободите базу или выберите другое приложение сборки.")
                raise ValueError(message)
            with self.guard:
                # 新保存已排队时丢弃旧产物，保留上次成功的文件。
                if source in self.pending:
                    return None
                if self.active:
                    self.active.commit()
                if root:
                    with project_lock(root):
                        external_member(root, source)
                        if external_object(source).get("uuid") != obj.get("uuid"):
                            raise ValueError(tr("Исходный объект изменился во время сборки"))
                        self.publish_external(output, destination, source, obj.get("uuid", ""))
                else:
                    checked(target).mkdir(parents=True, exist_ok=True)
                    replace_file(output, checked(destination))
                if on_publish:
                    on_publish(destination)
                return destination

    @staticmethod
    def publish_external(output, destination, source, uuid):
        def digest(path):
            with path.open("rb") as stream:
                return file_digest(stream, "sha256").hexdigest()

        records = external_build_records(source)
        active = next(records)
        previous = ""
        destination = checked(destination)
        exists = destination.exists()
        if exists:
            if destination.is_file():
                actual = digest(destination)
                for record in chain((active,), records):
                    try:
                        data = json.loads(record.read_text("utf-8"))
                    except (OSError, ValueError):
                        continue
                    if (isinstance(data, dict) and data.get("source") == str(source) and data.get("uuid") == uuid
                            and data.get("destination") == str(destination) and isinstance(data.get("digests"), list)
                            and actual in data["digests"]):
                        previous = actual
                        break
            if not previous:
                raise ValueError(tr("Файл {name} уже существует и не принадлежит этой сборке", {"name": destination.name}))
        target = destination.parent
        saved = active.read_bytes() if active.is_file() else None
        try:
            checked(target).mkdir()
            created = True
        except FileExistsError:
            if not checked(target).is_dir():
                raise
            created = False
        try:
            published = digest(output)
            # Запись обеих контрольных сумм позволяет восстановить владение при прерванной публикации.
            write_json(active, dict(source=str(source), uuid=uuid, destination=str(destination),
                                    digests=[x for x in (previous, published) if x]))
            if exists:
                if digest(checked(destination)) != previous:
                    raise ValueError(tr("Файл {name} изменился во время публикации", {"name": destination.name}))
                replace_file(output, destination)
            else:
                publish_base(output, destination)
        except BaseException:
            try:
                if saved is None:
                    checked(active).unlink(missing_ok=True)
                else:
                    atomic_write(active, saved)
            except (OSError, ValueError):
                pass
            if created:
                try:
                    checked(target).rmdir()
                except (OSError, ValueError):
                    pass
            raise

    def close(self):
        with self.guard:
            self.closed = True
            if self.question:
                self.answer_sessions(self.question.data["token"], "cancel")
        self.discard_review()
        if self.debug_session:
            self.debug_session.close()


if __name__ == "__main__":
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    mode = sys.argv[1]
    if mode == "folder":
        print(filedialog.askdirectory(parent=root) or "")
    elif mode == "processor":
        print(filedialog.askopenfilename(parent=root, filetypes=[(sys.argv[2], "*.xml *.epf *.erf")]) or "")
    elif mode == "restore":
        print(filedialog.askopenfilename(parent=root, filetypes=[(sys.argv[2], "*.dt")]) or "")
    else:
        ext = "." + mode if mode in ("cf", "cfe") else ".dt"
        print(
            filedialog.asksaveasfilename(
                parent=root, defaultextension=ext, filetypes=[(sys.argv[2], "*" + ext)]
            )
            or ""
        )
