"""Copy one registered Designer dump into a local worktree under Workspace.writer."""

from language import localized, tr
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import file_digest, sha256
import os
from pathlib import Path
import re
import shutil
import stat
from uuid import uuid4
import threading

from project_removal import protected_paths
from source_git import git_read, repository_address
from sources import (EXTERNAL_FOLDER, configuration_descriptor, external_descriptor, external_folder,
                     external_member, linked)
from storage import checked, is_service_path, move_verified, prepare_source, temporary_directory


RULES = {
    ".gitignore": b"ConfigDumpInfo.xml\nDumpFilesIndex.txt\n**/.BetterTools/\n**/.metadata/BetterTools/\n**/.build/BetterTools/\n**/.better-tools/logs/\n"
                  b"bin/*.epf\nbin/*.erf\n*.1CD\n*.1cd\n",
    ".gitattributes": b"* -text\n*.bin binary\n*.cf binary\n*.png binary\n*.jpg binary\n",
}


def project_folder(project):
    path = Path(project["path"])
    return path.parent if project["kind"] == "external" else path


def repository(folder):
    return repository_paths(folder)[0]


def repository_paths(folder):
    # Avoid starting Git for every unrelated local project on workspace refresh.
    if any((p / ".git").exists() for p in (folder, *folder.parents)):
        paths = git_read(folder, "--no-optional-locks", "rev-parse", "--show-toplevel", "--absolute-git-dir")
        root, directory = paths.decode("utf8").splitlines()
        return Path(root).resolve(strict=True), Path(directory)
    return None, None


def validate_path(path):
    if (not path.is_absolute() or path == path.parent or is_service_path(path)
            or any(p.lower() == ".git" or p in (".", "..") or p.endswith((" ", "."))
                   or not p.isprintable() or re.search(r'[\\/:*?"<>|]', p)
                   or getattr(os.path, "isreserved", lambda _: False)(p) for p in path.parts[1:])
            or path.resolve() != path):
        raise ValueError(tr("Укажите безопасный путь без ссылок, .git и переходов в родительскую папку."))


def destination(project, body, run):
    source = project_folder(project)
    if repository(checked(source)):
        raise ValueError(tr("Проект уже находится в Git. Обновите рабочую область."))
    root = Path(body["root"])
    sub = Path(body["folder"])
    if sub.anchor or not sub.parts or body["mode"] not in ("new", "existing"):
        raise ValueError(tr("Укажите относительную папку проекта в репозитории."))
    target = root / sub
    validate_path(root)
    validate_path(target)
    if target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError(tr("Выберите папку за пределами исходного проекта."))
    if target.exists() or target.is_symlink():
        raise ValueError(tr("Целевая папка уже существует. Укажите новую папку проекта."))
    if body["mode"] == "new":
        if repository(root if root.exists() else root.parent) or (root.exists() and any(root.iterdir())):
            raise ValueError(tr("Для нового репозитория нужна пустая или новая папка вне Git."))
    else:
        if not root.is_dir() or repository(root) != root:
            raise ValueError(tr("Выберите корень существующего рабочего дерева Git."))
        if any((p / ".git").exists() for p in target.parents if p != root and p.is_relative_to(root)):
            raise ValueError(tr("Папка находится в другом рабочем дереве."))
        if run(root, ["ls-files", "-z", "--", sub.as_posix()]):
            raise ValueError(tr("В индексе Git уже есть файлы по этому пути."))
    return root, target


