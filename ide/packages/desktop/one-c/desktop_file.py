"""Поиск проекта для запуска IDE с файлом. Не открывает и не создаёт рабочую область."""

import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from sources import configuration_descriptor, external_bin, external_folder, external_member, external_source
from storage import (EXTERNAL_FOLDER_MARKER, checked, disk_path, is_service_path, load_registry,
                     profile, root_key, same_name, workspace_path)
from workspace_mcp import window_open


def address(file, project):
    source = Path(project["path"])
    if not source.is_absolute():
        return
    if sys.platform == "darwin":
        # Keep the registered project string for the page, but compare its disk prefix.
        prefix = Path(*file.parts[:len(source.parts)])
        if project.get("kind") == "external" and prefix != file:
            prefix = prefix.with_name(prefix.name + source.suffix)
        if source != prefix and same_name(source, prefix, ignore_case=True):
            source = prefix
    if project.get("kind") == "external":
        if file == source or file.is_relative_to(source.with_suffix("")):
            return file.relative_to(source.parent)
    elif project.get("kind") in ("configuration", "extension") and file.is_relative_to(source):
        return file.relative_to(source)


def registered(file):
    for index in (profile() / "workspaces").glob("*.json"):
        try:
            # Читаем реестр области с диска только при совпадении пути проекта в индексе профиля.
            snapshot = json.loads(checked(index).read_bytes())
            if not any(address(file, p) for p in snapshot["projects"]):
                continue
            _, state = load_registry(index)
            root = Path(state["workspacePath"])
            if not root.is_absolute() or index.stem != root_key(root) or not checked(root).is_dir():
                continue
            if root != workspace_path(root):
                continue
            for project in state["projects"]:
                rel = address(file, project)
                if rel:
                    source = Path(project["path"])
                    if project.get("kind") == "external":
                        external_source(source)
                    else:
                        configuration_descriptor(source)
                    yield dict(root=str(root), project=str(source), path=rel.as_posix())
        except (OSError, KeyError, TypeError, ValueError, AttributeError, ET.ParseError):
            continue


def locate(path):
    try:
        file = path.resolve(strict=True)
        if (file.suffix.lower() not in (".xml", ".bsl") or not file.is_file()
                or any(is_service_path(p) or external_bin(p) or ".git" in map(str.lower, p.parts)
                       for p in (path, file))):
            return
        file = disk_path(file)
        matches = {item["root"]: item for item in registered(file)}
        if len(matches) == 1:
            return next(iter(matches.values()))
        if matches:
            running = [item for root, item in matches.items() if window_open(root)]
            if len(running) == 1:
                return running[0]
            return dict(workspaces=sorted(matches))
        for root in file.parents:
            relative = file.relative_to(root)
            if (root / "Configuration.xml").is_file():
                configuration_descriptor(root)
                root = workspace_path(root)
                return dict(root=str(root), project=str(root), path=relative.as_posix())
            if (root / EXTERNAL_FOLDER_MARKER).is_file():
                external_folder(root)
                name = relative.parts[0]
                source = external_member(root, root / name / (name + ".xml"))
                external_source(source)
                rel = address(file, dict(kind="external", path=source))
                if rel:
                    return dict(root=str(workspace_path(root)), project=str(source), path=rel.as_posix())
                return
    except (OSError, RuntimeError, ValueError, ET.ParseError):
        return


if __name__ == "__main__":
    print(json.dumps(locate(Path(sys.argv[1]))))
