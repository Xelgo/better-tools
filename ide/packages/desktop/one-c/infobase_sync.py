"""Inspect every target before loading XML and keep synchronization state in the workspace."""

from language import localized, tr
import json
import os
import re
import server_database
from storage import temporary_directory
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET

from incremental import FullPlan, PartialPlan, VersionIndex, apply_step, command_line_plan, module_plan
from incoming import Incomplete, emptied_modules, missing_files, selected_files, selection
from merge_support import RULES, matches_snapshot
from metadata import NO_DELIVERIES
from metadata_merge import Comparison, changed_files, read
from platform1c import command_connection, extension_name, update_targets
from process_log import PlatformFailure
from export_progress import count_export
from platform_execution import current_execution
from project_setup import configuration_changes, export, export_delta, export_objects, generation_id
from sources import configuration_descriptor, inventory
from storage import checked, open_shared, write_json
from sync_hashes import file_digest, imported_hashes, project_hashes
from workspace_mcp import DEFAULT_HASH_THREADS


def versions(path):
    return VersionIndex.read(path).version


def generation_version(generation):
    # 代次只标识整个配置，绝不能与 ConfigDumpInfo 的指纹混用。
    return "generation:" + generation


def full_export_required(error):
    return error.reason == "FullExportRequired" or requires_full_dump(error.output)


def requires_full_dump(output):
    reason = output.casefold()
    if any(msg in reason for msg in (
        "требуется экспортировать конфигурацию полностью", "необходимо выполнить полную выгрузку",
        "full export is required", "full dump is required", "configuration must be exported in full",
    )):
        return True
    return re.search(r"(?:^|[.\n])\s*export a full configuration(?:[.\r\n]|$)", reason) is not None


def missing_extension(name, message):
    text = message.casefold().replace('"', "").replace("'", "")
    return any(value in text for value in (
        f"расширение {name.casefold()} не найдено", f"extension {name.casefold()} not found",
        f"расширение конфигурации {name.casefold()} не найдено",
        f"расширение конфигурации с указанным именем не найдено: {name.casefold()}",
        # ibcmd 8.5.1 не называет расширение, для которого запущена команда.
        "расширение конфигурации не найдено",
    ))


def database_address(base):
    if base["kind"] == "file":
        return ("file", os.path.normcase(os.path.realpath(base["folder"])))
    return ("server", base["server"].casefold(), base["ref"].casefold())


def confirmed(saved):
    """The snapshot was recorded after a successful synchronization with the base."""
    return bool(saved.get("index") or (saved.get("generationId") and saved.get("sourceUuid")))


