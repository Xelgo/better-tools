"""Write several files of a project, all or none. The copies of the replaced files stay in the workspace."""

from contextlib import suppress
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

from creation import replace_checked
from storage import checked, project_data, publication_dir, remember_source, workspace_method, write_json

STALE = "Исходники или правила поддержки изменились. Повторите сравнение."
JOURNAL = "unfinished.json"  # It exists while the files are being written, so a crash leaves it behind.
WRITTEN = "written.json"
NO_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV}


class Changed(ValueError):
    """Somebody else has changed the file meanwhile."""


def digest(raw):
    return None if raw is None else sha256(raw).hexdigest()


def content(path):
    return path.read_bytes() if checked(path).exists() else None


def create(stage, path, raw):
    """A new file never replaces one that has appeared meanwhile."""
    try:
        # Renaming in Windows refuses an existing name, elsewhere it replaces the file.
        (os.rename if os.name == "nt" else os.link)(stage, path)
    except FileExistsError:
        raise Changed(STALE) from None
    except OSError as error:
        if os.name == "nt" or error.errno not in NO_LINKS:
            raise
        # The disk has no hard links.
        try:
            file = path.open("xb")
        except FileExistsError:
            raise Changed(STALE) from None
        try:
            with file:
                file.write(raw)
        except OSError:
            path.unlink()
            raise


def put(path, old, new):
    """Write, replace or delete one file while it still holds `old`. None means that there is no file."""
    def verify():
        if content(path) != old:
            raise Changed(STALE)

    if new is None:
        verify()
        path.unlink()
        return
    if old is None:
        checked(path).parent.mkdir(parents=True, exist_ok=True)
    elif not path.is_file():
        raise Changed(STALE)
    stage = publication_dir(path) / (".bt-" + uuid4().hex)
    try:
        with stage.open("xb") as file:
            file.write(new)
        if old is None:
            create(stage, path, new)
        else:
            if os.name != "nt":
                shutil.copymode(path, stage)
            replace_checked(stage, path, verify)
    finally:
        # The file is already in its place, a locked temporary one is not an error of the writing.
        with suppress(OSError):
            stage.unlink(missing_ok=True)


def prune(path):
    """Remove the folders that the deleted file has left empty. Git and 1C do not keep them."""
    with suppress(OSError):
        for folder in path.parents:
            folder.rmdir()


def give_back(files):
    """Return the former content, each file on its own. What somebody else has changed stays as it is."""
    changed, failed = [], []
    for path, old, new in files:
        try:
            put(path, new, old)
        except Changed:
            changed.append(path)
        except (OSError, ValueError):
            failed.append(path)
        else:
            if old is None:
                prune(path)
    return changed, failed


def explain(changed, failed, folders):
    def names(paths):
        shown = ", ".join("/".join(path.parts[-3:]) for path in paths[:5])
        return shown + (f" и ещё {len(paths) - 5}" if len(paths) > 5 else "")

    text = []
    if failed:
        text.append(f"Не удалось вернуть прежние файлы: {names(failed)}. IDE предложит вернуть их при следующем открытии.")
    if changed:
        text.append(f"Файлы, которые изменила другая программа, оставлены как есть: {names(changed)}.")
    return " ".join([*text, "Прежние версии: " + ", ".join(map(str, folders))])


def save_copies(writes, token, step, source, about):
    """The copies come first, then their list. Nothing in the project changes before both are complete."""
    roots, folders, made = {}, {}, set()
    for path, (old, new) in writes.items():
        step()
        root = source or roots.get(path.parent)
        if root is None:
            root = roots[path.parent] = next(p for p in path.parents if (p / "Configuration.xml").is_file())
        if root not in folders:
            folder = checked(project_data(root) / "merge" / token)
            if (folder / JOURNAL).exists():
                raise ValueError("Прошлая запись этих файлов прервана. Откройте IDE заново и верните прежние файлы.")
            folders[root] = folder, {}
        folder, files = folders[root]
        rel = path.relative_to(root)
        if old is not None:
            remember_source(root, path, old)
            copy = folder / rel
            if copy.parent not in made:
                copy.parent.mkdir(parents=True, exist_ok=True)
                made.add(copy.parent)
            copy.write_bytes(old)
        files[rel.as_posix()] = [digest(old), digest(new)]
    for folder, files in folders.values():
        write_json(folder / JOURNAL, dict(about, files=files))
    return [folder for folder, _ in folders.values()]


