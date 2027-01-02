"""Workspace registry and project associations."""

from language import localized, render, tr, using
import os
import re
import threading
import templates
from collections import deque
from contextlib import contextmanager, nullcontext, suppress
from copy import deepcopy
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5
from xml.etree import ElementTree as ET

from bsl_install import AnalyzerInstall
from bsl_service import LanguageServer
from base_status import BaseStatus
from event_log import EventLog
import ibcmd_auth
import server_database
import ide_settings
import bsl_settings
from metadata import Dump, EXTERNAL_FORMATS
from metadata_merge import Comparison
from extension_borrow import borrow, original_location, refresh_form
from infobase_sync import Update, database_address
from database_dump import database_dump, dump_file, save_configuration
from database_update import database_update
from process_log import timings
from workspace_mcp import keep_main_connection, workspace_options
from platform_session import WorkspaceConnection, identity as session_identity
from platform_execution import current_execution, execution_for
from snapshot_cleanup import SnapshotCleanup
from source_guard import SourceGuard
from incremental import VersionIndex
from git_connection import project_folder, repository_paths
from git_workspace import initialize_project
from source_git import export_commit, history
from sources import configuration_descriptor, configuration_source, directory, discover, external_source, identify, selected_source
from sources import (EXTERNAL_FOLDER, EXTERNAL_FOLDER_MARKER, external_bin, external_folder,
                     external_member, external_members, external_tree)
from platform1c import Platform, command_connection, connections, connection
from platform_paths import build_number
from creation import validate_name
from project_setup import create_file_base, export_paths, export_xml, file_base_exists
from project_setup import destination, export_projects, import_generation, import_layout, list_extensions, new_project, export_supplier
from project_setup import EXTERNAL, create_external_folder, external_destination, import_external_member
from project_removal import SourceRemovals, removal_targets
from reader_processes import BatchControl, OperationStopped, current_activity
from storage import checked, in_workspace, is_service_path, local_dir, prepare_private_dir, runtime, workspace_method
from storage import initialize_registry, open_registry, prepare_source, profile, publish_registry, root_key, save_registry, write_json


def listed_id(base):
    # Confirmations belong to this launcher entry even if the list is reordered.
    return "listed:" + uuid5(NAMESPACE_URL, repr(base)).hex


def prefix(key):
    return "" if key == "main" else "@" + key + "/"


def qualify(value, scope):
    """Translate navigation addresses only. XML, BSL, property values and labels stay untouched."""
    if scope:
        if isinstance(value, list):
            for row in value:
                qualify(row, scope)
        elif isinstance(value, dict):
            for k, v in value.items():
                if k in ("path", "owner", "target") and isinstance(v, str) and (
                    v.endswith((".xml", ".bsl", "/Ext/Package.bin")) or templates.RESOURCE.fullmatch(v)
                ):
                    value[k] = scope + v
                elif k in ("paths", "ownPaths") and isinstance(v, list):
                    value[k] = [scope + s for s in v]
                elif isinstance(v, (list, dict)) and k != "objectSource":
                    # 主配置与扩展混合的字段树已逐项限定来源，不能再套一层项目路径。
                    qualify(v, scope)
    return value


def label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 160 or not value.isprintable():
        raise ValueError(tr("Укажите короткое название без переносов строк"))
    return value.strip()


def existing_kind(project):
    if project["owner"]:
        return "extension"
    try:
        if configuration_source(project["path"])[1]:
            return "extension"
    except (OSError, ValueError, ET.ParseError):
        # 离线的旧项目仍须显示在导航器中。
        pass
    return "configuration"


def context_candidates(projects, project):
    if project["kind"] not in ("extension", "external", EXTERNAL_FOLDER) or not project["owner"]:
        return []
    return [p for p in projects if p["kind"] == "extension" and p["id"] != project["id"]
            and p["owner"] == project["owner"]]


def normalize_contexts(projects):
    for project in projects:
        ids = project.pop("visibleExtensions", None)
        if isinstance(ids, list) and ids:
            selected = [p["id"] for p in context_candidates(projects, project) if p["id"] in ids]
            if selected:
                project["visibleExtensions"] = selected


