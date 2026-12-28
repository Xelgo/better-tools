"""Delete registered project sources only on explicit detach with deleteSources=True."""

from language import tr
import os
from pathlib import Path
import stat
from xml.etree import ElementTree as ET

from sources import METADATA_DIRS, external_descriptor, identify, linked
from storage import load_registry


def protected_paths(state, project, registry, *, moving=()):
    yield registry.parent
    for file in registry.parent.glob("*.json"):
        if file == registry:
            continue
        _, saved = load_registry(file)
        for row in saved["projects"]:
            yield Path(row["path"])
            if row.get("source"):
                yield Path(row["source"])
        if saved.get("workspacePath"):
            yield Path(saved["workspacePath"])
    for row in state["projects"]:
        if row["id"] != project["id"] and row["id"] not in moving:
            yield Path(row["path"])
        if row.get("source"):
            yield Path(row["source"])
    if state["workspacePath"] != project["path"]:
        yield Path(state["workspacePath"])
    for app in state["apps"]:
        if app["base"]["kind"] == "file":
            yield Path(app["base"]["folder"])


def source_paths(project, workspace):
    path = Path(project["path"])
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError(tr("Путь к исходникам изменился"))
    if project["kind"] == "external":
        if path.suffix.lower() != ".xml" or path.name.lower() == "configuration.xml" or not path.is_file():
            raise ValueError(tr("Неверный путь к XML внешнего объекта"))
        folder = path.with_suffix("")
        targets = [path]
        if folder.is_dir():
            if folder.resolve() != folder or folder.is_symlink():
                raise ValueError(tr("Нельзя удалять исходники по ссылке"))
            entries = list(folder.iterdir())
            # 同名配置的 Ext 目录不能当作外部对象的文件删除。
            if (folder / "Configuration.xml").is_file():
                raise ValueError(tr("В одноимённой папке есть Configuration.xml. Удалите проект только из рабочей области."))
            parts = [p for p in entries if p.is_dir() and p.name.lower() in {"ext", "forms", "templates", "commands"}]
            if len(entries) == len(parts) and folder != workspace:
                targets.append(folder)
            else:
                targets.extend(parts)
    else:
        if not (path / "Configuration.xml").is_file():
            raise ValueError(tr("Не найден каталог выгрузки конфигурации"))
        # 同名外部处理或报表也使用此目录中的模块和表单。
        try:
            external_descriptor(path.with_name(path.name + ".xml"))
        except (ValueError, ET.ParseError, LookupError):
            pass
        else:
            raise ValueError(tr("В этой папке есть файлы внешней обработки или отчёта. "
                             "Удалите проект только из рабочей области."))
        entries = list(path.iterdir())
        targets = [p for p in entries if (p.is_dir() and p.name.lower() in METADATA_DIRS)
                   or (p.is_file() and p.name.lower() in ("configuration.xml", "configdumpinfo.xml"))]
        # Only an entirely source-owned directory can be removed as a unit.
        if len(entries) == len(targets) and path != workspace and path.parent != path:
            targets = [path]
    return sorted(targets)


def removal_targets(state, project, registry):
    # 只记录顶层删除目标。预先遍历整棵目录树会让大型配置在确认前后重复等待。
    root = Path(project["path"])
    protected = list(protected_paths(state, project, registry))
    targets = []
    for target in source_paths(project, Path(state["workspacePath"])):
        if any(p == root or p.is_relative_to(target) for p in protected):
            raise ValueError(tr("Исходники используются другой рабочей областью, проектом или базой. "
                             "Можно удалить проект только из текущей области."))
        if target.resolve(strict=True) != target or target.is_symlink():
            raise ValueError(tr("Нельзя удалять исходники по ссылке"))
        targets.append((target, target.lstat(), target == root))
    # 注册后，同一路径下的项目可能已被替换。
    if project.get("sourceUuid"):
        try:
            current = identify(root.parent, root)["uuid"]
        except ET.ParseError:
            raise ValueError(tr("Не удалось прочитать UUID проекта. Удалите проект только из рабочей области.")) from None
        if project["sourceUuid"] != current:
            raise ValueError(tr("UUID проекта изменился. Удалите проект только из рабочей области."))
    return targets


def delete_directory(path, *, project_root=False):
    # 每次只处理当前目录，遇到嵌套项目时保留该目录中的全部文件。
    with os.scandir(path) as entries:
        children = list(entries)
    for entry in children:
        name = entry.name.lower()
        if (linked(entry) or name == ".git" or name.endswith((".1cd", ".epf", ".erf"))
                or (name == "configuration.xml" and not project_root)
                or not (entry.is_dir(follow_symlinks=False) or entry.is_file(follow_symlinks=False))):
            raise ValueError(tr("Нельзя удалить защищённый путь {path}", {'path': format(entry.path)}))
    for entry in children:
        if entry.is_dir(follow_symlinks=False):
            child = Path(entry.path)
            if child.resolve(strict=True) != child:
                raise ValueError(tr("Нельзя удалять исходники по ссылке {child}", {'child': format(child)}))
            delete_directory(child)
        else:
            os.unlink(entry.path)
    path.rmdir()


def delete_sources(targets):
    for path, expected, project_root in targets:
        try:
            current = path.lstat()
            if (not os.path.samestat(current, expected) or current.st_mode != expected.st_mode
                    or current.st_mtime_ns != expected.st_mtime_ns or path.resolve(strict=True) != path):
                raise ValueError(tr("Путь изменился после подтверждения"))
            if stat.S_ISDIR(current.st_mode):
                delete_directory(path, project_root=project_root)
            elif stat.S_ISREG(current.st_mode):
                path.unlink()
            else:
                raise ValueError(tr("Недопустимый тип файла в исходниках"))
        except (OSError, ValueError, RuntimeError) as error:
            return (tr("Проект удалён из рабочей области. Удаление исходников остановлено на {path}. {error}. Часть файлов могла быть удалена безвозвратно.", {
                'path': format(path), 'error': format(error)}))
    return None