def commit(writes, token, activity=None, update_identities=None, identities=None, source=None, **about):
    def step():
        if activity:
            activity.control.check()

    folders = save_copies(writes, token, step, source, about)
    completed = []
    try:
        for path, (old, new) in writes.items():
            step()
            put(path, old, new)
            completed.append((path, old, new))
        if update_identities and identities:
            update_identities(identities)
    except Exception as error:
        changed, failed = give_back(reversed(completed))
        if not failed:
            for folder in folders:
                with suppress(OSError):
                    (folder / JOURNAL).unlink()
        if changed or failed:
            raise ValueError(str(error).rstrip(". ") + ". " + explain(changed, failed, folders)) from error
        raise
    for folder in folders:
        # A list that stays behind is harmless: all its files are new, so the next start only renames it.
        with suppress(OSError):
            os.replace(folder / JOURNAL, folder / WRITTEN)


def folder_of(root, token):
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
        raise ValueError("Неизвестная операция")
    return checked(project_data(root) / "merge" / token)


def written_files(root, folder, name):
    """(path, hash before, hash after, current content) for each file of the list."""
    saved = json.loads((folder / name).read_bytes())
    return saved, [(root / rel, old, new, content(root / rel)) for rel, (old, new) in saved["files"].items()]


def copy_of(root, folder, path, expected):
    raw = None if expected is None else content(folder / path.relative_to(root))
    if digest(raw) != expected:
        raise ValueError("Копия прежнего файла повреждена: " + path.name)
    return raw


@workspace_method
def unfinished(workspace):
    """The operations that a crash has interrupted. It runs under the lock of the editor, so none is active now."""
    rows = []
    for project in workspace.state["projects"]:
        root = Path(project["path"])
        if project["kind"] == "external":
            continue
        for journal in sorted((project_data(root) / "merge").glob("*/" + JOURNAL)):
            row = dict(project=project["id"], token=journal.parent.name, folder=str(journal.parent), label=project["label"])
            try:
                saved, files = written_files(root, journal.parent, JOURNAL)
            except (OSError, ValueError, KeyError, TypeError):
                rows.append(dict(row, title="", done=0, total=0))
                continue
            done = sum(digest(raw) == new for _, _, new, raw in files)
            if done == len(files):
                os.replace(journal, journal.with_name(WRITTEN))
            elif not done:
                journal.unlink()
            else:
                rows.append(dict(row, title=saved.get("title", ""), done=done, total=len(files)))
    return rows


@workspace_method
def finish(workspace, body):
    """Return the files of an interrupted operation, or keep the project as it is now."""
    project = workspace.require(workspace.state["projects"], body["project"])
    if workspace.busy(project["id"]):
        raise ValueError("Дождитесь завершения операции платформы 1С.")
    root = Path(project["path"])
    folder = folder_of(root, body["token"])
    changed = []
    if body.get("keep") is not True:
        items, failed = [], []
        for path, old, new, raw in written_files(root, folder, JOURNAL)[1]:
            if digest(raw) == new:
                try:
                    items.append((path, copy_of(root, folder, path, old), raw))
                except (OSError, ValueError):
                    failed.append(path)
            elif digest(raw) != old:
                changed.append(path)
        late, locked = give_back(reversed(items))
        changed += late
        if failed or locked:
            raise ValueError(explain(changed, failed + locked, [folder]))
    (folder / JOURNAL).unlink()
    return dict(message=explain(changed, [], [folder]) if changed else "")