def validate_source(workspace, project, body):
    path = Path(project["path"])
    source = project_folder(project)
    validate_path(source)
    state = workspace.state
    if body.get("source") != str(source):
        raise ValueError(tr("Подтвердите перенос всей папки проекта."))
    if source == Path(state["workspacePath"]):
        raise ValueError(tr("Это корень открытой рабочей области. Для переноса нужна отдельная папка проекта."))
    members = set()
    if project["kind"] == EXTERNAL_FOLDER:
        external_folder(source)
        for row in state["projects"]:
            if row.get("externalFolder") != project["id"]:
                continue
            obj = external_descriptor(external_member(source, Path(row["path"])))
            if row["kind"] != "external" or row.get("sourceUuid", "") != obj.get("uuid", "").lower():
                raise ValueError(tr("UUID проекта изменился. Проверьте исходники."))
            members.add(row["id"])
    protected = [workspace.home, Path.home(), Path.home() / "Documents", Path.home() / "Desktop",
                 Path(__file__).resolve(), *protected_paths(state, project, workspace.index, moving=members)]
    if any(p.resolve().is_relative_to(source) for p in protected):
        raise ValueError(tr("В папке есть другая рабочая область, проект, исходный файл или база. Перенос остановлен."))
    if project["kind"] == EXTERNAL_FOLDER:
        return source
    if project["kind"] == "external":
        obj = external_descriptor(checked(path))
        if any(p != path for p in source.glob("*.xml")):
            raise ValueError(tr("Для внешней обработки или отчёта нужна отдельная папка с одним корневым XML."))
    else:
        obj, extension = configuration_descriptor(path)
        if extension != (project["kind"] == "extension"):
            raise ValueError(tr("Вид выгрузки изменился. Проверьте проект."))
    if project.get("sourceUuid") and project["sourceUuid"] != obj.get("uuid", "").lower():
        raise ValueError(tr("UUID проекта изменился. Проверьте исходники."))
    return source


