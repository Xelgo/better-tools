"""Inspect every target before loading XML and keep synchronization state in the workspace."""

import json
import os
from storage import temporary_directory
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET

from incremental import FullPlan, PartialPlan, VersionIndex, zip_steps
from incoming import selected_files
from merge_support import RULES, matches_snapshot
from metadata_merge import Comparison, read
from platform1c import command_connection, extension_name, update_targets
from process_log import PlatformFailure
from platform_session import active_session
from project_setup import export, export_delta, extension_changes, generation_id
from storage import checked, write_json
from sync_hashes import file_digest, project_hashes
from workspace_mcp import DEFAULT_HASH_THREADS


def versions(path):
    return VersionIndex.read(path).version


def missing_extension(name, message):
    text = message.casefold().replace('"', "").replace("'", "")
    return any(value in text for value in (
        f"расширение {name.casefold()} не найдено", f"extension {name.casefold()} not found",
        f"расширение конфигурации {name.casefold()} не найдено",
        f"расширение конфигурации с указанным именем не найдено: {name.casefold()}",
    ))


def database_address(base):
    if base["kind"] == "file":
        return ("file", os.path.normcase(os.path.realpath(base["folder"])))
    return ("server", base["server"].casefold(), base["ref"].casefold())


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
        self.connection = self.connection_session = None
        self.hash_threads = getattr(workspace, "hash_threads", DEFAULT_HASH_THREADS)
        self.projects = {}
        self.baselines = {}
        self.indexes = {}
        self.generations = {}
        self.matched_files = {}
        self.review_files = {}
        self.inputs = {}
        self.migrate = {}
        self.partial = {}
        self.revision = workspace.state["revision"]
        self.mode = body.get("syncMode", "auto")
        self.check_only = body.get("checkOnly") is True
        ids = update_targets(app, body)
        for p in projects:
            if p["id"] in ids:
                name = extension_name(Path(p["path"])) if p["kind"] == "extension" else ""
                self.projects[name] = p

    def state_file(self, name):
        identity = [*database_address(self.base), name.casefold()]
        return checked(self.folder / (sha256(json.dumps(identity).encode()).hexdigest() + ".json"))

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

    def saved(self, name):
        try:
            path = self.state_file(name)
            if not path.is_file():
                path = checked(self.previous_folder / path.name)
            legacy = not path.is_file()
            saved = json.loads((self.legacy_file(name) if legacy else path).read_text("utf8"))
            if not isinstance(saved, dict) or not isinstance(saved.get("files"), dict):
                return {}
            text = saved.get("dump")
            if text:
                index = VersionIndex(text)
                if index.version != saved.get("version"):
                    return {}
                cfg = ET.parse(checked(Path(self.projects[name]["path"]) / "Configuration.xml")).find("{*}Configuration")
                if cfg is None or (index.configuration and cfg.get("uuid") != index.configuration[0]):
                    return {}
                if index.version == "empty" and (not saved.get("sourceUuid")
                        or saved["sourceUuid"] != cfg.get("uuid", "").lower()):
                    return {}
                saved["index"] = index
            if legacy:
                saved["legacy"] = True
            return saved
        except (FileNotFoundError, ValueError, TypeError, ET.ParseError):
            return {}

    def read_delta(self, folder, base, out, number, name, label, previous, activity):
        dest = out / f"index-{number}"
        callback = activity.returned if activity else None
        session = active_session(base)
        autonomous = base.get("useStandalone") and not session
        if activity:
            command = "ibcmd config export --base" if autonomous else "1cv8 DESIGNER /DumpConfigToFiles -update"
            if session:
                command = session.label + " · config dump-config-to-files --update"
            activity.step(label + " · Выгрузка изменений", command)
        try:
            export_delta(folder, base, dest, name, previous.text, callback)
        except PlatformFailure as error:
            # 恢复数据库后旧索引可能不再适用；锁定和权限错误必须直接返回。
            reason = error.output.casefold()
            if not any(msg in reason for msg in ("требуется экспортировать конфигурацию полностью",
                    "необходимо выполнить полную выгрузку", "full export is required", "full dump is required",
                    "configuration must be exported in full")):
                raise
        else:
            if (dest / "ConfigDumpInfo.xml").is_file():
                return VersionIndex.read(dest)
        full = out / f"full-{number}"
        if activity:
            command = "ibcmd config export" if autonomous else "1cv8 DESIGNER /DumpConfigToFiles"
            if session:
                command = session.label + " · config dump-config-to-files"
            activity.step(label + " · Требуется полная выгрузка для сверки", command)
        export(folder, base, full, extension=name, on_return=callback)
        return VersionIndex.read(full)

    def inspect(self, folder, base, out, activity=None, phase="Проверка изменений базы", indexes=None, *, after=False):
        state = {}
        session = active_session(base)
        autonomous = base.get("useStandalone") and not session
        callback = activity.returned if activity else None
        for number, (name, project) in enumerate(self.projects.items()):
            label = phase + " · " + project["label"]
            dest = out / f"index-{number}"
            previous = self.baselines.get(name, {}).get("index")
            index = None
            try:
                use_generation = indexes is not None and (after or previous is not None)
                generation = generation_id(folder, base, name, activity, label) if use_generation else None
                if ((not after or name not in self.inputs) and generation and generation == self.baselines[name].get("generationId")
                        and previous is not None):
                    index = previous
                elif session and session.autonomous:
                    # SSH-шлюз ibsrv выгружает полный XML даже с флагом чтения только индекса.
                    # Сохраняем одну выгрузку и для чтения версий, и для возможного сравнения.
                    target = out / f"full-{number}"
                    if activity:
                        activity.step(label + " · Выгрузка для чтения версий",
                                      session.label + " · config dump-config-to-files" + (" --extension" if name else ""))
                    export(folder, base, target, extension=name, on_return=callback)
                    index = VersionIndex.read(target)
                elif (generation and previous and previous.version != "empty"
                      and self.mode == "auto" and self.baselines[name].get("generationId")
                      and (not after or (name and not autonomous and name in self.partial))):
                    index = self.read_delta(folder, base, out, number, name, label, previous, activity)
                elif not name or autonomous:
                    if activity:
                        command = ("ibcmd config export info" if autonomous
                                   else "1cv8 DESIGNER /DumpConfigToFiles -ConfigDumpInfoOnly")
                        if session:
                            command = session.label + " · config dump-config-to-files --config-dump-info-only"
                        activity.step(label, command + (" --extension" if name else ""))
                    export(folder, base, dest, index=True, extension=name, on_return=callback)
                    index = VersionIndex.read(dest)
                else:
                    if previous:
                        if activity:
                            command = (session.label + " · config dump-config-to-files --get-changes --extension"
                                       if session else "1cv8 DESIGNER /DumpConfigToFiles -GetChanges -Extension")
                            activity.step(label, command)
                        if extension_changes(folder, base, dest, name, previous.text, callback) == "":
                            index = previous
                    if index is None:
                        target = out / f"full-{number}"
                        if activity:
                            command = (session.label + " · config dump-config-to-files --extension"
                                       if session else "1cv8 DESIGNER /DumpConfigToFiles -Extension")
                            activity.step(label + " · Выгрузка расширения", command)
                        export(folder, base, target, extension=name, on_return=callback)
                        index = VersionIndex.read(target)
                if generation and index is not previous:
                    if generation_id(folder, base, name, activity, label + " · Сверка") != generation:
                        raise ValueError("Во время чтения версий база изменилась. Повторите синхронизацию.")
                if indexes is not None:
                    self.generations[name] = generation
            except PlatformFailure as exc:
                # Ошибку доступа или блокировки нельзя принять за отсутствие расширения.
                if not name or (exc.reason != "ExtensionNotFound" and not missing_extension(name, exc.output)):
                    raise
                state[name] = "missing"
                continue
            state[name] = index.version
            if indexes is not None:
                indexes[name] = index
        return state

    def file_hashes(self, name, activity, *, refresh=False):
        project = self.projects[name]
        if self.sources and not refresh and self.mode == "auto":
            hashes = self.sources.snapshot(project, activity.control if activity else None)
            if hashes is not None:
                if activity:
                    activity.step(f"Контрольные суммы файлов · {project['label']} · SHA-256 · Потоков: {self.hash_threads}")
                    activity.files(len(hashes), len(hashes), reused=len(hashes))
                return hashes
        return project_hashes(project, self.folder, activity, threads=self.hash_threads,
                              refresh=refresh or self.mode != "auto")

    def record(self, name, index, files=None):
        generation = self.generations.get(name)
        data = {"version": index.version, "dump": index.text, "generationId": generation}
        if index.version == "empty":
            # 空库的 ConfigVersions 不含根 UUID，仅复用已确认代次且属于本次导出的快照。
            uid = self.projects[name].get("sourceUuid")
            if not uid or not generation:
                return
            data["sourceUuid"] = uid
        data["files"] = files if files is not None else self.file_hashes(name, None)
        write_json(self.state_file(name), data)

    def prepare(self, targets, directory, activity):
        plan = []
        for number, (name, path) in enumerate(targets):
            project = self.projects[name]
            if path != Path(project["path"]):
                raise ValueError("Изменился путь проекта")
            label = project["label"]
            previous = self.baselines[name]
            current = self.indexes.get(name)
            files = self.file_hashes(name, activity)
            if name in self.matched_files:
                if files != self.matched_files[name]:
                    raise ValueError("Проект изменился во время синхронизации. Повторите проверку.")
                self.migrate[name] = files
                continue
            if self.mode == "full":
                archive = FullPlan("выбрано полное обновление")
            elif current is None:
                archive = FullPlan("расширение отсутствует в базе")
            elif current.version == "empty":
                if current is previous.get("index") and files == previous["files"]:
                    activity.step(label + " · Нет изменений")
                    continue
                archive = FullPlan("конфигурация базы пуста")
            elif not previous.get("version"):
                archive = FullPlan("нет подтверждённого снимка проекта")
            elif previous["version"] != current.version:
                archive = FullPlan("версии базы и сохранённого снимка различаются")
            else:
                archive = current.plan(path, previous["files"], files)
            if isinstance(archive, PartialPlan):
                if not archive.files:
                    activity.step(label + " · Нет изменений")
                    if ("index" not in previous or previous.get("legacy")
                            or self.generations.get(name) != previous.get("generationId")):
                        self.migrate[name] = files
                    continue
                self.partial[name] = archive
            self.inputs[name] = files
            session = active_session(self.base)
            autonomous = self.base.get("useStandalone") and not session
            plan.extend(zip_steps(path, name, label, archive, files, autonomous,
                                  directory / f"project-{number}.zip", activity,
                                  agent=bool(session)))
        if not plan:
            activity.control.commit()
            for name, files in self.migrate.items():
                self.record(name, self.indexes[name], files)
        return plan

    def checkpoint(self, folder, base, activity):
        # XML 已经加载到主配置。等待期间只允许继续应用同一份配置。
        sources = {name: self.file_hashes(name, activity, refresh=True) for name in self.projects}
        with temporary_directory(prefix="bt-session-check-") as temp:
            state = self.inspect(folder, base, Path(temp), activity, "Сверка версий перед применением")
        return state, sources

    def accept_review(self):
        # 代理在比较与上传之间持有数据库，直接沿用本次索引及已核对的增量文件。
        for name, files in self.review_files.items():
            self.baselines[name] = dict(version=self.indexes[name].version, files=files)

    def verify_review(self, folder, activity):
        # MCP 的用户确认可能跨越多轮对话。写入前重新读取版本，避免覆盖等待期间的改动。
        session = active_session(self.base)
        if not session or not session.alive() or self.base["kind"] != "file":
            with temporary_directory(prefix="bt-review-") as temp:
                actual = self.inspect(folder, self.base, Path(temp), activity, "Проверка версий после решения")
            if actual != self.review_versions:
                raise ValueError("За время обсуждения база изменилась. Повторите обновление.")
        for name, expected in self.review_hashes.items():
            if self.file_hashes(name, activity) != expected:
                raise ValueError("За время обсуждения проект изменился. Повторите обновление.")

    def compare_only(self, folder, base, activity):
        (name, project), = self.projects.items()
        review = Comparison(self.revision, "База · " + base["name"])
        try:
            source = review.folder / "full"
            self.export_for_review(folder, base, name, source, activity)
            activity.done += 1
            activity.step("Сравнение файлов · " + project["label"])
            review.compare(project, source, baseline=self.saved(name).get("files"), progress=activity.files,
                           database=True, stop=activity.control.stopped)
            if review.rows:
                review.update = self
                return review
        except Exception:
            review.close()
            raise
        review.close()

    def export_for_review(self, folder, base, name, source, activity):
        session = active_session(base)
        autonomous = base.get("useStandalone") and not session
        command = "ibcmd config export" if autonomous else "1cv8 DESIGNER /DumpConfigToFiles"
        if session:
            command = session.label + " · config dump-config-to-files"
        activity.step("Выгрузка для сравнения · " + self.projects[name]["label"], command)
        export(folder, base, source, extension=name, on_return=activity.returned)

    def incoming_source(self, folder, base, review, number, name, activity):
        previous = self.baselines[name].get("index")
        current = self.indexes[name]
        source = review.folder / f"full-{number}"
        if not source.is_dir() and previous and self.mode == "auto" and self.generations.get(name):
            partial = review.folder / f"index-{number}"
            paths = selected_files(partial, previous, current)
            if paths and not name and RULES not in paths:
                root = Path(self.projects[name]["path"])
                raw = read(root, RULES)
                tracked = any(row[0] == current.configuration[1] + ".ParentConfigurations"
                              for row in current.rows.values())
                if ((raw is not None) != tracked
                        or not matches_snapshot(raw, self.baselines[name].get("files"))):
                    paths = None
            if paths:
                activity.step(self.projects[name]["label"] + " · Входящие изменения · файлов " + str(len(paths)))
                return partial, paths
        if not source.is_dir():
            self.export_for_review(folder, base, name, source, activity)
        if versions(source) != current.version:
            raise ValueError("Во время выгрузки база изменилась. Повторите обновление.")
        return source, None

    def match_unchanged(self, folder, base, scopes, activity):
        # 仅在比较没有差异时复用已核对的文件，不能在用户确认前自动写入项目。
        if self.mode != "auto":
            return
        for name, paths in scopes.items():
            saved = self.baselines[name]
            previous = saved.get("index")
            current = self.indexes[name]
            generation = self.generations.get(name)
            if (not previous or not generation or previous.configuration != current.configuration
                    or previous.removed_from(current)):
                continue
            files = self.file_hashes(name, activity)
            received = self.review_files.get(name)
            same = files == saved["files"] or files == received
            if not same and not (paths and all(files.get(rel) == received[rel] for rel in paths)):
                continue
            label = "Проверка совпадения · " + self.projects[name]["label"]
            if generation_id(folder, base, name, activity, label) != generation:
                raise ValueError("Во время сравнения база изменилась. Повторите синхронизацию.")
            if same:
                self.matched_files[name] = files
            else:
                # 仅合并到项目后还有独立的本地改动。入站文件逐字节相同且代次稳定时，
                # 以本次数据库内容计算差集，否则旧版本会触发整库上传。
                self.baselines[name] = dict(version=current.version, files=received)

    def debug_status(self, folder, base, activity):
        """Read the same snapshots and live versions as an update, without publishing a baseline."""
        self.baselines = {name: self.saved(name) for name in self.projects}
        for name, project in self.projects.items():
            saved = self.baselines[name]
            if not saved.get("index"):
                return project["label"] + " · Нет подтверждённой синхронизации с базой."
            if self.file_hashes(name, activity) != saved["files"]:
                return project["label"] + " · Исходники изменились после обновления базы."
        with temporary_directory(prefix="bt-debug-check-") as temp:
            versions = self.inspect(folder, base, Path(temp), activity, indexes=self.indexes)
        for name, version in versions.items():
            saved = self.baselines[name]
            if version != saved["version"] or (version == "empty" and self.indexes[name] is not saved["index"]):
                return self.projects[name]["label"] + " · Версия конфигурации в базе изменилась."
        return ""

    def before(self, folder, base, activity):
        review = Comparison(self.revision, "База · " + base["name"])
        try:
            self.baselines = {name: self.saved(name) for name in self.projects}
            state = self.inspect(folder, base, review.folder, activity, indexes=self.indexes)
            alerts = []
            scopes = {}
            for number, (name, project) in enumerate(self.projects.items()):
                saved = self.baselines[name]
                prior = saved.get("version")
                if prior == state[name] and (prior not in ("empty", "missing")
                        or (prior == "empty" and self.indexes[name] is saved.get("index"))):
                    continue
                if state[name] in ("empty", "missing"):
                    if prior:
                        alerts.append(
                            project["label"] + " · " + ("расширение удалено" if name else "база очищена")
                        )
                    continue
                if saved.get("index"):
                    delta = saved["index"].differences(self.indexes[name])
                    activity.step(project["label"] + " · Изменено записей в базе — " + str(len(delta)))
                source, paths = self.incoming_source(folder, base, review, number, name, activity)
                scopes[name] = paths
                if paths:
                    # 确认后只在内存中合成数据库一侧的基线，不能提前提交合并结果。
                    self.review_files[name] = saved["files"] | {
                        rel: file_digest(source / rel, activity.control.stopped) for rel in paths
                    }
                activity.step("Сравнение файлов · " + project["label"])
                review.compare(project, source, baseline=saved.get("files") if prior else None,
                               progress=activity.files, only=paths, database=True, stop=activity.control.stopped)
            if not review.rows and not alerts:
                self.match_unchanged(folder, base, scopes, activity)
                return None
            # The decision resumes the whole batch, including its initially unchanged projects.
            if self.body.get("verifyReview"):
                self.review_versions = state
                self.review_hashes = {name: self.file_hashes(name, activity) for name in self.projects}
            for name, project in self.projects.items():
                # 先确认确有入站差异，再补充同批次的本地改动；完整比较已包含两侧。
                untouched = project["id"] not in review.targets
                saved = self.baselines[name]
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
            state = self.inspect(folder, base, Path(temp), activity, "Чтение версий после загрузки", indexes, after=True)
            for name in self.projects:
                if state[name] == "missing" or (state[name] == "empty" and
                        (name in self.inputs or indexes[name] is not self.baselines[name].get("index"))):
                    raise ValueError("Платформа не подтвердила обновление конфигурации")
                if name in self.partial:
                    self.indexes[name].verify_partial(self.partial[name], indexes[name])
                if name not in self.inputs and self.indexes[name].version != state[name]:
                    raise ValueError("Во время загрузки изменился другой проект в базе. Повторите сравнение.")
            activity.control.commit()
            for name, files in (self.inputs | self.migrate).items():
                self.record(name, indexes[name], files)
