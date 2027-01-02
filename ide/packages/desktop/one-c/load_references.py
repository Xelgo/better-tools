"""Locate names reported by the platform in the XML of the project being loaded."""
import re

from git_history import split_owner
from metadata import Dump
from module_methods import line_breaks
from object_links import reference
from process_log import PlatformFailure
from reader_processes import check_batch
import usages


UNKNOWN_TYPE = re.compile(r"""Неизвестное имя типа\s*-\s*["']?(?:cfg:)?(\w+(?:\.\w+)+)""", re.I)


def references(exc, dump, nested=(), *, paths=None):
    if not isinstance(exc, PlatformFailure):
        return {}
    names = UNKNOWN_TYPE.findall(exc.output or str(exc))
    if not names:
        return {}
    targets = {name.casefold(): reference(name) for name in names}
    try:
        objects = usages.registered(dump)
    except (OSError, ValueError, IndexError, SyntaxError):
        objects = None
    exists = {key: (target[0], target[1].casefold()) in objects if target and objects is not None else None
              for key, target in targets.items()}
    pattern = usages.word_pattern(targets)
    rows = []
    total, unread = 0, int(objects is None)
    try:
        if paths is None:
            paths = (rel for rel, _ in usages.files(dump, nested))
        for rel in sorted(path for path in paths if path.endswith(".xml") and path != "ConfigDumpInfo.xml"):
            check_batch()
            owner = split_owner(rel)
            if not owner:
                continue
            try:
                raw = dump.path(rel).read_bytes()
                text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
            except (OSError, ValueError):
                unread += 1
                continue
            line, offset = 1, 0
            for match, stack in usages.places(text, pattern.finditer(text)):
                if not stack or stack[-1][0] in usages.TEXTS or any(tag == "BaseForm" for tag, _ in stack):
                    continue
                total += 1
                if len(rows) == 20:
                    continue
                line += line_breaks(text, offset, match.start())
                offset = match.start()
                obj = "Configuration" if owner[0] == "Configuration" else ".".join(owner[:2])
                prop = next((stack[i + 1][0] for i in range(len(stack) - 2, -1, -1)
                             if stack[i][0] == "Properties"), stack[-1][0])
                row = dict(object=obj, path=rel, line=line, property=prop, name=match[0])
                parts = stack[2:] if stack[0][0] == "MetaDataObject" else stack
                element = ".".join(name for _, name in parts if name)
                if element:
                    row["element"] = element
                target = targets[match[0].casefold()]
                if target:
                    row["target"] = ".".join(target[:2])
                    row["exists"] = exists[match[0].casefold()]
                rows.append(row)
    except (OSError, ValueError):
        unread += 1
    result = dict(references=rows, referenceCount=total)
    if len(set(exists.values())) == 1:
        result["exists"] = next(iter(exists.values()))
    if unread:
        result["unread"] = unread
    return result


def update_references(exc, update, number):
    # A partial update can have several import steps before the one apply step of this project.
    if not UNKNOWN_TYPE.search(exc.output or str(exc)):
        return {}
    name = next((name for index, name in update.apply_steps.items() if index >= number), None)
    if name is None:
        return {}
    try:
        dump = Dump(update.projects[name]["path"])
    except (OSError, ValueError):
        return dict(references=[], referenceCount=0, unread=1)
    paths = update.inputs.get(name, update.migrate.get(name, {}))
    return references(exc, dump, paths=paths)