def stamp(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns


def manifest(root, check):
    """Parent-first inventory, including empty directories and hidden project data."""
    files, folders = {}, {"": stamp(root.stat())}
    pending = [root]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                check()
                path = Path(entry.path)
                name = entry.name.lower()
                info = path.lstat()  # Windows DirEntry.stat omits the volume and file identifiers.
                if linked(entry):
                    raise ValueError(tr("Перенос остановлен. Обнаружена ссылка · {path}", {'path': format(path)}))
                if name.startswith(".bt-removing-") and is_service_path(Path(name)):
                    raise ValueError(tr("Осталась служебная копия 1С. Проверьте рабочую область · {path}", {"path": str(path)}))
                if name == ".git":
                    raise ValueError(tr("Обнаружен вложенный репозиторий Git · {path}", {'path': format(path)}))
                if name.endswith(".1cd"):
                    raise ValueError(tr("В папке проекта обнаружена файловая база 1С · {path}", {'path': format(path)}))
                if (name == "workspace.json" and is_service_path(path)) or (
                        name == "bettertools" and folder.name.lower() == ".metadata"):
                    raise ValueError(tr("В проекте есть данные другой рабочей области · {path}", {'path': format(path)}))
                if name == "configuration.xml" and folder != root:
                    if is_service_path(path):
                        raise ValueError(tr("Осталась служебная копия 1С. Проверьте рабочую область · {path}", {'path': format(path)}))
                    raise ValueError(tr("Обнаружена вложенная выгрузка 1С · {path}", {'path': format(path)}))
                rel = str(path.relative_to(root))
                if stat.S_ISDIR(info.st_mode):
                    folders[rel] = stamp(info)
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    files[rel] = stamp(info)
                else:
                    raise ValueError(tr("Недопустимый тип файла · {str}", {'str': (str(path))}))
    return files, folders


def remove_verified(root, files, folders, status):
    # Never recurse over a live path. A new or changed entry must survive cleanup.
    for name, expected in files.items():
        path = root / name
        if stamp(path.lstat()) != expected or path.resolve(strict=True) != path:
            raise ValueError(tr("Файл изменился после переноса · {str}", {'str': (str(path))}))
        path.unlink()
        status["files"] += 1
    for name in reversed(folders):
        path = root / name
        if stamp(path.lstat())[:3] != folders[name][:3] or path.resolve(strict=True) != path:
            raise ValueError(tr("Папка изменилась после переноса · {str}", {'str': (str(path))}))
        path.rmdir()


class Transfer:
    def __init__(self, token):
        if not isinstance(token, str) or not re.fullmatch("[a-f0-9-]{36}", token):
            raise ValueError(tr("Неверный идентификатор копирования."))
        self.token = token
        self.stop = threading.Event()
        self.failure = None
        self.lock = threading.Lock()
        self.status = dict(phase=tr("Чтение исходников"), files=0, total=0, copied=0, size=0)

    def poll(self, body):
        if body.get("token") != self.token:
            return {}
        with self.lock:
            if body["op"] == "cancelConnect" and not self.status.get("finishing"):
                self.stop.set()
            return self.status.copy()

    def check(self):
        if self.stop.is_set():
            raise InterruptedError(tr("Копирование отменено."))

    def copy(self, project, dest):
        source = project_folder(project)
        files, folders = manifest(source, self.check)
        verified = {}
        size = sum(row[3] for row in files.values())
        if shutil.disk_usage(dest).free < size:
            raise ValueError(tr("Недостаточно места для копирования проекта."))
        self.status.update(phase=tr("Копирование и проверка"), total=len(files), size=size)
        for name in folders:
            self.check()
            if name:
                (dest / name).mkdir()

        def copy_batch(names):
            try:
                for name in names:
                    self.check()
                    src, dst = source / name, dest / name
                    size = files[name][3]
                    digest = sha256()
                    with src.open("rb") as reader, dst.open("xb") as writer:
                        info = os.fstat(reader.fileno())
                        if stamp(info) != files[name]:
                            raise ValueError(tr("Исходник изменился при копировании · {name}", {'name': name}))
                        while block := reader.read(1024 * 1024):
                            self.check()
                            digest.update(block)
                            writer.write(block)
                            with self.lock:
                                self.status["copied"] += len(block)
                    with dst.open("rb") as reader:
                        if dst.stat().st_size != size or digest.digest() != file_digest(reader, "sha256").digest():
                            raise ValueError(tr("Копия не прошла проверку · {name}", {'name': name}))
                    shutil.copystat(src, dst)
                    with self.lock:
                        verified[name] = stamp(dst.stat())
                        self.status["files"] += 1
            except InterruptedError:
                raise
            except Exception as error:
                with self.lock:
                    if not self.stop.is_set():
                        self.failure = error
                    self.stop.set()
                raise

        with ThreadPoolExecutor(max_workers=6) as pool:
            names = list(files)
            for _ in pool.map(localized(copy_batch), (names[i:i + 64] for i in range(0, len(names), 64))):
                pass
            self.status["phase"] = tr("Повторная проверка исходников")
            if (files, folders) != manifest(source, self.check):
                raise ValueError(tr("Исходники изменились при копировании. Повторите подключение."))
        return files, folders, verified


def connect(workspace, project, body, run):
    if project.get("externalFolder"):
        raise ValueError(tr("Подключите к Git каталог, содержащий общую папку внешних объектов"))
    if body.get("revision") != workspace.state["revision"]:
        raise ValueError(tr("Обновите состав проектов."))
    source = validate_source(workspace, project, body)
    root, target = destination(project, body, run)
    origin = body.get("origin")
    if origin:
        if body["mode"] != "new":
            raise ValueError(tr("Изменить адрес существующего репозитория можно в панели Git."))
        origin, protocol = repository_address(origin)
        if protocol == "file" and Path(origin).is_relative_to(source):
            raise ValueError(tr("Адрес origin должен находиться за пределами переносимой папки."))
    # A second, older reader may have written a legacy backup since this workspace opened.
    if (source / ".build" / "BetterTools").exists():
        prepare_source(source, workspace)
    transfer = Transfer(body["token"])
    workspace.git_transfer = transfer
    new = body["mode"] == "new"
    try:
        # Keep intermediate work under the workspace, even for a repository on another drive.
        publish = root if new else target
        publish.parent.mkdir(parents=True, exist_ok=True)
        with temporary_directory(prefix="bt-git-") as tmp:
            stage = Path(tmp) / "tree"
            dest = stage / target.relative_to(publish)
            dest.mkdir(parents=True)
            same_volume = dest.stat().st_dev == publish.parent.stat().st_dev
            files, folders, verified = transfer.copy(project, dest)
            transfer.check()
            validate_source(workspace, project, body)
            if destination(project, body, run) != (root, target):
                raise ValueError(tr("Целевой каталог изменился."))
            if new:
                run(stage, ["init", "-q", "--template=", "-b", "main"])
                if origin:
                    run(stage, ["remote", "add", "origin", origin])
                for name, data in RULES.items():
                    with (stage / name).open("xb") as out:
                        out.write(data)
            with workspace.guard:
                if workspace.busy() or workspace.state["revision"] != body["revision"]:
                    raise ValueError(tr("Рабочая область изменилась. Повторите подключение."))
                with transfer.lock:
                    transfer.check()
                    transfer.status.update(phase=tr("Подключение проекта"), finishing=True)
                    if not same_volume:
                        transfer.status.update(phase=tr("Запись и проверка на целевом диске"), files=0)

                def published(path):
                    if path.is_relative_to(target):
                        transfer.status["files"] += 1

                if publish.is_symlink() or publish.resolve() != publish:
                    raise ValueError(tr("Путь назначения изменился."))
                if new and root.is_dir() and not any(root.iterdir()):
                    # Never remove or replace an existing directory chosen by the user.
                    for entry in sorted(stage.iterdir(), key=lambda p: p.name == ".git"):
                        if (root / entry.name).exists():
                            raise ValueError(tr("Целевая папка занята."))
                        move_verified(entry, root / entry.name, on_verified=published)
                elif not publish.exists():
                    move_verified(stage, publish, on_verified=published)
                else:
                    raise ValueError(tr("Целевая папка занята."))
                state = deepcopy(workspace.state)
                key = project["id"]
                moved = [row for row in state["projects"] if row["id"] == key or row.get("externalFolder") == key]
                for row in moved:
                    row["path"] = str(target / Path(row["path"]).relative_to(source))
                if repository(target) != root:
                    raise ValueError(tr("Не удалось проверить рабочее дерево Git. Исходная папка сохранена."))
                copied, directories = manifest(target, transfer.check)
                if (directories.keys() != folders.keys() or copied.keys() != verified.keys()
                        or any(row != verified[name] if same_volume else row[3:] != verified[name][3:]
                               for name, row in copied.items())):
                    raise ValueError(tr("Содержимое копии изменилось. Исходная папка сохранена."))
                retired = source.with_name(".bt-move-" + uuid4().hex)
                watching = workspace.sources is not None
                if watching:
                    workspace.sources.close()
                    workspace.sources = None
                try:
                    for row in moved:
                        workspace.release_project(row["id"])
                    source.rename(retired)
                    try:
                        if (files, folders) != manifest(retired, transfer.check):
                            raise ValueError(tr("Исходники изменились перед переключением проекта."))
                        workspace.save(state)
                    except Exception:
                        retired.rename(source)
                        raise
                    workspace.platform.discard_review()
                finally:
                    if watching:
                        workspace.start_guard()
        result = workspace.view()
        transfer.status.update(phase=tr("Удаление старой папки"), files=0, finishing=True)
        try:
            remove_verified(retired, files, folders, transfer.status)
        except (OSError, ValueError) as error:
            result["moveWarning"] = tr("Проект подключён. Не удалось удалить остатки папки {retired} · {error}", {'retired': format(retired), 'error': format(error)})
        return result
    except InterruptedError:
        if transfer.failure:
            raise transfer.failure
        raise ValueError(tr("Копирование отменено. Исходники сохранены.")) from None
    finally:
        workspace.git_transfer = None