class Workspace:
    def __init__(self, dump, index=None, analyzer_host=None):
        self.analyzer_host = analyzer_host
        self.index = index or profile() / "workspaces" / (root_key(dump.root) + ".json")
        self.home = self.index.parent.parent
        self.guard = threading.RLock()
        self.writer = threading.Lock()
        self.extension_query = None
        # Cancellations that came before their own request: a late request must not start 1C.
        self.cancelled_queries = deque(maxlen=8)
        self.dump_ticket = None
        self.mcp_import = None
        self.notify_import = None
        self.compare_progress = None
        self.git_transfer = None
        self.git_paths = {}
        self.git_folders = {}  # The Git folders of the projects whose history is open, see git_history.py.
        self.dumps = {}
        self.languages = {}
        self.file = self.index
        saved = open_registry(self.index, dump.root)
        if saved is not None:
            self.file, self.state = saved
            # 旧版工作区使用首个配置目录作为工作区标识。
            saved_root = self.state.get("workspacePath") or self.state["projects"][0]["path"]
            if Path(saved_root) != dump.root:
                raise ValueError(tr("Корень рабочей области изменён"))
            self.state["workspacePath"] = str(dump.root)
            for project in self.state["projects"]:
                project.pop("bslEngine", None)
                if "kind" not in project:
                    project["kind"] = existing_kind(project)
            # 旧版把先打开的扩展当成主配置，不能沿用指向该扩展的绑定。
            configurations = {p["id"] for p in self.state["projects"] if p["kind"] == "configuration"}
            for project in self.state["projects"]:
                if project["owner"] not in configurations:
                    project["owner"] = ""
        else:
            projects = []
            if (dump.root / "Configuration.xml").is_file():
                project = dict(id="main", path=str(dump.root), owner="", label=dump.root.name)
                project["kind"] = existing_kind(project)
                projects.append(project)
            self.state = dict(workspacePath=str(dump.root), projects=projects, apps=[], defaults={}, revision=0)
            if not projects and (dump.root / EXTERNAL_FOLDER_MARKER).is_file():
                self.attach_external_folder(projects, dump.root, dump.root.name, "")
        normalize_contexts(self.state["projects"])
        self.hash_threads, self.designer_password_in_args = workspace_options(self.home, dump.root, self.state["projects"])
        for project in self.state["projects"]:
            project.pop("hashThreads", None)
        self.runtime = prepare_private_dir(runtime(dump.root))
        self.analyzer = AnalyzerInstall(self.runtime, analyzer_host is not None)
        checked(self.runtime / "tmp").mkdir(exist_ok=True)
        if self.file == self.index:
            prepare_private_dir(local_dir(dump.root))
            self.file = initialize_registry(self.index, dump.root, self.state)
        prepare_source(dump.root, self)
        if not checked(self.file.with_name("language.json")).exists():
            # A profile snapshot can outlive the entire local settings folder.
            previous = saved is not None and self.file.parent.is_dir()
            ide_settings.save_language(self, "ru" if previous else "system", "")
        self.prepare_projects(self.state["projects"])
        if not self.file.exists():
            write_json(self.file, self.state)
        publish_registry(self.index, dump.root, self.file, self.state)
        self.migrate_connection(dump.root)
        if any(p["id"] == "main" and p["kind"] != EXTERNAL_FOLDER and Path(p["path"]) == dump.root
               for p in self.state["projects"]):
            self.dumps["main"] = dump
        with using(ide_settings.request_language(self, os.environ.get("ONEC_SYSTEM_LANGUAGE", "ru"))):
            self.events = EventLog(dump.root)
        self.main_connection = WorkspaceConnection(self.events, self.connection_extension_paths)
        self.platform = Platform(self.guard, self.events,
                                 on_debug_stop=analyzer_host.debug_stopped if analyzer_host else None,
                                 before_update=self.stop_debug_clients, on_finish=self.bases_changed)
        self.parallel = []
        self.external_builds = {}
        self.point_log = []  # Changes of breakpoints by windows and agents, see breakpoints.py.
        self.points = None  # The present breakpoints, None before the first reading.
        self.agent_points = {}  # The points that an agent has set, as it knows them.
        self.sources = None
        self.base_status = None
        self.snapshots = SnapshotCleanup(self)
        with using(ide_settings.request_language(self, os.environ.get("ONEC_SYSTEM_LANGUAGE", "ru"))):
            self.removals = SourceRemovals(self)

    def platforms(self):
        return [self.platform, *self.parallel]

    def busy(self, project=None):
        with self.guard:
            return any(p.busy() and (project is None or project in p.updating) for p in self.platforms())

    def progress(self, preferred=None):
        with self.guard:
            jobs = [p.chain() for p in self.platforms() if p.progress["state"] != "idle"]
            current = preferred.progress if preferred else next(
                (job for job in reversed(jobs) if job["state"] in ("running", "question", "review")),
                jobs[-1] if jobs else self.platform.progress,
            )
            if self.sources:
                cache = self.sources.cache_progress()
                if cache:
                    jobs.append(cache)
            # BSL 任务只供进度面板展示，不参与数据库互斥、调试和合并调度。
            bsl = []
            if self.analyzer.activity and self.analyzer.activity.snapshot:
                bsl.append(self.analyzer.activity.snapshot)
            for project in self.state["projects"]:
                server = self.languages.get(self.dumps.get(project["id"]))
                if server and (scan := server.problems.process(project)):
                    bsl.append(scan)
                if not server or not server.activity or not server.activity.snapshot:
                    continue
                bsl.append(dict(server.activity.snapshot, chainId="bsl-start-" + project["id"],
                                operation=project["label"], bslProject=project["id"],
                                missing=server.state == "missing" and self.analyzer.available()))
            builds = {key: dict(buildId=item["buildId"], state=item["state"])
                      for key, item in self.external_builds.items()}
            return dict(current, chains=jobs, bslProcesses=bsl, externalBuilds=builds,
                        removals=self.removals.progress(),
                        selectedChain=preferred.chain_id if preferred else None)

    def start_sync(self, app, projects, body):
        # 以真实连接地址互斥，同一项目可以向不同的库并行发送。
        address = database_address(app["base"])
        update = Update(self, app, projects, body)
        debug = self.platform.debug_session
        if debug and database_address(debug.base) == address:
            update.debug_client = debug
        targets = {p["id"] for p in update.projects.values()}
        owner = None
        concurrent = False
        for worker in self.platforms():
            other = worker.sync_app and worker.sync_app["base"]
            same = other and (database_address(other) == address or (
                server_database.autonomous(other) and server_database.autonomous(update.base)
                and server_database.endpoint(other) == server_database.endpoint(update.base)))
            if same:
                owner = worker
            if not worker.busy() and not worker.progress.get("review"):
                continue
            if not worker.sync_app or worker.progress.get("build"):
                raise ValueError(tr("Дождитесь завершения команды платформы"))
            if same:
                if worker.busy() or self.parallel or body.get("verifyReview"):
                    raise ValueError(tr("Для этой базы уже выполняется операция"))
                continue
            if worker.merging and targets & worker.updating:
                raise ValueError(tr("Дождитесь завершения записи файлов проекта"))
            concurrent = True
        if not concurrent:
            if owner and owner is not self.platform:
                owner.discard_review()
            self.parallel.clear()
            worker = self.platform
        else:
            worker = owner or Platform(self.guard, self.events, versions=self.platform.versions,
                                       before_update=self.stop_debug_clients, on_finish=self.bases_changed)
        worker.discard_review()
        kept = self.kept_base(app)
        if kept and session_identity(kept) == session_identity(update.base):
            if self.connection_used(kept):
                if server_database.held(kept):
                    raise server_database.work_error("ibsrv", tr("Постоянное соединение занято другой базой. Завершите её операцию или отладку."))
                self.events.add("warning", tr("1С"), tr("{value} · Постоянное соединение занято другой базой. Используется пакетный режим.", {
                    'value': kept["name"]}))
            else:
                update.connection, worker.agent_base = self.main_connection, kept
        if update.connection:
            if update.base["kind"] == "server":
                update.body = dict(update.body, verifyReview=True)
        else:
            self.release_connection(update.base)
        worker.start(app, projects, body, update)
        if worker is not self.platform and worker not in self.parallel:
            self.parallel.append(worker)
        return self.progress(worker)

    def stop_operation(self, token):
        for worker in self.platforms():
            if worker.active and worker.active.token == token:
                worker.stop_operation(token)
                return self.progress()
        for server in self.languages.values():
            if server.cancel_start(token) or token and server.problems.stop(token):
                return self.progress()
        if self.sources and self.sources.stop_cache(token):
            return self.progress()
        raise ValueError(tr("Операция уже завершена или сменилась"))

    @workspace_method
    def start_guard(self):
        projects = [p for p in self.state["projects"] if p["kind"] != EXTERNAL_FOLDER]
        self.sources = SourceGuard(projects, self.runtime / "sync", self.events, workspace=self,
                                   threads=self.hash_threads, on_hashes=self.bases_changed)
        if not self.base_status:
            self.base_status = BaseStatus(self)

    def bases_changed(self, project=None, updated=True):
        if self.base_status:
            self.base_status.changed(project, updated)

    def resolve(self, address):
        scope = ""
        if not isinstance(address, str):
            raise ValueError(tr("Неверный путь"))
        if address.startswith("@"):
            key, slash, address = address[1:].partition("/")
            if not slash or not re.fullmatch("[a-f0-9]{32}", key):
                raise ValueError(tr("Неизвестный проект"))
            scope = prefix(key)
        else:
            key = "main"
        if (
            not address
            or address.startswith("@")
            or Path(address).is_absolute()
            or ".." in Path(address).parts
        ):
            raise ValueError(tr("Недопустимый адрес файла"))
        with self.guard:
            project = self.require(self.state["projects"], key)
            if project["kind"] == EXTERNAL_FOLDER:
                raise ValueError(tr("Выберите обработку или отчёт внутри папки"))
            if project.get("externalFolder"):
                parent = self.require(self.state["projects"], project["externalFolder"])
                external_member(Path(parent["path"]), Path(project["path"]))
            if key not in self.dumps:
                external = project["kind"] == "external"
                root = external_source(project["path"]) if external else configuration_source(project["path"])[0]
                if str(root) != project["path"]:
                    raise ValueError(tr("Изменился путь проекта"))
                self.dumps[key] = Dump(root.parent, external=root.name) if external else Dump(root)
            if project["kind"] in ("extension", "external"):
                dump = self.dumps[key]
                owner = next((p for p in self.state["projects"] if p["id"] == project["owner"]
                              and p["kind"] == "configuration"), None)
                base_prefix = prefix(owner["id"]) if owner else ""
                try:
                    base = self.resolve(base_prefix + "Configuration.xml")[0] if owner else None
                except (ValueError, OSError, ET.ParseError):
                    base = None
                if dump.external:
                    dump.sheet_configuration = base
                else:
                    dump.project_prefix = scope
                    dump.base_prefix = base_prefix
                    dump.base_configuration = owner["path"] if owner else None
                    dump.base_dump = base
            # Reuse the order recorded by the background source inventory.
            index = self.sources.projects.get(key) if self.sources else None
            self.dumps[key].module_index = index.modules if index and index.root == self.dumps[key].root else None
            return self.dumps[key], address, scope

    def nested(self, dump):
        """Folders of other connected projects inside this one: for MCP their modules belong only to them."""
        roots = (Path(p["path"]).with_suffix("") if p["kind"] == "external" else Path(p["path"])
                 for p in self.state["projects"])
        return {str(root) for root in roots if root != dump.source_root and root.is_relative_to(dump.source_root)}

    def check_removal(self, dump, rel):
        folder = dump.root / rel.removesuffix(".xml")
        if any(Path(root).is_relative_to(folder) for root in self.nested(dump)):
            raise ValueError(tr("Удалить объект нельзя: в его каталоге находится другой проект рабочей области. "
                             "Сначала перенесите этот проект в другую папку."))

    def check_kind(self, key):
        """A folder can be connected as the wrong kind. Its metadata must not be changed by the rules of that kind."""
        project = self.require(self.state["projects"], key)
        extension = project["kind"] == "extension"
        if project["kind"] != "external" and configuration_source(project["path"])[1] != extension:
            kinds = (tr("конфигурация"), tr("расширение"))
            raise ValueError(tr("Проект \"{value}\" подключён как {value2}, а в его папке {value3}. Отключите проект и подключите его с верным видом.", {
                'value': format(project["label"]), 'value2': format(kinds[extension]), 'value3': format(kinds[not extension])}))

    def default_application(self, owner, state=None):
        state = state or self.state
        default = state["defaults"].get(owner)
        if owner and default:
            for app in state["apps"]:
                if app["id"] == default and app["owner"] == owner:
                    return app

    def default_base(self, owner):
        app = self.default_application(owner)
        return app["base"] if app else None

    def external_build_application(self, project):
        selected = project.get("buildApplicationId")
        if selected:
            return next((app for app in self.state["apps"]
                         if app["id"] == selected and app["owner"] == project["owner"]), None)
        return self.default_application(project["owner"])

    def main_application(self, state=None):
        state = state or self.state
        configurations = [p for p in state["projects"] if p["kind"] == "configuration"]
        if not configurations:
            return None
        primary = next((p for p in configurations if p["id"] == "main"), configurations[0])
        return self.default_application(primary["id"], state)

    def migrate_connection(self, root):
        # Прежняя настройка области остаётся для старых версий IDE, отметка в реестре исключает повторный перенос.
        if self.state.get("connectionMigrated") or not keep_main_connection(self.home, root):
            return
        state = deepcopy(self.state)
        state["connectionMigrated"] = True
        if app := self.main_application(state):
            app["base"]["keepConnection"] = True
        save_registry(self.index, self.file, state, self.state)
        self.state = state

    @staticmethod
    def kept_base(app):
        if app and app["base"].get("keepConnection"):
            try:
                return command_connection(app["base"], {"command": "update"})
            except ValueError:
                # Реестр мог прийти из другой ОС. Причину покажет команда, открытию области она не мешает.
                return None

    def main_base(self, state=None):
        return self.kept_base(self.main_application(state))

    def kept_application(self, base, state=None):
        for app in (state or self.state)["apps"]:
            kept = self.kept_base(app)
            if kept and session_identity(kept) == session_identity(base):
                return app

    def connection_used(self, base):
        """The only session serves an update, an open comparison or a debugger of another base."""
        debug = self.platform.debug_session
        bases = [p.agent_base for p in self.platforms() if p.agent_base and (p.busy() or p.review)]
        if debug and debug.agent and debug.active():
            bases.append(debug.agent.base)
        return any(database_address(used) != database_address(base) for used in bases)

    def connection_extension_paths(self, base):
        app = self.kept_application(base)
        if app:
            selected = set(app["updates"])
            for project in self.state["projects"]:
                if (project["kind"] == "extension" and project["owner"] == app["owner"]
                        and project["id"] in selected):
                    yield Path(project["path"])

    @workspace_method
    def start_main_connection(self):
        if not (base := self.main_base()):
            return

        def current():
            main = self.main_base()
            if not main or session_identity(main) != session_identity(base):
                return False
            if self.connection_used(base):
                self.events.add("info", tr("1С"), tr("{value} · Постоянное соединение занято другой базой. Оно откроется при следующем обновлении или сравнении.", {
                    'value': base["name"]}))
                return False
            return True

        def warm():
            try:
                self.main_connection.ensure(self.platform.platform_folder(base), base, current=current)
            except (OSError, ValueError) as exc:
                self.events.add("warning", tr("1С"), tr("Не удалось открыть соединение с основной базой"), str(exc))

        threading.Thread(target=in_workspace(localized(warm)), name="main-infobase-connection", daemon=True).start()

    def release_connection(self, base):
        held = self.main_connection.base
        if held and (database_address(held) == database_address(base) or (
                server_database.autonomous(held) and server_database.endpoint(held) == server_database.endpoint(base))):
            debug = self.platform.debug_session
            if server_database.autonomous(held) and debug and debug.agent and debug.active():
                raise server_database.work_error("ibsrv", tr("Сначала отключите активный отладчик"))
            self.main_connection.pause()

    def debug_execution(self, base):
        if server_database.held(base):
            if self.connection_used(base):
                raise server_database.work_error("ibsrv", tr("Постоянное соединение занято другой базой. Завершите её операцию или отладку."))
            selected = command_connection(base, {"command": "update"})
            session = self.main_connection.ensure(self.platform.platform_folder(selected), selected)
            if not session:
                raise server_database.hold_error()
            return execution_for(selected, session)
        held = self.main_connection.base
        session = None
        if held and database_address(held) == database_address(base):
            session = self.main_connection.connected(held)
        return execution_for(base, session)

    def stop_debug_clients(self, base, activity, by_agent=False):
        debug = self.platform.debug_session
        if not by_agent and debug and database_address(debug.base) == database_address(base):
            debug.terminate_for_update(activity)
        execution = current_execution(base)
        if execution.ibsrv:
            execution.session.terminate_debug_clients(activity, finished_only=by_agent)

    @workspace_method
    def build_external(self, key):
        project = self.require(self.state["projects"], key)
        if project["kind"] != "external":
            return
        group_id = project.get("externalFolder")
        group = self.require(self.state["projects"], group_id) if group_id else None
        app = self.external_build_application(group or project)
        base = app["base"] if app else None
        options = {}
        if group:
            options.update(root=Path(group["path"]), version=group["version"],
                           bound=bool(group["owner"] or group.get("buildApplicationId")))
        if base or options:
            address = database_address(base) if base else None
            worker = next((p for p in self.platforms() if address and p.sync_app and
                           database_address(p.sync_app["base"]) == address), self.platform)
            if not self.busy() and not any(p.review for p in self.platforms()):
                self.parallel.clear()
                worker = self.platform
            elif worker.review and not worker.busy():
                # Keep an open comparison and its decision token intact while saving an external report.
                worker = next((p for p in self.parallel if not p.sync_app and not p.review), None)
                if not worker:
                    worker = Platform(self.guard, self.events, versions=self.platform.versions,
                                      on_finish=self.bases_changed)
                    self.parallel.append(worker)
            previous = self.external_builds.get(key, {})
            current = dict(buildId=uuid4().hex, state="queued", lastSuccessfulPath=previous.get("lastSuccessfulPath"))
            self.external_builds[key] = current

            def report(state, message="", output=None):
                # 新保存覆盖待构建项时，旧任务不能覆盖这个对象的新状态。
                if self.external_builds.get(key) is current:
                    current.update(state=state, message=message)
                    if output is not None:
                        current.update(outputPath=str(output), lastSuccessfulPath=str(output))
                        session = self.platform.debug_session
                        if session and not session.done.is_set():
                            session.rebuilt.put(key)

            worker.enqueue_build(Path(project["path"]), base, report=report, **options)
            return self.progress()

    def debug_member(self, key, app):
        project = self.require(self.state["projects"], key)
        folder = project.get("externalFolder")
        group = self.require(self.state["projects"], folder) if folder else project
        if (project["kind"] != "external" or project.get("owner") != app["owner"]
                or self.external_build_application(group) != app):
            raise ValueError(tr("Проверьте приложение сборки внешнего объекта."))
        return project, group

    def debug_binary(self, body, app):
        from debug_external import binary

        key = body["externalProject"]
        project, group = self.debug_member(key, app)
        request = self.external_builds.get(key, {})
        root = Path(group["path"]) if group is not project else None
        output = binary(Path(project["path"]), root)
        if (request.get("state") != "done" or request.get("buildId") != body.get("buildId")
                or request.get("outputPath") != str(output) or not output.is_file()):
            raise ValueError(tr("Сборка изменилась. Повторите запуск отладки."))
        return output

    def external_build_status(self, key):
        with self.guard:
            project = self.require(self.state["projects"], key)
            if project["kind"] != "external":
                raise ValueError("Выберите внешний отчёт или обработку из list_projects")
            result = dict(self.external_builds.get(key, {"state": "idle"}))
            if "message" in result:
                result["message"] = render(result["message"])
            return result

    def retry_analyzer(self, download, stream=None, size=0):
        # 下载不能占用工作区写锁。只淘汰失败的会话，保留其他项目的索引和草稿。
        if download:
            try:
                self.analyzer.install(stream, size)
            except (OSError, ValueError) as exc:
                self.events.add("error", "BSL", str(exc))
                return dict(error=str(exc))
            self.events.add("info", "BSL", tr("Официальный файл BSL Analyzer установлен и проверен"))
        with self.guard:
            for source, server in list(self.languages.items()):
                if server.state in ("failed", "missing", "cancelled"):
                    self.languages.pop(source).close()
        return dict(retry=True)

    def language(self, dump, *, refresh=False):
        with self.guard:
            previous = self.languages.get(dump)
            if previous and (refresh or previous.base_dump is not LanguageServer.configuration_dump(dump)):
                self.languages.pop(dump).close()
            if dump not in self.languages:
                project = next((p for p in self.state["projects"] if self.dumps.get(p["id"]) is dump), None)
                if not project:
                    raise ValueError(tr("Проект больше недоступен"))
                dependencies = []
                for target in project.get("visibleExtensions", []):
                    try:
                        other = self.resolve(prefix(target) + "Configuration.xml")[0]
                        if (other.root.resolve() == other.root and configuration_descriptor(other.root)[1]
                                and other.base_dump):
                            dependencies.append(other)
                    except (OSError, ValueError, ET.ParseError):
                        # An offline dependency must not prevent analysis of the remaining roots.
                        continue
                owner = next((p for p in self.state["projects"] if p["id"] == project["owner"]), {})
                prefs = bsl_settings.read(self) | bsl_settings.read(self, project)
                self.languages[dump] = LanguageServer(dump, self.analyzer_host, tuple(dependencies),
                                                       rules=bsl_settings.overrides(prefs, project),
                                                       severity=bsl_settings.profile(prefs).get("severity"),
                                                       install=self.analyzer, events=self.events,
                                                       configuration=project["kind"] == "configuration",
                                                       nested=self.nested(dump),
                                                       platform_version=project.get("version") or owner.get("version", ""))
            return self.languages[dump]

    def release_indexer(self, dump):
        # 扩展的索引也会持有主配置的文件句柄。只关闭实际使用这份配置的服务。
        with self.guard:
            for source, server in list(self.languages.items()):
                if source is dump or server.base_dump is dump or dump in server.dependencies:
                    self.languages.pop(source).close()

    def close(self):
        with self.guard:
            if self.extension_query:
                self.extension_query[1].stop()
        if self.base_status:
            self.base_status.close()
        if self.sources:
            self.sources.close()
        for server in self.languages.values():
            server.close()
        for worker in self.platforms():
            worker.close()
        self.removals.close()
        self.snapshots.close()
        self.main_connection.close()
        self.events.close()

    @staticmethod
    def require(rows, key):
        for r in rows:
            if r["id"] == key:
                return r
        raise ValueError(tr("Проект или приложение больше недоступны"))

    def view(self):
        with self.guard:
            data = deepcopy(self.state)
        for app in data["apps"]:
            base = app["base"]
            for login in (base, base.get("database", {})):
                if login.pop("protectedPassword", None):
                    login["hasPassword"] = True
        roots = {}
        bsl_defaults = bsl_settings.read(self)
        for p in data["projects"]:
            if p["kind"] != EXTERNAL_FOLDER:
                preferences = bsl_defaults | bsl_settings.read(self, p)
                if bsl_settings.disabled(preferences):
                    p["bslChecksDisabled"] = True
                formatting = preferences.get("formatting")
                if formatting:
                    p["bslFormatting"] = formatting
            p["prefix"] = prefix(p["id"])
            folder = project_folder(p)
            try:
                if folder not in roots:
                    roots[folder] = repository_paths(folder)
                p["gitRoot"] = str(roots[folder][0] or "")
            except (OSError, ValueError):
                p["gitRoot"] = ""
            p["entry"] = ("" if p["kind"] == EXTERNAL_FOLDER else
                          Path(p["path"]).name if p["kind"] == "external" else "Configuration.xml")
        with self.guard:
            if self.state["revision"] == data["revision"]:
                self.git_paths = roots
        bindings = {}
        for app in data["apps"]:
            bindings.setdefault(database_address(app["base"]), []).append(app["id"])
        bases = [dict(base, listedId=listed_id(base),
                      applicationIds=bindings.get(database_address(base), []) if bindings else [])
                 for base in connections()]
        workspace = Path(data["workspacePath"])
        extension_parent = str(workspace)
        if any(p["kind"] == "configuration" and Path(p["path"]) == workspace for p in data["projects"]):
            # 直接打开配置目录时，从其父目录创建扩展，避免写入配置源码树。
            parent = workspace.parent
            extension_parent = "" if any(parent.is_relative_to(Path(p["path"])) for p in data["projects"]) else str(parent)
        return dict(**data, bases=bases, versions=list(self.platform.versions),
                    windowsAuthSupported=os.name == "nt", extensionParentPath=extension_parent)

    def command_app(self, body):
        key = body["id"]
        if isinstance(key, str) and key.startswith("listed:"):
            if body["op"] == "run" and body["command"] not in (
                "launch", "designer", "cf", "backup", "restore", "check", "checkModules", "integrity",
            ):
                raise ValueError(tr("Сначала привяжите базу к конфигурации"))
            for base in connections():
                if listed_id(base) == key:
                    return dict(id=key, base=base)
            raise ValueError(tr("Список баз изменился. Обновите его и повторите команду."))
        app = self.require(self.state["apps"], key)
        if self.require(self.state["projects"], app["owner"])["kind"] != "configuration":
            raise ValueError(tr("Выберите основную конфигурацию"))
        return app

    def requested_base(self, row):
        base = connection(row)
        server_database.configure(base, row, lambda key: self.require(self.state["apps"], key)["base"])
        if base.get("windowsAuth"):
            return base
        if row.get("password"):
            ibcmd_auth.set_password(base, row["password"])
        elif row.get("passwordFrom"):
            saved = self.require(self.state["apps"], row["passwordFrom"])["base"]
            if not saved.get("protectedPassword") or any(
                saved.get(key) != base.get(key) for key in ("kind", "folder", "server", "ref", "user")
            ):
                raise ValueError(tr("Подключение изменилось. Введите пароль 1С заново."))
            base["protectedPassword"] = saved["protectedPassword"]
        return base

    def prepare_projects(self, projects):
        projects = list(projects)
        roots = {Path(p["path"]).parent if p["kind"] == "external" else Path(p["path"]) for p in projects}
        for root in roots - {Path(self.state["workspacePath"])}:
            if root.is_dir():
                prepare_source(root, self, projects)

    def select_new_extensions(self, state):
        # 只为新增的扩展或应用设置默认勾选，避免保存时恢复用户已取消的选择。
        previous_apps = {app["id"] for app in self.state["apps"]}
        previous_projects = {p["id"] for p in self.state["projects"]}
        for app in state["apps"]:
            new_app = app["id"] not in previous_apps
            app["updates"].extend(
                p["id"] for p in state["projects"]
                if p["kind"] == "extension" and p["owner"] == app["owner"]
                and (new_app or p["id"] not in previous_projects)
            )

    def check_debugged_base(self, state):
        held, debug = self.main_connection.base, self.platform.debug_session
        if held and debug and debug.agent and debug.active() and not self.kept_application(held, state):
            raise ValueError(tr("Отладка использует постоянное соединение с базой. Завершите отладку и повторите."))

    def update_connection(self, previous):
        """Keep the session until its base changes or another main base asks for it."""
        # Сеанс читать после смены состояния: он мог открыться во время сохранения.
        current, held = self.main_base(), self.main_connection.base
        lost = held and not self.kept_application(held)
        if lost:
            self.main_connection.pause()
        if lost or current and not any(base and session_identity(base) == session_identity(current)
                                       for base in (previous, held)):
            # Сравнение устарело после сохранения и не должно занимать соединение.
            self.platform.discard_review()
            activity = current_activity()
            if not (activity and activity.importing):
                self.start_main_connection()

    def save(self, state, *, on_commit=None):
        self.check_debugged_base(state)
        normalize_contexts(state["projects"])
        self.select_new_extensions(state)
        existing = {p["path"] for p in self.state["projects"]}
        self.prepare_projects(p for p in state["projects"] if p["path"] not in existing)
        state["revision"] += 1
        with ibcmd_auth.saving_passwords(state, self.state):
            save_registry(self.index, self.file, state, self.state)
        def watched(projects):
            return [(p["id"], p["path"]) for p in projects]

        previous, previous_base = self.state["projects"], self.main_base()
        removed = {row["id"] for row in previous + self.state["apps"]} - {
            row["id"] for row in state["projects"] + state["apps"]}
        self.state = state
        if on_commit:
            on_commit()
        if removed:
            self.snapshots.start()
        current = {p["id"]: p for p in state["projects"]}
        for project in previous:
            key = project["id"]
            if key not in current or key not in self.dumps:
                continue
            if current[key]["owner"] != project["owner"]:
                self.release_indexer(self.dumps[key])
            elif current[key].get("visibleExtensions") != project.get("visibleExtensions"):
                server = self.languages.pop(self.dumps[key], None)
                if server:
                    server.close()
        if self.sources and watched(previous) != watched(state["projects"]):
            self.sources.close()
            self.start_guard()
        self.bases_changed()
        self.update_connection(previous_base)

    def project_source(self, path, kind, projects, project_label, owner, version=""):
        if external_bin(path) or external_bin(path.resolve()):
            raise ValueError(tr("Каталог bin содержит готовые файлы сборки"))
        if kind != "external":
            root, is_extension = configuration_source(path)
            if is_extension and kind != "extension":
                raise ValueError(tr("В этой папке расширение. Выберите вид «Расширение»."))
            return root, None
        if path.suffix.lower() not in EXTERNAL_FORMATS.values() or path.is_dir():
            file = external_source(path)
            if any((p / EXTERNAL_FOLDER_MARKER).is_file() for p in file.parents):
                raise ValueError(tr("Подключите папку внешних объектов целиком"))
            return file, None
        if not path.is_absolute() or not path.is_file():
            raise ValueError(tr("Укажите полный путь к файлу .epf или .erf"))
        source = path.resolve()
        if any(x.get("source") and Path(x["source"]) == source for x in projects):
            raise ValueError(tr("Этот файл уже импортирован"))
        label(project_label or source.stem)
        base = self.default_base(owner)
        output = self.platform.import_processor(
            source, Path(self.state["workspacePath"]) / "processors", version or (base.get("version", "") if base else "")
        )
        return external_source(output), source

    def discover(self, body):
        with self.guard:
            registered = {Path(p[k]) for p in self.state["projects"] for k in ("path", "source") if k in p}
            revision = self.state["revision"]
        return dict(**discover(body, registered), revision=revision)

    def attach(self, projects, root, kind):
        if any(Path(x["path"]) == root for x in projects):
            raise ValueError(tr("Этот проект уже есть в навигаторе"))
        # Never reuse an unqualified address for a different project's pins or pending requests.
        first = not projects and not self.state.get("mainRemoved")
        item = dict(id="main" if first else uuid4().hex, path=str(root), kind=kind)
        projects.append(item)
        return item

    def attach_external_folder(self, projects, root, title, owner):
        settings = external_folder(root)
        group = self.attach(projects, root, EXTERNAL_FOLDER)
        group.update(label=title, owner=owner, version=settings["version"])
        for path, item in external_members(root):
            self.attach_external_member(projects, group, path, item)
        return group

    @staticmethod
    def check_external_member_name(projects, group, name):
        key = name.casefold()
        if any(p.get("externalFolder") == group["id"] and Path(p["path"]).stem.casefold() == key
               for p in projects):
            raise ValueError(tr("Объект «{name}» уже подключён в этой папке", {"name": name}))

    def attach_external_member(self, projects, group, path, item, original=None):
        self.check_external_member_name(projects, group, path.stem)
        member = self.attach(projects, path, "external")
        member.update(label=label(item["name"]), owner=group["owner"], version=group["version"],
                      externalFolder=group["id"], sourceUuid=item["uuid"])
        if group.get("visibleExtensions"):
            member["visibleExtensions"] = list(group["visibleExtensions"])
        if original:
            member["source"] = str(original)
        return member

    def add_external_member(self, projects, body):
        group = self.require(projects, body["id"])
        if group["kind"] != EXTERNAL_FOLDER:
            raise ValueError(tr("Выберите общую папку внешних объектов"))
        root = checked(Path(group["path"]))
        external_folder(root)
        base = self.default_base(group["owner"])
        version = base["version"] if base else group["version"]
        original = None
        if body["op"] == "newExternalMember":
            if body["kind"] not in EXTERNAL:
                raise ValueError(tr("Выберите обработку или отчёт"))
            name = validate_name(body["name"])
            target = external_destination(root, name)
            # 已登记的目录可能暂时不可用，必须在发布 XML 之前拒绝重复名称。
            self.check_external_member_name(projects, group, name)
            item = new_project(self.platform, dict(body, version=version, synonym="", comment=""), target,
                               external_member=True)
            file = target / (target.name + ".xml")
        else:
            source = Path(body["path"])
            if source.is_relative_to(root) and source.suffix.lower() == ".xml":
                file = external_member(root, source)
                if file.with_suffix("").exists() and not file.with_suffix("").is_dir():
                    raise ValueError(tr("Ожидается каталог исходников объекта"))
                for _ in external_tree(file.with_suffix("")):
                    pass
            else:
                if source.suffix.lower() in EXTERNAL_FORMATS.values():
                    original = checked(source)
                    if any(p.get("source") == str(original) and p.get("externalFolder") == group["id"] for p in projects):
                        raise ValueError(tr("Этот файл уже импортирован в папку"))
                file = import_external_member(self.platform, root, source, version)
            item = identify(root, file)
        self.attach_external_member(projects, group, file, item, original)

    def import_projects(self, projects, body):
        root = directory(body["root"])
        items = body["items"]
        if not isinstance(items, list) or not items:
            raise ValueError(tr("Выберите хотя бы один проект"))
        owners = {p["id"]: p["id"] for p in projects if p["kind"] == "configuration"}
        version = body.get("version", "")
        if version:
            self.platform.version_folder(version)
        # Resolve the tentative paths only inside this batch. Persist stable workspace IDs.
        for row in sorted(items, key=lambda r: r["kind"] != "configuration"):
            path, source = selected_source(root, row)
            kind, owner = source["kind"], row.get("owner", "")
            if owner and (kind == "configuration" or owner not in owners):
                raise ValueError(tr("Выберите подключаемую или уже подключённую конфигурацию"))
            title = label(row.get("label", source["name"]))
            if kind == EXTERNAL_FOLDER:
                self.attach_external_folder(projects, path, title, owners.get(owner, ""))
                continue
            original = None
            if source.get("binary"):
                path, original = self.project_source(path, kind, projects, title, owners.get(owner), version)
            project = self.attach(projects, path, kind)
            project.update(label=title, owner=owners.get(owner, ""))
            if original:
                project["source"] = str(original)
            if version:
                project["version"] = version
            if source["uuid"]:
                project["sourceUuid"] = source["uuid"]
            if kind == "configuration":
                owners["new:" + source["relative"]] = project["id"]

    def initialize_git(self, project, body):
        commit = body.get("initialCommit") is True
        if not body.get("initGit", commit or ide_settings.stored(self, "initGit") is True):
            return {}
        try:
            return dict(git=initialize_project(project, commit))
        except (ValueError, OSError) as exc:
            # 注册已经完成，不能让调用者误以为应重新创建项目。
            self.events.add("warning", "Git", project["label"], str(exc))
            return dict(git=dict(error=str(exc)))

    def import_infobase(self, body, writer):
        if body.get("action") == "status":
            return self.infobase_import_status(body.get("operationId"))
        if body.get("action") != "start":
            raise ValueError("Неизвестное действие импорта ИБ")
        name = label(body.get("projectName"))
        version = body.get("version")
        if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+){3}", version):
            raise ValueError("Укажите полную версию установленной платформы 1С")
        base = connection(dict(kind="file", name=label(body.get("applicationName", name)),
                               folder=body.get("folder"), version=version))
        folder = Path(base["folder"])
        if folder.anchor.startswith(("//", "\\\\")):
            raise ValueError("Укажите локальный каталог файловой базы")
        folder = folder.resolve()
        if folder.anchor.startswith(("//", "\\\\")):
            raise ValueError("Укажите локальный каталог файловой базы")
        checked(folder / "1Cv8.1CD")
        base["folder"] = str(folder)
        with self.guard:
            root, revision = self.state["workspacePath"], self.state["revision"]
        if Path(root).is_relative_to(folder):
            raise ValueError("Рабочая область не должна находиться внутри каталога ИБ")
        return self.change(dict(op="databaseImport", revision=revision, path=root, label=name, base=base,
                                extensions=[], importConfiguration=True, bind=True), writer=writer,
                           import_ticket={"options": body})

    def infobase_import_status(self, operation_id):
        with self.guard:
            ticket = self.mcp_import
            if not ticket or ticket["operationId"] != operation_id:
                raise ValueError("Импорт ИБ не найден или устарел. Проверьте list_projects.")
            job = ticket.get("outcome", self.platform.progress)
            process = job.get("process", {})
            result = dict(operationId=operation_id, state=job["state"], message=job["message"],
                          done=process.get("done", 0), total=process.get("total", 0), **timings(process))
            if job["state"] == "done":
                result.update(ticket["imported"])
            return result

    def setup(self, state, body, *, import_ticket=None):
        projects = state["projects"]
        if body["op"] == "newProject":
            title = label(body["label"])
            target = destination(body.get("path", state["workspacePath"]), title)
            owner = body.get("owner", "")
            compatibility = None
            if owner:
                parent = self.require(projects, owner)
                if body["kind"] == "configuration" or parent["kind"] != "configuration":
                    raise ValueError(tr("Выберите базовую конфигурацию"))
                if body["kind"] == "extension":
                    # 所有者的扩展兼容级别可能与配置本身不同，只继承已保存的配置兼容级别。
                    cfg, extension = configuration_descriptor(directory(parent["path"]))
                    compatibility = cfg.findtext("Properties/CompatibilityMode", "").strip()
                    if extension or not compatibility:
                        raise ValueError(tr("Не найден режим совместимости базовой конфигурации"))
            if body["kind"] == "extension":
                name = validate_name(body["name"])
                if is_service_path(target) or external_bin(target):
                    raise ValueError(tr("Выберите расположение вне служебных каталогов IDE"))
                for project in projects:
                    if project["label"].strip().casefold() == title.casefold():
                        raise ValueError(tr("Проект с именем «{title}» уже есть в рабочей области", {"title": title}))
                    root = Path(project["path"])
                    if target.is_relative_to(root):
                        raise ValueError(tr("Выберите расположение вне исходников подключённых проектов"))
                    if project["kind"] == "extension" and project["owner"] == owner:
                        try:
                            cfg, _ = configuration_descriptor(root)
                        except (OSError, ValueError, ET.ParseError):
                            continue  # У отключённой выгрузки доступно только имя проекта.
                        if cfg.findtext("Properties/Name").casefold() == name.casefold():
                            raise ValueError(tr("Расширение с именем «{name}» уже подключено к этой конфигурации", {"name": name}))
            if body["kind"] == EXTERNAL_FOLDER:
                application_id = None
                if "applicationId" in body:
                    application_id = body["applicationId"]
                    app = next((app for app in state["apps"] if app["owner"] == owner
                                and app["id"] == application_id), None)
                    if not app:
                        raise ValueError(tr("Выберите applicationId приложения этой конфигурации из list_projects"))
                    version = build_number(self.platform.version_folder(app["base"]["version"]))
                else:
                    version = body["version"]
                    if not version:
                        raise ValueError(tr("Выберите установленную платформу 1С"))
                    self.platform.version_folder(version)

                def register(commit):
                    group = self.attach_external_folder(projects, target, title, owner)
                    if application_id:
                        group["buildApplicationId"] = application_id
                    self.save(state, on_commit=commit)

                create_external_folder(target, version, register=register)
                return
            def attach_new(source):
                self.import_projects(projects, dict(root=target, items=[dict(source, label=title, owner=owner)],
                                                   version=body["version"]))

            if body["kind"] == "extension":
                def register(source, commit):
                    attach_new(source)
                    self.save(state, on_commit=commit)

                new_project(self.platform, body, target, compatibility=compatibility, register=register,
                            base=Dump(parent["path"]) if owner else None)
            else:
                attach_new(new_project(self.platform, body, target))
            return

        if body.get("id") or body.get("confirm"):
            raise ValueError(tr("Импорт из базы создаёт только новые проекты"))
        main = body.get("importConfiguration", True)
        if not isinstance(main, bool):
            raise ValueError(tr("Укажите, нужно ли импортировать основную конфигурацию"))
        if not main and not body["extensions"]:
            raise ValueError(tr("Выберите основную конфигурацию или хотя бы одно расширение"))
        if not main and body.get("bind"):
            raise ValueError(tr("Привязать базу можно только к основной конфигурации"))

        # 先检查整批项目名，再检查目录，避免后面的冲突导致前面的项目已开始导出。
        existing = {p["label"].strip().casefold() for p in projects}
        selected = set()

        def project_label(value):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(tr("Укажите имя проекта"))
            title = label(value)
            key = title.casefold()
            if key in existing:
                raise ValueError(tr("Невозможно создать новый проект «{title}». Проект с таким именем уже есть в рабочей области.", {
                    'title': format(title)}))
            if key in selected:
                raise ValueError(tr("Имя «{title}» указано для нескольких проектов.", {'title': format(title)}))
            selected.add(key)
            return title

        labels = {"": project_label(body.get("label"))} if main else {}
        names = set()
        for row in body["extensions"]:
            name = validate_name(row["name"])
            if name.casefold() in names:
                raise ValueError(tr("Повторяется имя расширения"))
            names.add(name.casefold())
            labels[name] = project_label(row.get("label"))

        owner = body.get("owner", "")
        if main and owner:
            raise ValueError(tr("Расширения будут связаны с новой конфигурацией"))
        if not main:
            configs = [p["id"] for p in projects if p["kind"] == "configuration"]
            if not owner and len(configs) == 1:
                owner = configs[0]
            if (owner or configs) and owner not in configs:
                raise ValueError(tr("Выберите основную конфигурацию для расширений"))

        parent = directory(body["path"])
        existing_folders = set()
        if main:
            target = destination(parent, labels[""], existing=existing_folders)
            paths = {name: target / "cfe" / name if name else target / "cf" for name in labels}
        else:
            paths = {name: destination(parent, title, existing=existing_folders) for name, title in labels.items()}
        removing = self.removals.active_paths()
        layout = import_layout(existing_folders, paths, removing)
        base = self.requested_base(body["base"])
        if import_ticket is not None:
            address = database_address(base)
            if any(database_address(app["base"]) == address for app in state["apps"]):
                raise ValueError("Эта файловая ИБ уже привязана к проекту рабочей области. Проверьте list_projects.")
        if not server_database.direct(base) or base["database"].get("isolated"):
            self.release_connection(base)
        bind = main and body.get("bind", True)
        application = base
        if bind and (work := body.get("application")):
            # Дальше с базой можно работать не тем способом, которым её импортировали.
            chosen = {key: work[key] for key in ("useStandalone", "keepConnection") if key in work}
            application = self.requested_base(dict(body["base"], **chosen))
        folder = self.platform.version_folder(base["version"]) if bind else self.platform.platform_folder(base)
        create = body.get("createBase") is True

        def import_database(activity):
            activity.importing = True
            if server_database.direct(base):
                activity.event("info", tr("Экспериментальный режим, возможны сбои"))
            if create:
                create_file_base(folder, application, activity)
            # 导出期间只锁定本批项目路径。登记时再检查工作区版本，避免阻塞其他项目。
            hashes = {}
            with (self.removals.import_lease(paths.values()),
                  export_projects(folder, base, parent, paths, activity, layout=layout, removing=removing,
                                  hashes=hashes, threads=self.hash_threads) as (items, generations)):
                for name, item in zip(paths, items, strict=True):
                    item["label"] = labels[name]
                    if name:
                        item["owner"] = "new:" + items[0]["relative"] if main else owner
                index = len(projects)
                self.import_projects(projects, dict(root=parent, items=items, version=base["version"]))
                if bind:
                    key = projects[index]["id"]
                    app = dict(id=uuid4().hex, owner=key, updates=[key], base=application)
                    state["apps"].append(app)
                    state["defaults"][key] = app["id"]
                    if import_ticket is not None:
                        path = paths[""] / "Configuration.xml"
                        import_ticket["imported"] = dict(projectId=key, applicationId=app["id"],
                                                         configurationPath=path.relative_to(parent).as_posix())
                revision = self.publish_import(state, activity, projects[index:], base, generations, hashes)
                if bind and not create and len(paths) == 1 and activity.fast_exported and not activity.fast_export_failed:
                    activity.event("info", tr("Логин и пароль проверит 1С при первом обновлении базы или запуске"))
            # 注册完成后，通知窗口或创建 Git 仓库失败不能回滚已登记的目录。
            if import_ticket is not None:
                import_ticket["imported"].update(self.initialize_git(projects[index], import_ticket["options"]))
                if self.notify_import:
                    self.notify_import(revision, projectId=projects[index]["id"], refresh=True)
            return revision

        def on_result(result):
            self.removals.end_import()
            if import_ticket is None:
                return
            if result["state"] == "cancelled":
                result = dict(result, message=tr("Импорт ИБ остановлен. Проект и приложение не зарегистрированы."))
            import_ticket["outcome"] = result

        count = len(paths)
        total = 2 * count + 1 + int(create)
        title = labels[""] if main else ", ".join(labels.values())
        self.platform.start_transfer(tr("Импорт · {value} · {title}", {"value": base["name"], "title": title}), total, import_database, import_new=create,
                                     on_result=on_result)
        self.removals.begin_import(paths.values(), self.platform.active)
        if import_ticket is not None:
            operation_id = self.platform.chain_id
            import_ticket["operationId"] = operation_id
            self.mcp_import = import_ticket
            return self.infobase_import_status(operation_id)
        return self.progress(self.platform)

    def publish_import(self, state, activity, imported, base, generations, hashes=None):
        # 单独导入扩展时不能使用所属项目的默认库。
        # Снимок относится к новому проекту и ещё не принадлежит приложению: привязки может и не быть.
        targets = dict(id="", base=base, updates=[p["id"] for p in imported])
        snapshot = Update(self, targets, imported, {"command": "update"})
        for name, project in snapshot.projects.items():
            activity.done += 1
            snapshot.generations[name] = generations[name]
            snapshot.indexes[name] = VersionIndex.read(Path(project["path"]))
            prepared = hashes.pop(name, None) if hashes else None
            snapshot.inputs[name] = snapshot.file_hashes(name, activity, refresh=True, prepared=prepared)
        with self.guard:
            if self.platform.closed or state["revision"] != self.state["revision"]:
                raise ValueError(tr("Рабочая область изменилась. Повторите импорт."))
            activity.control.commit()
            new_snapshots = []
            try:
                for name, index in snapshot.indexes.items():
                    file = snapshot.state_file(name)
                    if not file.exists():
                        new_snapshots.append(file)
                    snapshot.record(name, index, snapshot.inputs[name])
                self.save(state)
            except Exception as exc:
                # Если реестр уже сохранён, сбой обновления наблюдателей не отменяет публикацию исходников.
                if self.state is not state:
                    for file in new_snapshots:
                        with suppress(OSError):
                            file.unlink(missing_ok=True)
                    raise
                self.events.add("warning", tr("Проекты"), tr("Проект импортирован. Не удалось обновить наблюдателей."), str(exc))
        return state["revision"]

    def export_attachment(self, state, app, body):
        projects = state["projects"]
        owner = body.get("owner", "")
        extension = body["command"] == "importExtension"
        if owner and (not extension or self.require(projects, owner)["kind"] != "configuration"):
            raise ValueError(tr("Выберите основную конфигурацию для привязки"))
        if body.get("attach") is not True:
            if owner:
                raise ValueError(tr("Для привязки подключите расширение к Workspace"))
            return None

        def publish(activity, base, generation):
            root = directory(body["path"].strip())
            source = identify(root, root)
            if source["kind"] != ("extension" if extension else "configuration") or (
                extension and source["name"].casefold() != body["name"].casefold()
            ):
                raise ValueError(tr("Выгруженный проект не соответствует выбранному в базе"))
            self.import_projects(projects, dict(root=root, items=[dict(source, owner=owner)],
                                               version=app["base"]["version"]))
            name = source["name"] if extension else ""
            return self.publish_import(state, activity, projects[-1:], base, {name: generation})

        @contextmanager
        def attachment(folder, base, activity):
            name = body["name"] if extension else ""
            with import_generation(folder, base, name, activity) as generation:
                yield lambda: publish(activity, base, generation)

        return attachment

    def release_project(self, key):
        self.external_builds.pop(key, None)
        dump = self.dumps.pop(key, None)
        if dump is not None:
            self.release_indexer(dump)

    def compare(self, project, body):
        if project["kind"] in ("external", EXTERNAL_FOLDER):
            raise ValueError(tr("Выберите конфигурацию или расширение"))
        root = Path(project["path"])
        if body["op"] == "commits":
            return dict(commits=history(root))
        view = Comparison(self.state["revision"], "")
        try:
            source = body["source"]
            other = view.folder / "source"
            if source == "git":
                commit = export_commit(root, body["commit"], other)
                view.set_title(tr.mark("Коммит · {value}"), {'value': commit[:12]})
            elif source == "folder":
                other = directory(body["path"])
                view.title = str(other)
            elif source == "cf":
                export_supplier(self.platform, root, other, project.get("version",""))
            else:
                raise ValueError(tr("Укажите источник сравнения"))
            def progress(done, total):
                self.compare_progress = dict(done=done, total=total)
            view.compare(project, other, source == "cf" or body.get("supplier") is True, progress=progress)
        except Exception:
            view.close()
            raise
        finally:
            self.compare_progress = None
        self.platform.discard_review()
        self.platform.review = view
        return view.view()

    def review(self, b):
        worker = next((p for p in self.platforms() if p.review and p.review.token == b["token"]), None)
        if not worker or worker.busy() or worker.review.revision != self.state["revision"]:
            raise ValueError(tr("Сравнение устарело. Повторите его."))
        view = worker.review
        if b["op"] == "review":
            return view.view()
        if b["op"] == "matchObjects":
            return view.match_objects(b.get("target"), b.get("source"))
        if b["op"] == "unmatchObjects":
            return view.unmatch_objects()
        if b["op"] == "difference":
            return view.detail(b["index"])
        if b["op"] == "cancelMerge":
            worker.discard_review()
            return dict(cancelled=True, progress=self.progress())
        resume = b.get("resume") is True
        if b.get("confirm") is not True or (not b["selected"] and not resume):
            raise ValueError(tr("Подтвердите объединение"))
        if resume and (not view.can_resume or b.get("application") != view.update.app["id"]):
            raise ValueError(tr("Подтвердите обновление приложения"))
        if view.update:
            selection = view.selection(b["selected"], b.get("moduleResults", []))
            projects = {p["id"] for p in view.update.projects.values()}
            if any(p.busy() and projects & p.updating for p in self.platforms()):
                raise ValueError(tr("Дождитесь завершения другой операции с этим проектом"))
            worker.start_merge(view, selection, resume, self.writer, self.update_source_identities)
            return dict(progress=self.progress(worker))
        count = view.apply(b["selected"], b.get("moduleResults", []))
        self.platform.discard_review()
        merged = sorted({view.changes[i].project for i in b["selected"]})
        return dict(count=count, warnings=view.warnings, progress=self.platform.progress, mergedProjects=merged)

    def update_source_identities(self, identities):
        with self.guard:
            state = deepcopy(self.state)
            for key, uid in identities.items():
                self.require(state["projects"], key)["sourceUuid"] = uid
            # 合并更新文件身份，不更改工作区设置或其他项目的比较版本。
            save_registry(self.index, self.file, state, self.state)
            self.state = state

    def extension_list(self, b):
        with self.guard:
            request_id = b.get("requestId")
            if b["op"] == "cancelExtensionList":
                if request_id and self.extension_query and self.extension_query[0] == request_id:
                    self.extension_query[1].stop()
                elif request_id:
                    # The request may still be on its way: a late one must not start 1C.
                    self.cancelled_queries.append(request_id)
                return {}
            if request_id and request_id in self.cancelled_queries:
                self.cancelled_queries.remove(request_id)
                return dict(extensions=[], stopped=True)
            if b.get("revision") != self.state["revision"]:
                raise ValueError(tr("Настройки уже изменены. Перечитайте рабочую область."))
            if self.busy() or (self.extension_query and not self.extension_query[1].stopped.is_set()):
                raise ValueError(tr("Дождитесь завершения команды платформы"))
            checking = b["op"] == "checkDatabase"
            if checking:
                base = self.requested_base(b["base"])
                if not server_database.direct(base):
                    raise ValueError(tr("Заполните параметры СУБД или выберите Конфигуратор."))
            elif b.get("id"):
                app = self.command_app(b)
                base = command_connection(app["base"], dict(b, command="importExtension"))
            else:
                base = self.requested_base(b["base"])
            if not server_database.direct(base) or base["database"].get("isolated"):
                self.release_connection(base)
            control = BatchControl()
            self.extension_query = request_id, control
        # 连接期间释放工作区锁，允许取消和读取状态。旧请求结束时不能清理新的请求。
        try:
            if checking:
                from project_setup import check_database
                control.run(check_database, self.platform, base)
                return {}
            return dict(extensions=control.run(list_extensions, self.platform, base))
        except OperationStopped:
            return dict(extensions=[], stopped=True)
        finally:
            with self.guard:
                if self.extension_query and self.extension_query[1] is control:
                    self.extension_query = None

    @workspace_method
    def change(self, b, *, writer=None, import_ticket=None):
        op = b.get("op")
        if op == "mcpImportInfobase":
            return self.import_infobase(b, writer)
        if op == "fileBase":
            folder = b["folder"]
            base = connection(dict(kind="file", folder=folder, name=Path(folder).name or tr("Файловая база")))
            if not file_base_exists(Path(base["folder"]), existing_only=True):
                raise ValueError(tr("В папке нет файла 1Cv8.1CD. Выберите папку файловой базы."))
            return base
        if op in ("listExtensions", "cancelExtensionList", "checkDatabase"):
            return self.extension_list(b)
        binding = op == "bind" or (op == "databaseImport" and b.get("bind", True) and b.get("importConfiguration", True))
        if b.get("createBase") is True:
            if not binding or b["base"]["kind"] != "file":
                raise ValueError(tr("Создать можно только файловую базу при привязке"))
            # Both the import and the saved application connect without a user.
            login = {"user", "password", "passwordFrom", "protectedPassword", "windowsAuth"}
            b = dict(b, base={k: v for k, v in b["base"].items() if k not in login})
        elif binding and b["base"]["kind"] == "file":
            folder = Path(connection(b["base"])["folder"])
            previous = None
            if op == "bind" and b.get("id"):
                with self.guard:
                    previous = self.require(self.state["apps"], b["id"])["base"].get("folder")
            if not (previous and Path(previous) == folder) and not file_base_exists(
                folder, existing_only=import_ticket is not None
            ):
                if import_ticket is not None:
                    raise ValueError("Файл 1Cv8.1CD не найден в каталоге базы")
                return dict(missingBase=True)
        with writer or nullcontext(), self.guard:
            if b.get("op") == "databaseUpdate":
                return database_update(self, b)
            if b.get("op") == "databaseDump":
                return database_dump(self, b)
            if b.get("revision") != self.state["revision"]:
                raise ValueError(tr("Настройки уже изменены. Перечитайте рабочую область."))
            if b.get("op") == "original":
                extension, rel, scope = self.resolve(b["path"])
                target = self.require(self.state["projects"], scope[1:-1] if scope else "main")
                if target["kind"] != "extension" or not target["owner"] or not extension.base_dump:
                    raise ValueError(tr("У расширения нет доступной основной конфигурации"))
                result = original_location(extension, rel, b)
                return qualify(dict(result, project=target["owner"]), prefix(target["owner"]))
            if b.get("op") == "dumpFile":
                return dump_file(self, self.command_app(b), b)
            if b.get("op") == "stopOperation":
                return self.stop_operation(b.get("token"))
            if b.get("op") == "sessionDecision":
                for worker in self.platforms():
                    if worker.question and worker.question.data["token"] == b.get("token"):
                        worker.answer_sessions(b["token"], b.get("decision"))
                        return self.progress(worker)
                raise ValueError(tr("Запрос устарел. Проверьте состояние обновления."))
            if b["op"] in ("merge", "difference", "review", "cancelMerge", "matchObjects", "unmatchObjects"):
                return self.review(b)
            sync = b["op"] == "run" and b["command"] in ("update", "extension")
            if not sync and self.busy():
                raise ValueError(tr("Дождитесь завершения команды платформы"))
            if not sync and self.parallel:
                if any(p.review for p in self.platforms()):
                    raise ValueError(tr("Сначала завершите открытые сравнения"))
                if op not in ("previewBorrow", "previewObjectCopy"):
                    self.parallel.clear()
            s = deepcopy(self.state)
            projects, apps, defaults = s["projects"], s["apps"], s["defaults"]
            op = b["op"]
            removal = []
            previous_count = len(projects)
            if op == "refreshForm":
                extension, rel, scope = self.resolve(b["path"])
                target = self.require(projects, scope[1:-1] if scope else "main")
                if target["kind"] != "extension" or not target["owner"] or not extension.base_dump:
                    raise ValueError(tr("У формы нет связанной основной конфигурации"))
                result = refresh_form(extension.base_dump, extension, rel, b)
                return qualify(dict(result, project=target["id"]), scope)
            if op in ("previewObjectCopy", "copyObject"):
                import external_copy
                return external_copy.execute(self, b)
            if op in ("borrow", "previewBorrow"):
                source, rel, scope = self.resolve(b["path"])
                owner = self.require(projects, scope[1:-1] if scope else "main")
                target = self.require(projects, b["id"])
                if (owner["kind"] != "configuration" or target["kind"] != "extension"
                        or target["owner"] != owner["id"]):
                    raise ValueError(tr("Выберите расширение, связанное с этой конфигурацией"))
                scope = prefix(target["id"])
                extension, _, _ = self.resolve(scope + "Configuration.xml")
                if op == "previewBorrow":
                    result = borrow(source, extension, rel, b, preview=True)
                else:
                    result = borrow(source, extension, rel, b)
                return qualify(dict(result, project=target["id"]), scope)
            if op in ("compare", "commits"):
                return self.compare(self.require(projects, b["id"]), b)
            if op == "buildForDebug":
                self.debug_member(b["externalProject"], self.command_app(b))
                return self.build_external(b["externalProject"])
            if op == "run":
                app = self.command_app(b)
                if b["command"] in ("debugCheck", "debug") and any(p.review for p in self.platforms()):
                    raise ValueError(tr("Сначала завершите открытое сравнение"))
                if b["command"] == "debugCheck":
                    return self.start_sync(app, projects, {"command": "update", "checkOnly": True})
                if sync:
                    return self.start_sync(app, projects, b)
                # 调试客户端可与常驻的 1C 代理并行运行。
                if b["command"] != "debug":
                    self.release_connection(app["base"])
                if b["command"] == "cf":
                    return save_configuration(self, app, b)
                publish = self.export_attachment(s, app, b) if b["command"] in ("import", "importExtension") else None
                self.platform.discard_review()
                execution = self.debug_execution(app["base"]) if b["command"] == "debug" else None
                if b["command"] == "debug" and "externalProject" in b:
                    output = self.debug_binary(b, app)
                    self.platform.start(app, projects, b, debug_execution=execution, external_file=output)
                else:
                    self.platform.start(app, projects, b, publish=publish, debug_execution=execution)
                result = self.progress(self.platform)
                if b["command"] == "debug" and "externalProject" in b and output.suffix.lower() == ".erf":
                    result["openReport"] = str(output)
                if b["command"] == "debug" and b.get("profile"):
                    try:
                        result["lastLaunched"] = ide_settings.remember_launch(self, b["profile"])
                    except (OSError, ValueError) as exc:
                        # Клиент уже запущен. Ошибка сохранения не должна приводить к повторному запуску.
                        self.events.add("warning", tr("1С"), tr("Не удалось сохранить последний профиль отладки"), str(exc))
                return result
            if op == "databaseExport":
                app = self.command_app(b)
                base = command_connection(app["base"], dict(b, command="import"))
                self.release_connection(base)
                paths = export_paths(b.get("targets"))
                folder = self.platform.platform_folder(base)
                self.platform.start_transfer(
                    tr("Выгрузка XML · {value}", {'value': format(base['name'])}), 2 * len(paths),
                    lambda activity: export_xml(folder, base, paths, activity), files_only=True,
                )
                return self.progress(self.platform)
            if op in ("project", "databaseImport") and "hashThreads" in b:
                raise ValueError(tr("Число потоков SHA-256 задаётся в настройках рабочей области (F2)"))
            if op == "databaseImport":
                return self.setup(s, b, import_ticket=import_ticket)
            if op == "newProject":
                self.setup(s, b)
            elif op in ("newExternalMember", "importExternalMember"):
                self.add_external_member(projects, b)
            elif op == "import":
                self.import_projects(projects, b)
            elif op == "projectContext":
                item = self.require(projects, b["id"])
                ids = b.get("visibleExtensions")
                allowed = {p["id"] for p in context_candidates(projects, item)}
                if (item["kind"] not in ("extension", "external", EXTERNAL_FOLDER) or not isinstance(ids, list)
                        or any(not isinstance(key, str) or key not in allowed for key in ids)):
                    raise ValueError(tr("Выберите другие расширения этой конфигурации"))
                item["visibleExtensions"] = ids
                if item["kind"] == EXTERNAL_FOLDER:
                    for member in projects:
                        if member.get("externalFolder") == item["id"]:
                            member["visibleExtensions"] = list(ids)
            elif op == "project":
                item = self.require(projects, b["id"]) if b.get("id") else None
                owner = b.get("owner", item["owner"] if item else "")
                # 扩展可以先加入工作区，不能用是否已绑定来推断新项目的类型。
                kind = b.get("kind", item["kind"] if item else "extension" if owner else "configuration")
                if kind not in ("configuration", "extension", "external", EXTERNAL_FOLDER) or not isinstance(owner, str):
                    raise ValueError(tr("Неверный вид проекта или конфигурация"))
                if owner and (kind == "configuration" or self.require(projects, owner)["kind"] != "configuration"):
                    raise ValueError(tr("Выберите основную конфигурацию для привязки"))
                if "applicationId" in b:
                    selected = b["applicationId"]
                    if (not item or item["kind"] != EXTERNAL_FOLDER or not isinstance(selected, str)
                            or (selected and not any(app["owner"] == owner and app["id"] == selected for app in apps))):
                        raise ValueError(tr("Выберите приложение сборки этой конфигурации"))
                    if selected:
                        item["buildApplicationId"] = selected
                    else:
                        item.pop("buildApplicationId", None)
                if item:
                    if item.get("externalFolder"):
                        raise ValueError(tr("Настройки платформы и конфигурации принадлежат общей папке"))
                    root = Path(item["path"])
                    path = Path(b["path"])
                    if kind != item["kind"] or not path.is_absolute() or (path != root and path.resolve() != root):
                        raise ValueError(tr("Нельзя менять папку или вид подключённого проекта"))
                    if item["owner"] != owner:
                        for app in apps:
                            app["updates"] = [x for x in app["updates"] if x != item["id"]]
                else:
                    if kind == EXTERNAL_FOLDER:
                        root = directory(b["path"])
                        self.attach_external_folder(projects, root, label(b.get("label") or root.name), owner)
                    else:
                        root, source = self.project_source(Path(b["path"]), kind, projects, b.get("label"), owner)
                        item = self.attach(projects, root, kind)
                        if source:
                            item["source"] = str(source)
                if item:
                    default_label = root.stem if kind == "external" else root.name
                    item.update(owner=owner, label=label(b.get("label", item.get("label")) or default_label))
                    if kind == EXTERNAL_FOLDER:
                        version = b.get("version", item["version"])
                        if version != item["version"]:
                            if not version:
                                raise ValueError(tr("Выберите установленную платформу 1С"))
                            self.platform.version_folder(version)
                        item["version"] = version
                        for member in projects:
                            if member.get("externalFolder") == item["id"]:
                                member.update(owner=owner, version=version)
            elif op == "detach":
                item = self.require(projects, b["id"])
                if b.get("deleteSources") is True:
                    if item["kind"] == EXTERNAL_FOLDER or item.get("externalFolder"):
                        raise ValueError(tr("Исходники общей папки сохраняются при отключении"))
                    removal = removal_targets(self.state, item, self.index)
                if item["id"] == "main":
                    s["mainRemoved"] = True
                projects[:] = [p for p in projects if p != item and p.get("externalFolder") != item["id"]]
                for dependent in projects:
                    if dependent["owner"] == item["id"]:
                        dependent["owner"] = ""
                apps[:] = [a for a in apps if a["owner"] != item["id"]]
                defaults.pop(item["id"], None)
                for app in apps:
                    app["updates"] = [x for x in app["updates"] if x != item["id"]]
            elif op == "bind":
                owner = self.require(projects, b["owner"])
                if owner["kind"] != "configuration":
                    raise ValueError(tr("Выберите основную конфигурацию"))
                key = owner["id"]
                base = self.requested_base(b["base"])
                if any(
                    a["owner"] == key
                    and a["id"] != b.get("id")
                    and a["base"]["name"].casefold() == base["name"].casefold()
                    for a in apps
                ):
                    raise ValueError(tr("Приложение с таким именем уже привязано"))
                if b.get("id"):
                    app = self.require(apps, b["id"])
                    if app["owner"] != key:
                        raise ValueError(tr("Другая конфигурация"))
                else:
                    app = dict(id=uuid4().hex, owner=key, updates=[key])
                    apps.append(app)
                # Only an explicit change of the import option supersedes the wizard's last choice.
                preferences = {}
                previous_base = app.get("base", {})
                if base["kind"] == "server":
                    if "directRead" in b["base"] and server_database.direct(base) != server_database.direct(previous_base):
                        preferences["useStandalone"] = server_database.direct(base)
                if "fastExport" in base and base["fastExport"] != previous_base.get("fastExport", False):
                    preferences["fastExport"] = base["fastExport"]
                app["base"] = base
                defaults.setdefault(key, app["id"])
                if b.get("createBase") is True:
                    self.check_debugged_base(s)
                    folder = self.platform.version_folder(base["version"])

                    def create(activity):
                        create_file_base(folder, base, activity)
                        with self.guard:
                            if self.platform.closed or s["revision"] != self.state["revision"]:
                                raise ValueError(tr("Рабочая область изменилась. Привяжите созданную базу заново."))
                            activity.control.commit()
                            self.save(s)
                            return s["revision"]

                    self.platform.start_transfer(tr("Создание базы · {value}", {'value': format(base['name'])}), 1, create, create_base=True)
                    return self.progress(self.platform)
            elif op in ("default", "unbind", "updates"):
                app = self.require(apps, b["id"])
                key = app["owner"]
                if op == "default":
                    defaults[key] = app["id"]
                elif op == "updates":
                    ids = b["updates"]
                    allowed = {
                        p["id"] for p in projects
                        if p["id"] == key or (p["kind"] == "extension" and p["owner"] == key)
                    }
                    if not isinstance(ids, list) or not ids or not set(ids) <= allowed:
                        raise ValueError(tr("Выберите проекты этой конфигурации"))
                    app["updates"] = list(dict.fromkeys(ids))
                else:
                    apps.remove(app)
                    if defaults.get(key) == app["id"]:
                        defaults.pop(key)
                        other = next((a for a in apps if a["owner"] == key), None)
                        if other:
                            defaults[key] = other["id"]
            else:
                raise ValueError(tr("Неизвестное действие с рабочей областью"))
            if self.state is not s:
                self.save(s)
            if op == "bind" and preferences:
                try:
                    address = (dict(server=base["server"], ref=base["ref"]) if base["kind"] == "server"
                               else dict(folder=base["folder"]))
                    ide_settings.import_mode(self, {**address, **preferences})
                except (OSError, ValueError) as exc:
                    self.events.add("warning", tr("Проекты"), str(exc))
            self.platform.discard_review()
            if op == "detach":
                existing = {p["id"] for p in self.state["projects"]}
                for key in self.dumps.keys() - existing:
                    self.release_project(key)
            failure = self.removals.start(removal, item) if removal else None
            git = self.initialize_git(projects[previous_count], b) if op in ("newProject", "newExternalMember") else {}
            result = self.view()
            result.update(git)
            if len(projects) > previous_count:
                result["addedProjectId"] = projects[previous_count]["id"]
            if failure:
                result["removalError"] = failure
            return result