class Update:
    def __init__(self, workspace, app, projects, body):
        self.app = app
        self.body = body
        self.base = command_connection(app["base"], body)
        runtime = getattr(workspace, "runtime", None)
        self.previous_folder = getattr(workspace, "index", workspace.file).parent / "sync"
        self.folder = runtime / "sync" if runtime else self.previous_folder
        self.legacy_folder = (runtime / "legacy-sync" / workspace.file.parent.name if runtime
                              else workspace.file.parent / "sync")
        self.sources = getattr(workspace, "sources", None)
        self.events = getattr(workspace, "events", None)
        self.connection = self.connection_session = None
        self.debug_client = None
        self.hash_threads = getattr(workspace, "hash_threads", DEFAULT_HASH_THREADS)
        self.projects = {}
        self.baselines = {}
        self.snapshot_revisions = {}
        self.indexes = {}
        self.load_indexes = {}
        self.generations = {}
        self.matched_files = {}
        self.review_files = {}
        self.full_review_files = {}
        self.review_generations = {}
        self.review_full_dumps = set()
        self.review_accepted = False
        self.inputs = {}
        self.load_steps = {}
        self.apply_steps = {}
        self.pending_marks = {}
        self.source_uuids = {}
        self.migrate = {}
        self.partial = {}
        self.revision = workspace.state["revision"]
        self.apps = workspace.state.get("apps", ())
        self.mode = body.get("syncMode", "auto")
        self.check_only = body.get("checkOnly") is True
        ids = update_targets(app, body)
        for p in projects:
            if p["id"] in ids:
                name = extension_name(Path(p["path"])) if p["kind"] == "extension" else ""
                self.projects[name] = p

    def inspection_base(self):
        return current_execution(self.base).inspection_base(self.base, self.debug_client)

    def state_file(self, name, app=None, *, older=False):
        # Свой снимок у каждого проекта каждого приложения: версию базы, полученную другими, этот проект ещё не видел.
        project = self.projects[name]
        app = self.app["id"] if app is None else app
        identity = [app, *database_address(self.base), project["id"], project["path"], name.casefold()]
        if app and server_database.autonomous(self.base):
            # A binding can change the DBMS database without changing the 1C cluster alias.
            identity.extend(server_database.endpoint(self.base))
        digest = sha256(json.dumps(identity).encode()).hexdigest()
        # По имени файла snapshot_cleanup.py узнаёт владельца, не читая снимок.
        return checked(self.folder / (digest + ".json" if older else
                                      f"{app or 'import'}-{project['id']}-{digest[:16]}.json"))

    def legacy_file(self, name):
        p = self.projects[name]
        base = self.base
        identity = [
            self.app["id"],
            base["kind"],
            base.get("folder"),
            base.get("server"),
            base.get("ref"),
            p["id"],
            p["path"],
            name,
        ]
        return checked(self.legacy_folder / (sha256(json.dumps(identity).encode()).hexdigest() + ".json"))

    def snapshot_file(self, name):
        # Импорт записывает снимок без приложения. Им пользуется каждое приложение проекта до своей первой сверки.
        for app in (None, ""):
            for older in (False, True):
                path = self.state_file(name, app, older=older)
                if path.is_file():
                    return path
        return self.legacy_file(name)

    def adopt(self, name, files=None):
        """Older versions kept one snapshot per base. Take it over only if it certainly describes this project."""
        address = database_address(self.base)
        shared = sha256(json.dumps([*address, name.casefold()]).encode()).hexdigest() + ".json"
        older = [folder / shared for folder in (self.folder, self.previous_folder) if (folder / shared).is_file()]
        # Адреса других баз могут быть сетевыми. Без общего снимка их не проверять.
        if (not older or self.snapshot_file(name) != self.legacy_file(name)
                or [a["id"] for a in self.apps if database_address(a["base"]) == address] != [self.app["id"]]):
            return
        for path in older:
            saved = self.read_snapshot(name, path)
            # Отличие файлов может быть и правкой, и изменением базы, которого проект не видел.
            if saved and saved["files"] == (self.file_hashes(name, None) if files is None else files):
                saved.pop("index", None)
                write_json(self.state_file(name), saved)
                return

    def saved(self, name):
        self.adopt(name)
        path = self.snapshot_file(name)
        saved = self.read_snapshot(name, path)
        marks = self.pending_marks[name] = list(self.pending_files(name))
        if marks:
            # A different endpoint can name the same database. Compare its full export
            # without interpreting an old delta against this address's snapshot.
            pending = self.pending_file(name)
            files = self.loaded_files(name, pending, saved) if marks == [pending] else {}
            # Чужой снимок не доказывает откат, даже если его версия совпала с базой.
            return dict(pendingApply=True, files=files, previous=saved if files else {})
        if saved and path != self.state_file(name):
            saved["legacy"] = True
        return saved

    def pending_file(self, name):
        return checked(self.state_file(name).with_suffix(".apply"))

    def pending_files(self, name):
        current = self.pending_file(name)
        if current.is_file():
            yield current
        if self.base["kind"] != "server":
            return
        prefix = current.stem.rsplit("-", 1)[0] + "-"
        address = list(database_address(self.base))
        try:
            for path in self.folder.iterdir():
                if path == current or not path.name.startswith(prefix) or path.suffix != ".apply":
                    continue
                key = path.stem[len(prefix):]
                if len(key) != 16 or any(c not in "0123456789abcdef" for c in key):
                    continue
                try:
                    with open_shared(checked(path)) as stream:
                        mark = json.load(stream)
                except (OSError, ValueError, RecursionError):
                    continue  # An unreadable mark for a different endpoint has no proven owner.
                if isinstance(mark, dict) and mark.get("database_address") == address:
                    yield path
        except FileNotFoundError:
            return

    def applied(self, name):
        # Only clear marks seen before comparison and the one written by this update.
        for path in {*self.pending_marks.get(name, ()), self.pending_file(name)}:
            checked(path).unlink(missing_ok=True)

    def loaded_files(self, name, path, saved):
        """An unreadable mark still requires comparison and application."""
        try:
            with open_shared(path) as stream:
                loaded = json.load(stream)
            files = loaded["files"]
            if loaded["revision"] != self.snapshot_revisions.get(name) or not isinstance(files, dict):
                return {}
            if not all(isinstance(value, str) and len(value) == 64 for value in files.values()):
                return {}
            if "removed" in loaded:
                removed = loaded["removed"]
                if not isinstance(removed, list) or saved["version"] != loaded["version"]:
                    return {}
                files = saved["files"] | files
                for rel in removed:
                    files.pop(rel)
            return files if "Configuration.xml" in files else {}
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return {}

    def write_pending(self, name, data):
        if self.base["kind"] == "server":
            data["database_address"] = database_address(self.base)
        write_json(self.pending_file(name), data, durable=True)

    def loading(self, name):
        # The process may die after writing the configuration. Only a new export can confirm its contents.
        self.write_pending(name, {"loading": True})

    def loaded(self, name):
        """The last import succeeded. A stop at the very first apply step must already be recoverable."""
        if name not in self.inputs:
            return  # Повтор без загрузки. Отметка уже есть.
        files, saved = self.inputs[name], self.baselines[name]
        if name in self.partial and confirmed(saved) and not saved.get("legacy") and not saved.get("pendingApply"):
            # Для обычной правки модуля не дублируем снимок всего проекта.
            previous = saved["files"]
            changes = {rel: value for rel, value in files.items() if previous.get(rel) != value}
            data = dict(files=changes, removed=sorted(previous.keys() - files.keys()), version=saved["version"])
        else:
            data = dict(files=files)
        data["revision"] = self.snapshot_revisions.get(name)
        self.write_pending(name, data)

    def read_snapshot(self, name, path):
        self.snapshot_revisions.pop(name, None)
        try:
            raw = checked(path).read_bytes()
            saved = json.loads(raw)
            if not isinstance(saved, dict) or not isinstance(saved.get("files"), dict):
                return {}
            text = saved.get("dump")
            if text or saved.get("sourceUuid"):
                cfg = ET.parse(checked(Path(self.projects[name]["path"]) / "Configuration.xml")).find("{*}Configuration")
                if cfg is None or (saved.get("sourceUuid") and saved["sourceUuid"] != cfg.get("uuid", "").lower()):
                    return {}
            if text:
                index = VersionIndex(text)
                if index.version != saved.get("version"):
                    return {}
                if index.configuration and cfg.get("uuid") != index.configuration[0]:
                    return {}
                if index.version == "empty" and not saved.get("sourceUuid"):
                    return {}
                saved["index"] = index
            elif saved.get("sourceUuid") and saved.get("generationId"):
                saved["version"] = generation_version(saved["generationId"])
            self.snapshot_revisions[name] = sha256(raw).hexdigest()
            return saved
        except (FileNotFoundError, ValueError, TypeError, ET.ParseError):
            return {}

    def read_delta(self, folder, base, out, number, name, label, previous, activity):
        # generation-id показывает расхождение. Точкой отсчёта для -update / --base служит
        # ConfigDumpInfo. На 8.3 и 8.5 индекс до нашей записи A при внешней правке B
        # возвращал A и B, а индекс после записи A возвращал только B.
        dest = out / f"index-{number}"
        callback = activity.returned if activity else None
        execution = current_execution(base)
        session = execution.session
        autonomous = execution.ibcmd
        if activity:
            command = "ibcmd config export --base" if autonomous else "1cv8 DESIGNER /DumpConfigToFiles -update"
            if session:
                command = session.label + " · config dump-config-to-files --update"
                if execution.ibsrv:
                    command += " --config-dump-info-for-changes" + (" --extension" if name else "")
            activity.step(tr("{label} · Выгрузка изменений", {'label': label}), command)
        try:
            with count_export(activity, dest):
                export_delta(folder, base, dest, name, previous.text, callback)
        except PlatformFailure as error:
            # 恢复数据库后旧索引可能不再适用；锁定和权限错误必须直接返回。
            if not full_export_required(error):
                raise
        else:
            if (dest / "ConfigDumpInfo.xml").is_file():
                return VersionIndex.read(dest)
        full = out / f"full-{number}"
        if activity:
            command = "ibcmd config export" if autonomous else "1cv8 DESIGNER /DumpConfigToFiles"
            if session:
                command = session.label + " · config dump-config-to-files"
            activity.step(tr("{label} · Требуется полная выгрузка для сверки", {'label': label}), command)
        with count_export(activity, full, self.baselines.get(name)):
            export(folder, base, full, extension=name, on_return=callback)
        return VersionIndex.read(full)

    def read_index(self, folder, base, out, number, name, label, activity, *, recover=False):
        execution = current_execution(base)
        session = execution.session
        autonomous = execution.ibcmd
        # ibsrv 的 SSH 接口即使指定仅导出索引也会写出所有文件，保留同一份导出用于比较。
        full = execution.ibsrv or bool(name and not autonomous) or recover
        target = out / f"full-{number}" if full else out / f"index-{number}"
        if activity:
            if session:
                command = session.label + " · config dump-config-to-files"
                if not full:
                    command += " --config-dump-info-only"
            elif autonomous:
                command = "ibcmd config export" if full else "ibcmd config export info"
            else:
                command = "1cv8 DESIGNER /DumpConfigToFiles" + ("" if full else " -ConfigDumpInfoOnly")
            if name:
                command += " --extension" if autonomous or session else " -Extension"
            if recover:
                label += tr(" · Прошлое обновление не завершено. Сверяем с полной выгрузкой из базы")
            elif full:
                label += tr(" · Выгрузка для чтения версий")
            activity.step(label, command)
        with count_export(activity if full else None, target, self.baselines.get(name)):
            export(folder, base, target, index=not full, extension=name, on_return=activity.returned if activity else None)
        return VersionIndex.read(target)

    def agent_changes(self, folder, base, out, number, name, label, previous, activity):
        if activity:
            command = current_execution(base).session.label + " · config dump-config-to-files --get-changes"
            activity.step(tr("{label} · Список изменений", {'label': label}),
                          command + " --config-dump-info-for-changes" + (" --extension" if name else ""))
        try:
            return configuration_changes(folder, base, out / f"changes-{number}", name, previous.text,
                                         activity.returned if activity else None)
        except PlatformFailure as error:
            if not full_export_required(error):
                raise
            return None

    def inspect(self, folder, base, out, activity=None, phase=None, indexes=None, *,
                after=False, status_only=False):
        state = {}
        execution = current_execution(base)
        session = execution.session
        autonomous = execution.ibcmd
        callback = activity.returned if activity else None
        for number, (name, project) in enumerate(self.projects.items()):
            if after and name in self.load_indexes:
                # 代理已确认导入和应用，直接使用两个命令的结果，不再访问数据库。
                if session is None:
                    raise ValueError(tr("Сеанс загрузки завершён. Повторите сверку базы."))
                index = VersionIndex.read(self.load_indexes[name])
                if not index.configuration or index.configuration[0].lower() != self.source_uuids[name]:
                    raise ValueError(tr("После загрузки агент вернул индекс другой конфигурации · {value}", {'value': project["label"]}))
                indexes[name] = index
                state[name] = index.version
                self.generations[name] = session.generations.get(name)
                continue
            label = (phase if phase is not None else tr("Проверка изменений базы")) + " · " + project["label"]
            dest = out / f"index-{number}"
            saved = self.baselines.get(name, {})
            previous = saved.get("index")
            index = None
            try:
                use_generation = indexes is not None and (after or previous is not None or saved.get("sourceUuid")
                                                         or saved.get("pendingApply"))
                generation = generation_id(folder, base, name, activity, label) if use_generation else None
                if not saved and indexes is self.indexes and self.mode == "auto":
                    # Снимка нет. Поколение понадобится, только если выгрузка совпадёт с проектом.
                    try:
                        generation = generation_id(folder, base, name, activity, label)
                    except PlatformFailure:
                        # Доступ к базе и наличие расширения проверит чтение версий.
                        pass
                applied = after and name in self.inputs
                if after and not applied and generation and generation == self.generations.get(name):
                    # 确认合并后，未写入的目标沿用本轮已核验的索引，不能退回磁盘上的旧基线。
                    index = self.indexes[name]
                elif not applied and generation and generation == saved.get("generationId"):
                    index = previous
                elif status_only and not previous and generation and saved.get("generationId"):
                    # 旧快照只有代次，调试检查无需为报告变化而先做一次全量导出。
                    state[name] = "changed"
                    continue
                elif (execution.ibsrv and previous and previous.version != "empty"
                      and self.mode == "auto" and not after and indexes is not None):
                    changes = self.agent_changes(folder, base, out, number, name, label, previous, activity)
                    if changes == "":
                        index = previous
                    elif status_only:
                        state[name] = "changed"
                        continue
                    elif changes is None or any(line.strip().casefold().startswith("fulldump")
                                                for line in changes.splitlines()):
                        index = self.read_index(folder, base, out, number, name, label, activity)
                    else:
                        index = self.read_delta(folder, base, out, number, name, label, previous, activity)
                elif not previous or execution.ibsrv:
                    recover = indexes is self.indexes and bool(saved.get("pendingApply"))
                    index = self.read_index(folder, base, out, number, name, label, activity, recover=recover)
                elif (generation and previous.version != "empty"
                      and self.mode == "auto" and saved.get("generationId")
                      and (not after or (name and not autonomous and name in self.partial))):
                    index = self.read_delta(folder, base, out, number, name, label, previous, activity)
                else:
                    if name and not autonomous:
                        if activity:
                            command = (session.label + " · config dump-config-to-files --get-changes --extension"
                                       if session else "1cv8 DESIGNER /DumpConfigToFiles -GetChanges -Extension")
                            activity.step(label, command)
                        if configuration_changes(folder, base, dest, name, previous.text, callback) == "":
                            index = previous
                    if index is None:
                        index = self.read_index(folder, base, out, number, name, label, activity)
                if generation and index is not None and index is not previous:
                    if generation_id(folder, base, name, activity, label + " · Сверка") != generation:
                        raise ValueError(tr("Во время чтения версий база изменилась. Повторите синхронизацию."))
                if indexes is not None:
                    self.generations[name] = generation
            except PlatformFailure as exc:
                # Ошибку доступа или блокировки нельзя принять за отсутствие расширения.
                if not name or (exc.reason != "ExtensionNotFound" and not missing_extension(name, exc.output)):
                    raise
                state[name] = "missing"
                continue
            state[name] = index.version if index is not None else generation_version(generation)
            if indexes is not None:
                indexes[name] = index
        return state

    def file_hashes(self, name, activity, *, refresh=False, prepared=None):
        project = self.projects[name]
        if prepared is not None:
            return imported_hashes(project, self.folder, activity, prepared)
        if self.sources and not refresh and self.mode == "auto":
            # 文件索引初始化可能阻塞快照读取，先发布当前步骤供进度面板显示。
            if activity and self.check_only:
                activity.step(tr("Получение контрольных сумм исходников из кеша · {value}", {'value': project["label"]}))
            hashes = self.sources.snapshot(project, activity.control if activity else None)
            if hashes is not None:
                if activity:
                    activity.step(tr("Контрольные суммы файлов · {value} · SHA-256 · Потоков: {hash_threads}", {'value': format(project['label']), 'hash_threads': format(self.hash_threads)}))
                    activity.files(len(hashes), len(hashes), reused=len(hashes))
                return hashes
        return project_hashes(project, self.folder, activity, threads=self.hash_threads,
                              refresh=refresh or self.mode != "auto")

    def record(self, name, index, files=None):
        generation = self.generations.get(name)
        data = {"generationId": generation}
        if index is None:
            data["sourceUuid"] = self.source_uuids[name]
        else:
            data.update(version=index.version, dump=index.text)
            if index.configuration:
                data["sourceUuid"] = index.configuration[0].lower()
        if index is not None and index.version == "empty":
            # 空库的 ConfigVersions 不含根 UUID，仅复用已确认代次且属于本次导出的快照。
            uid = self.projects[name].get("sourceUuid")
            if not uid or not generation:
                return
            data["sourceUuid"] = uid
        data["files"] = files if files is not None else self.file_hashes(name, None)
        write_json(self.state_file(name), data)

    def prepare(self, targets, directory, activity, *, folder=None):
        plan = []
        execution = current_execution(self.base)
        ibsrv = execution.ibsrv
        for number, (name, path) in enumerate(targets):
            project = self.projects[name]
            if path != Path(project["path"]):
                raise ValueError(tr("Изменился путь проекта"))
            label = project["label"]
            previous = self.baselines[name]
            current = self.indexes.get(name)
            expected = self.review_generations.get(name) if self.review_accepted else None
            files = self.file_hashes(name, activity)
            if expected:
                # 等待用户确认期间，批处理连接无法锁定数据库。写入或推进快照前重新检查代次。
                if not self.check_generation(folder, self.inspection_base(), name, activity, expected):
                    previous = {}
                elif files == self.full_review_files.get(name):
                    self.migrate[name] = files
                    continue
            if name in self.matched_files:
                if files != self.matched_files[name]:
                    raise ValueError(tr("Проект изменился во время синхронизации. Повторите проверку."))
                self.migrate[name] = files
                continue
            if self.mode == "full":
                archive = FullPlan(tr("выбрано полное обновление"))
            elif name not in self.indexes:
                archive = FullPlan(tr("расширение отсутствует в базе"))
            elif current is None and not previous:
                # 旧快照没有索引，代次又未能确认，不能再用它计算增量。
                archive = FullPlan(tr("нет проверенной версии проекта для сравнения"))
            elif current is None:
                # 兼容旧快照。8.3 的扩展部分导入需要原索引，否则生成新索引时可能报告结构损坏。
                if not any(changed_files(previous["files"], files)):
                    activity.step(tr("{label} · Нет изменений", {'label': label}))
                    continue
                archive = module_plan(previous["files"], files) if ibsrv and not name else None
                if archive is None:
                    read_base = self.inspection_base()
                    current = self.read_index(folder, read_base, directory, number, name, label, activity)
                    if (not current.configuration or current.configuration[0].lower() != previous["sourceUuid"]
                            or generation_id(folder, read_base, name, activity, label) != previous["generationId"]):
                        raise ValueError(tr("Во время чтения версий база изменилась. Повторите синхронизацию."))
                    self.indexes[name] = current
                    archive = current.plan(path, previous["files"], files)
            elif current.version == "empty":
                if current is previous.get("index") and files == previous["files"]:
                    activity.step(tr("{label} · Нет изменений", {'label': label}))
                    continue
                archive = FullPlan(tr("конфигурация базы пуста"))
            elif not previous.get("version"):
                archive = FullPlan(tr("нет проверенной версии проекта для сравнения"))
            elif previous["version"] != current.version:
                archive = FullPlan(tr("версия в базе отличается от сохранённой"))
            else:
                archive = current.plan(path, previous["files"], files)
            if execution.ibcmd:
                archive = command_line_plan(archive)
            if isinstance(archive, PartialPlan):
                if not archive.files:
                    if previous.get("pendingApply"):
                        self.apply_steps[len(plan)] = name
                        plan.append(apply_step(name, label, execution.ibcmd))
                        self.migrate[name] = files
                        continue
                    activity.step(tr("{label} · Нет изменений", {'label': label}))
                    if ("index" not in previous or previous.get("legacy")
                            or self.generations.get(name) != previous.get("generationId")):
                        self.migrate[name] = files
                    continue
                self.partial[name] = archive
            elif self.events:
                # 在准备文件前记录原因，取消操作时进度标题不会保留在事件日志中。
                self.events.add("info", tr("1С"), tr("{label} · Полная загрузка", {'label': label}), archive.reason)
            if not name and self.body.get("mcpUpdate"):
                from database_update import precheck

                activity.database_update["stage"] = "precheck"
                changes = (rel for rel in changed_files(previous.get("files", {}), files) if rel in files)
                problems = precheck(path, changes)
                if problems:
                    activity.database_update["precheck"] = problems
                    raise ValueError("\n".join(f"{p['path']} · {p['property']} · {p['reason']}" for p in problems))
                activity.database_update["stage"] = "prepare"
            self.inputs[name] = files
            steps, result_dir = execution.upload(path, name, label, archive, files,
                                                 directory / f"project-{number}.zip", activity, current)
            if result_dir is not None:
                raw = checked(path / "Configuration.xml").read_bytes()
                cfg = ET.fromstring(raw).find("{*}Configuration")
                if cfg is None or not cfg.get("uuid") or sha256(raw).hexdigest() != files.get("Configuration.xml"):
                    raise ValueError(tr("Проект изменился во время синхронизации. Повторите проверку."))
                self.source_uuids[name] = cfg.get("uuid").lower()
                self.load_indexes[name] = result_dir
            if server_database.autonomous(self.base):
                self.load_steps[len(plan)] = name
            plan.extend(steps)
            self.apply_steps[len(plan) - 1] = name
        if not plan:
            activity.control.commit()
            for name, files in self.migrate.items():
                self.record(name, self.indexes[name], files)
        return plan

    def checkpoint(self, folder, base, activity):
        # XML 已经加载到主配置。等待期间只允许继续应用同一份配置。
        sources = {name: self.file_hashes(name, activity, refresh=True) for name in self.projects}
        with temporary_directory(prefix="bt-session-check-") as temp:
            state = self.inspect(folder, base, Path(temp), activity, tr("Сверка версий перед применением"))
        return state, sources

    def accept_review(self, review, activity):
        for name, files in self.review_files.items():
            self.baselines[name] = dict(version=self.indexes[name].version, files=files)
        # 只有用户选择继续更新时才读取完整导出。窗口关闭后临时目录即被删除。
        for name in self.review_full_dumps:
            if name not in self.review_files:
                source = review.targets[self.projects[name]["id"]][1]
                self.check_full_dump(name, source, activity)
        self.review_accepted = True

    def check_full_dump(self, name, source, activity):
        project = self.projects[name]
        config = self.indexes[name].configuration
        if not config:
            return
        activity.step(tr("Проверка совпадения · {value}", {"value": project["label"]}))
        stop = activity.control.stopped

        @localized
        def calculate(batch):
            result = {}
            for rel in batch:
                activity.control.check()
                result[rel] = file_digest(source / rel, stop)
            return result

        with ThreadPoolExecutor(max_workers=self.hash_threads, thread_name_prefix="sync-sha256") as pool:
            # Окно сравнения пропускает архивы поставщиков. Здесь нужен весь состав загрузки.
            incoming = inventory(source, full_copy=True, pool=pool, stop=stop)
            local = inventory(Path(project["path"]), full_copy=True, pool=pool, stop=stop)
            if incoming.keys() != local.keys() or any(info[0] != local[rel][0] for rel, info in incoming.items()):
                return
            if configuration_descriptor(source)[0].get("uuid") != config[0]:
                return
            activity.step(tr("Контрольные суммы выгрузки · {value} · SHA-256 · Потоков: {threads}",
                             {"value": project["label"], "threads": self.hash_threads}))
            names = list(incoming)
            del incoming, local
            width = min(32, max(1, len(names) // self.hash_threads))
            pending = [pool.submit(calculate, names[i:i + width]) for i in range(0, len(names), width)]
            hashes = {}
            for batch in as_completed(pending):
                hashes.update(batch.result())
                activity.files(len(hashes), len(names))
            self.full_review_files[name] = hashes

    def verify_review(self, folder, activity):
        # MCP 的用户确认可能跨越多轮对话。写入前重新读取版本，避免覆盖等待期间的改动。
        session = current_execution(self.base).session
        if not session or not session.alive() or self.base["kind"] != "file":
            with temporary_directory(prefix="bt-review-") as temp:
                actual = self.inspect(folder, self.inspection_base(), Path(temp), activity, tr("Проверка версий после решения"), {})
            if actual != self.review_versions:
                raise ValueError(tr("За время обсуждения база изменилась. Повторите обновление."))
        for name, expected in self.review_hashes.items():
            if self.file_hashes(name, activity) != expected:
                raise ValueError(tr("За время обсуждения проект изменился. Повторите обновление."))

    def compare_only(self, folder, base, activity):
        (name, project), = self.projects.items()
        review = Comparison(self.revision, "")
        review.set_title(tr.mark("База · {value}"), {"value": base["name"]})
        try:
            source = review.folder / "full"
            self.export_for_review(folder, base, name, source, activity)
            activity.done += 1
            activity.step(tr("Сравнение файлов · {value}", {'value': project["label"]}))
            review.compare(project, source, baseline=self.saved(name).get("files") or None, progress=activity.files,
                           database=True, stop=activity.control.stopped)
            if review.other and versions(source) == "empty":
                # 1С выдаёт пустой конфигурации новый UUID при каждой выгрузке.
                review.other = dict(name="", text=tr("Конфигурация в базе пуста. Проект и база не изменены."))
            if review.rows:
                review.update = self
                return review
        except Exception:
            review.close()
            raise
        review.close()

    def export_for_review(self, folder, base, name, source, activity):
        execution = current_execution(base)
        session = execution.session
        autonomous = execution.ibcmd
        command = "ibcmd config export" if autonomous else "1cv8 DESIGNER /DumpConfigToFiles"
        if session:
            command = session.label + " · config dump-config-to-files"
        activity.step(tr("Выгрузка для сравнения · {value}", {'value': (self.projects[name]["label"])}), command)
        with count_export(activity, source, self.baselines.get(name)):
            export(folder, base, source, extension=name, on_return=activity.returned)

    def incoming_source(self, folder, base, review, number, name, activity):
        previous = self.baselines[name].get("index")
        current = self.indexes[name]
        source = review.folder / f"full-{number}"
        if not source.is_dir() and previous and self.mode == "auto" and self.generations.get(name):
            partial = review.folder / f"index-{number}"
            execution = current_execution(base)
            source_files = self.baselines[name].get("files")
            paths = selected_files(partial, previous, current, designer=not execution.ibsrv and not execution.ibcmd,
                                   stop=activity.control.stopped, project=Path(self.projects[name]["path"]),
                                   baseline=source_files)
            if isinstance(paths, Incomplete) and execution.ibsrv and (scope := selection(previous, current)):
                # 部分平台只导出对象描述而省略关联文件，按元数据名补取后重新验证闭包。
                activity.step(tr("{value} · Выгрузка объектов", {'value': (self.projects[name]["label"])}),
                              execution.session.label + " · config dump-config-to-files --list-file")
                with count_export(activity, partial):
                    export_objects(folder, base, partial, name, scope.objects, activity.returned)
                paths = selected_files(partial, previous, current, project=Path(self.projects[name]["path"]),
                                       baseline=source_files)
                if isinstance(paths, Incomplete):
                    # Запрос не дополнил ответ: дальше только полная выгрузка.
                    paths = None
            if paths and not name and RULES not in paths:
                root = Path(self.projects[name]["path"])
                raw = read(root, RULES)
                tracked = any(row[0] == current.configuration[1] + ".ParentConfigurations"
                              for row in current.rows.values())
                mismatch = (raw is not None) != tracked and raw not in NO_DELIVERIES
                if mismatch or not matches_snapshot(raw, self.baselines[name].get("files")):
                    paths = None
            if paths:
                proof = partial, paths, self.baselines[name]["files"], activity.control.stopped
                paths = paths | emptied_modules(*proof) | missing_files(*proof)
                activity.step(tr("{value} · Входящие изменения · файлов {str}", {'value': (self.projects[name]["label"]), 'str': (str(len(paths)))}))
                return partial, paths
        if not source.is_dir():
            self.export_for_review(folder, base, name, source, activity)
        if versions(source) != current.version:
            raise ValueError(tr("Во время выгрузки база изменилась. Повторите обновление."))
        return source, None

    def check_generation(self, folder, base, name, activity, expected):
        label = tr("Проверка совпадения · {value}", {"value": self.projects[name]["label"]})
        # 首次同步没有快照，verify_review 只读索引，可能将内存中的代次置空。
        actual = generation_id(folder, base, name, activity, label)
        if not actual:
            self.generations[name] = None
            return False
        if actual != expected:
            raise ValueError(tr("Во время сравнения база изменилась. Повторите синхронизацию."))
        self.generations[name] = expected
        return True

    def match_unchanged(self, folder, base, scopes, compared, activity):
        # 仅在比较没有差异时复用已核对的文件，不能在用户确认前自动写入项目。
        if self.mode != "auto":
            return
        for name, paths in scopes.items():
            saved = self.baselines[name]
            previous = saved.get("index")
            current = self.indexes[name]
            generation = self.generations.get(name)
            if not generation:
                continue
            if previous:
                # Удалённые в базе записи видны только при полном сравнении, частичная выгрузка о них молчит.
                if previous.configuration != current.configuration or paths and previous.removed_from(current):
                    continue
            elif saved and (not current.configuration or saved.get("sourceUuid") != current.configuration[0].lower()):
                continue
            files = self.file_hashes(name, activity)
            received = self.review_files.get(name, compared.get(name))
            same = files == saved.get("files") or files == received
            if not same and not (paths and all(files.get(rel) == received.get(rel) for rel in paths)):
                continue
            if not self.check_generation(folder, base, name, activity, generation):
                raise ValueError(tr("Во время сравнения база изменилась. Повторите синхронизацию."))
            if same:
                self.matched_files[name] = files
            else:
                # 仅合并到项目后还有独立的本地改动。入站文件逐字节相同且代次稳定时，
                # 以本次数据库内容计算差集，否则旧版本会触发整库上传。
                self.baselines[name] = dict(version=current.version, files=received)

    def debug_status(self, folder, base, activity):
        """Read the same snapshots and live versions as an update, without publishing a baseline."""
        activity.step(tr("Чтение данных последней синхронизации"))
        self.baselines = {name: self.saved(name) for name in self.projects}
        for name, project in self.projects.items():
            saved = self.baselines[name]
            if saved.get("pendingApply"):
                reason = tr("Загружено, но не применено к базе")
            elif not confirmed(saved):
                reason = tr("Нет подтверждённой синхронизации с базой.")
            elif any(changed_files(saved["files"], self.file_hashes(name, activity))):
                reason = tr("Исходники изменились после обновления базы.")
            else:
                continue
            activity.total = activity.completed = 1
            return project["label"] + " · " + reason
        activity.done = 1
        activity.step(tr("Сверка версий базы"))
        with temporary_directory(prefix="bt-debug-check-") as temp:
            versions = self.inspect(folder, base, Path(temp), activity, indexes=self.indexes, status_only=True)
        for name, version in versions.items():
            saved = self.baselines[name]
            if version != saved["version"] or (version == "empty" and self.indexes[name] is not saved["index"]):
                return tr("{value} · Версия конфигурации в базе изменилась.", {'value': (self.projects[name]["label"])})
        return ""

    def before(self, folder, base, activity):
        review = Comparison(self.revision, "")
        review.set_title(tr.mark("База · {value}"), {"value": base["name"]})
        try:
            self.baselines = {name: self.saved(name) for name in self.projects}
            state = self.inspect(folder, base, review.folder, activity, indexes=self.indexes)
            alerts = []
            scopes = {}
            compared = {}
            for number, (name, project) in enumerate(self.projects.items()):
                saved = self.baselines[name]
                prior = saved.get("version")
                pending = bool(saved.get("pendingApply"))
                previous = saved.get("previous", {})
                if pending and state[name] in ("empty", "missing"):
                    self.pending_file(name).unlink(missing_ok=True)
                    alerts.append(project["label"] + " · " + tr("Загруженных изменений больше нет в базе."))
                    continue
                if pending and previous.get("version") == state[name] and previous["files"] != saved["files"]:
                    # Восстановили снимок до загрузки. Отличия проекта снова исходящие.
                    self.pending_file(name).unlink(missing_ok=True)
                    self.baselines[name] = previous
                    activity.step(project["label"] + " · " + tr("В базе прежняя версия. Сверяем проект с сохранённой версией"))
                    continue
                if prior == state[name] and (prior not in ("empty", "missing")
                        or (prior == "empty" and self.indexes[name] is saved.get("index"))):
                    continue
                if state[name] in ("empty", "missing"):
                    if prior:
                        alerts.append(
                            project["label"] + " · " + (tr("расширение удалено") if name else tr("база очищена"))
                        )
                    continue
                if saved.get("index"):
                    delta = saved["index"].differences(self.indexes[name])
                    activity.step(tr("{value} · Изменено записей в базе — {str}", {'value': project["label"], 'str': (str(len(delta)))}))
                source, paths = self.incoming_source(folder, base, review, number, name, activity)
                if not pending:
                    scopes[name] = paths
                if paths:
                    # 确认后只在内存中合成数据库一侧的基线，不能提前提交合并结果。
                    self.review_files[name] = {rel: value for rel, value in saved["files"].items() if rel not in paths} | {
                        rel: file_digest(source / rel, activity.control.stopped) for rel in paths if (source / rel).is_file()
                    }
                elif (pending and not saved["files"]) or (not pending and self.mode == "auto" and self.generations.get(name)):
                    # Если полное сравнение не найдёт отличий, проект с этими суммами равен базе.
                    compared[name] = self.file_hashes(name, activity)
                activity.step(tr("Сравнение файлов · {value}", {'value': project["label"]}))
                count = len(review.rows)
                known_load = pending and bool(saved["files"])
                review.compare(project, source, baseline=saved.get("files") if prior or known_load else None,
                               progress=activity.files, only=paths, database=True, stop=activity.control.stopped,
                               skip_local=known_load)
                if pending and len(review.rows) == count:
                    # Загрузка подтверждена выгрузкой. Считаем только новые правки проекта.
                    if not known_load:
                        saved["files"] = compared[name]
                    saved.update(version=state[name], index=self.indexes[name])
            if not review.rows and not alerts:
                self.match_unchanged(folder, base, scopes, compared, activity)
                return None
            # The decision resumes the whole batch, including its initially unchanged projects.
            if self.mode == "auto":
                # 没有传入改动的扩展也可能要装载本地改动，等待期间同事的修改不能被覆盖。
                self.review_generations = {name: generation for name, generation in self.generations.items() if generation}
                # 只有比较过的项目才有完整导出目录。
                self.review_full_dumps = {name for name, paths in scopes.items()
                                          if not paths and self.generations.get(name)}
            if self.body.get("verifyReview"):
                self.review_versions = state
                self.review_hashes = {name: self.file_hashes(name, activity) for name in self.projects}
            for name, project in self.projects.items():
                # 先确认确有入站差异，再补充同批次的本地改动；完整比较已包含两侧。
                saved = self.baselines[name]
                untouched = project["id"] not in review.targets or saved.get("pendingApply")
                if (self.mode == "auto" and saved.get("files") is not None
                        and (scopes.get(name) or (untouched and saved.get("version") == state[name]))):
                    files = self.review_hashes[name] if self.body.get("verifyReview") else self.file_hashes(name, activity)
                    review.show_outgoing(project, saved["files"], files, scopes.get(name, set()))
            review.update = self
            review.alerts = alerts
            return review
        finally:
            if not review.update:
                review.close()

    def after(self, folder, base, activity):
        with temporary_directory(prefix="bt-sync-") as temp:
            indexes = {}
            state = self.inspect(folder, base, Path(temp), activity, tr("Чтение версий после загрузки"), indexes, after=True)
            for name in self.projects:
                if state[name] == "missing" or (state[name] == "empty" and
                        (name in self.inputs or indexes[name] is not self.baselines[name].get("index"))):
                    raise ValueError(tr("Платформа не подтвердила обновление конфигурации"))
                if name in self.partial and name in self.load_indexes:
                    # Агент уже вернул индекс этой загрузки, новых запросов к базе нет.
                    self.partial[name].verify_added(indexes[name])
                elif name in self.partial and indexes[name] is not None:
                    if self.indexes[name] is not None:
                        self.indexes[name].verify_partial(self.partial[name], indexes[name])
                    else:
                        # 提交前只有代次。若提交后读不到代次，用新索引确认根和所有独立模块。
                        current = indexes[name]
                        if not current.configuration or current.configuration[0].lower() != self.source_uuids[name]:
                            raise ValueError(tr("Платформа не подтвердила загрузку модулей. Повторите сравнение."))
                        self.partial[name].verify_added(current)
                if name not in self.inputs:
                    previous = self.indexes[name]
                    expected = previous.version if previous is not None else self.baselines[name]["version"]
                    if expected != state[name]:
                        raise ValueError(tr("Во время загрузки изменился другой проект в базе. Повторите сравнение."))
            activity.control.commit()
            for name, files in (self.inputs | self.migrate).items():
                self.record(name, indexes[name], files)
