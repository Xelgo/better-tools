"""Match changed platform index entries to files in the incremental export."""

from codecs import BOM_UTF8
from dataclasses import dataclass, field
from hashlib import sha256
import os
from xml.etree import ElementTree as ET

from form_resources import local_picture, picture_paths, safe_file
from object_kinds import plural
from merge_support import RULES
from metadata import xml
from metadata_merge import accepted, descriptor_path, foreign
from sources import inventory
from storage import checked
from sync_hashes import file_digest


# Help, pictures, templates and WS definitions can have unversioned companion files.
SINGLE_XML = {
    "AdditionalIndexes", "CommandInterface", "Content", "Flowchart", "Predefined",
    "Rights", "Schedule", "Style",
}

# Содержимое макета лежит одним файлом только у этих типов. У остальных, например HTMLDocument,
# рядом бывают спутники без собственной версии, и их отсутствие в ответе не доказывает удаление.
CONTENT_FILES = {
    "BinaryData": "Template.bin",
    "DataCompositionAppearanceTemplate": "Template.xml",
    "DataCompositionSchema": "Template.xml",
    "GeographicalSchema": "Template.xml",
    "SpreadsheetDocument": "Template.xml",
    "TextDocument": "Template.txt",
}

# В ответе нет обещанного файла: запрос объекта по имени может его дополнить.
MISSING = object()

EMPTY_MODULES = {sha256(raw).hexdigest() for raw in (b"", BOM_UTF8)}


class Incomplete(set):
    """The answer has no file that the index promised, so asking for the object by name may complete it."""


@dataclass
class Selection:
    objects: list[str]
    files: set[str]
    # Макеты, у которых изменилась только версия содержимого: имя файла называет сама выгрузка.
    contents: set[str] = field(default_factory=set)


def object_folder(parts, current):
    """Folder of the object whose description is in the base index."""
    base = f"{plural(parts[0])}/{parts[1]}"
    return base if base + ".xml" in current.descriptors else None


def object_file(parts, current):
    base = object_folder(parts, current)
    if not base:
        return None
    tail = parts[2:]
    if len(tail) == 1 and tail[0] in SINGLE_XML:
        return f"{base}/Ext/{tail[0]}.xml"
    if parts[0] == "XDTOPackage" and tail == ["Package"]:
        return f"{base}/Ext/Package.bin"
    # Команда описана в XML владельца. Отдельная версия есть у её модуля.
    if len(tail) == 3 and tail[0] == "Command" and tail[2] == "CommandModule":
        return f"{base}/Commands/{tail[1]}/Ext/CommandModule.bsl"
    if len(tail) == 2 and tail[0] == "Template":
        return f"{base}/Templates/{tail[1]}.xml"
    if parts[0] == "CalculationRegister" and len(tail) >= 2 and tail[0] == "Recalculation":
        nested = f"{base}/Recalculations/{tail[1]}"
        if len(tail) == 2:
            return nested + ".xml"
        if tail[2:] == ["RecordSetModule"]:
            return nested + "/Ext/RecordSetModule.bsl"
    if parts[0] == "Subsystem" and len(tail) >= 2:
        pairs = len(tail) // 2 * 2
        nested = base + "".join("/Subsystems/" + item for item in tail[1:pairs:2])
        if set(tail[:pairs:2]) == {"Subsystem"} and nested + ".xml" in current.subsystems:
            if pairs == len(tail):
                return nested + ".xml"
            if tail[-1] == "CommandInterface":
                return nested + "/Ext/CommandInterface.xml"


def selection(previous, current):
    if not previous.configuration or previous.configuration != current.configuration:
        return None
    root_id, config = current.configuration
    objects = {config}
    files = set()
    contents = set()
    paths = {uid: path for path, uid in (current.modules | current.descriptors).items()}
    paths[root_id] = "Configuration.xml"
    for uid in previous.differences(current):
        if uid not in current.rows:
            return None
        name = current.rows[uid][0]
        if uid in previous.rows and name != previous.rows[uid][0]:
            return None
        parts = name.split(".")
        if not all(part.isidentifier() for part in parts):
            return None
        owner = ".".join(parts[:2])
        objects.add(owner)
        if name == config + ".ParentConfigurations":
            files.add(RULES)
        elif uid in paths:
            files.add(paths[uid])
            objects.add(name)
        elif len(parts) == 3 and parts[0] == "CommonForm" and parts[2] == "Form":
            files.add(f"CommonForms/{parts[1]}/Ext/Form.xml")
        elif len(parts) == 3 and owner == config and parts[2] in {
                "CommandInterface", "HomePageWorkArea", "MainSectionCommandInterface", "ClientApplicationInterface"}:
            files.add(f"Ext/{parts[2]}.xml")
        elif len(parts) in (4, 5) and parts[2] == "Form" and (len(parts) == 4 or parts[4] == "Form"):
            form = f"{plural(parts[0])}/{parts[1]}/Forms/{parts[3]}"
            objects.add(".".join(parts[:4]))
            files.add(form + (".xml" if len(parts) == 4 else "/Ext/Form.xml"))
        elif len(parts) == 5 and parts[2] == "Template" and parts[4] == "Template" and (base := object_folder(parts, current)):
            # Содержимое макета: версия одна, а имя файла зависит от типа макета и известно только по выгрузке.
            contents.add(f"{base}/Templates/{parts[3]}")
        elif len(parts) >= 3 and (path := object_file(parts, current)):
            files.add(path)
        else:
            return None
    if not files and not contents:
        return None
    return Selection(sorted(objects), files, contents)


def selected_files(output, previous, current, *, designer=False, stop=None, project=None, baseline=None):
    files = None
    if scope := selection(previous, current):
        files = matching_files(output, scope, stop, project=project, baseline=baseline)
        if files:
            return files
    # 设计器返回的复合资源不一定有独立版本。仅在未删除或重命名对象时使用实际增量文件。
    if (designer and previous.configuration and previous.configuration == current.configuration
            and not previous.removed_from(current)
            and all(current.rows[uid][0] == row[0] for uid, row in previous.rows.items())):
        return {rel for rel in inventory(output, stop=stop) if not foreign(rel)} or None
    return files


def matching_files(output, scope, stop=None, *, project=None, baseline=None):
    files = set()
    missing = False
    for path in scope.files:
        # 表单布局和模块共用版本号，--update 可以只返回其中之一。缺少另一份文件不代表删除。
        candidates = (path, path[:-4] + "/Module.bsl") if path.endswith("/Ext/Form.xml") else (path,)
        received = {rel for rel in candidates if checked(output / rel).is_file()}
        if not received:
            missing = True
            continue
        files.update(received)
        if path.endswith("/Ext/Form.xml"):
            prefix = path[:-4] + "/Items/"
            folder = checked(output / prefix)
            if folder.is_dir():
                files.update(rel for rel in inventory(folder, prefix=prefix, stop=stop) if not foreign(rel))
    known = template_files(baseline) if scope.contents else {}
    refused = False
    for prefix in scope.contents:
        received = content_file(output, prefix, project, known.get(prefix, set()), baseline, files)
        if received is MISSING:
            missing = True
        elif not received:
            refused = True
        else:
            files.add(received)
    # Недополученный файл может прийти в ответе на запрос объекта, а отказ запрос не исправит.
    if refused:
        return None
    return Incomplete() if missing else files


def template_files(baseline):
    """Files of each template in the snapshot, by the folder of its description."""
    known = {}
    for rel in baseline or ():
        parts = rel.split("/")
        if len(parts) > 5 and parts[2] == "Templates" and parts[4] == "Ext":
            known.setdefault("/".join(parts[:4]), set()).add(rel)
    return known


def template_type(output, prefix, project, baseline):
    """Тип макета из выгрузки, а если описание не менялось - из проекта, сверенного со снимком."""
    descriptor = prefix + ".xml"
    try:
        path = checked(output / descriptor)
        if path.is_file():
            return xml(path).findtext("./*/Properties/TemplateType", "")
        # Описание вне выгрузки - это описание из снимка. Иначе устаревший файл выдал бы чужой тип.
        if not project or (baseline or {}).get(descriptor) is None:
            return ""
        path = checked(project / descriptor)
        if not path.is_file() or file_digest(path, None) != baseline[descriptor]:
            return ""
        return xml(path).findtext("./*/Properties/TemplateType", "")
    except (ET.ParseError, OSError, ValueError):
        return ""


def shown_descriptor(output, prefix, files, baseline):
    """The template description is either shown in the comparison or the one recorded in the snapshot."""
    # ibcmd и ibsrv умеют сменить тип макета, не меняя версию описания. Тогда новая редакция описания
    # лежит в выгрузке, и без неё в проекте осталось бы прежнее описание с чужим типом.
    descriptor = prefix + ".xml"
    if descriptor in files:
        return True
    if (baseline or {}).get(descriptor) is None:
        return False
    try:
        path = checked(output / descriptor)
        return not path.is_file() or file_digest(path, None) == baseline[descriptor]
    except (OSError, ValueError):
        return False


def content_root(path):
    """Корневой элемент содержимого макета: читается только первый тег, макеты бывают большими."""
    try:
        with checked(path).open("rb") as stream:
            for _, element in ET.iterparse(stream, events=("start",)):
                return element.tag
    except (ET.ParseError, LookupError, OSError, ValueError):
        return None


def content_file(output, prefix, project, known, baseline, files):
    """The one content file of a template, when the export and the snapshot prove which file it is."""
    # Отказ проверяем раньше неполного ответа: запрос объекта по имени его не исправит.
    if not shown_descriptor(output, prefix, files, baseline):
        return None
    # У макета одна запись версии содержимого, но рядом с ним бывают спутники без собственной версии.
    # Поэтому годится только тип с одним файлом содержимого, и только если в снимке у этого макета
    # не было другого файла: иначе прежний файл или спутник остался бы незамеченным.
    content = CONTENT_FILES.get(template_type(output, prefix, project, baseline))
    if not content or known != {prefix + "/Ext/" + content}:
        return None
    folder = checked(output / prefix / "Ext")
    found = []
    if folder.is_dir():
        with os.scandir(folder) as entries:
            found = [(entry.name, entry.is_file(follow_symlinks=False)) for entry in entries]
    if not found:
        return MISSING
    if len(found) != 1 or not found[0][1] or found[0][0] != content:
        return None
    # 1С может выгрузить Template.xml без описания, и по имени файла типы не различить. Корень элемента
    # называет тип: другой корень, отсутствующий или не XML файл - отказ от частичной выгрузки.
    # Template.txt и Template.bin так не проверить: корневого элемента у них нет.
    if content == "Template.xml" and not checked(output / (prefix + ".xml")).is_file():
        exported = content_root(output / prefix / "Ext" / content)
        if not project or exported is None or exported != content_root(project / prefix / "Ext" / content):
            return None
    return prefix + "/Ext/" + content


def unchanged(output, rel, baseline, stop):
    return rel in baseline and checked(output / rel).is_file() and file_digest(output / rel, stop) == baseline[rel]


def emptied_modules(output, paths, baseline, stop=None):
    """Form modules that this export proves to be empty in the base."""
    # 1С не выгружает пустой модуль формы. У модуля и разметки одна запись версии, поэтому платформа отдаёт их вместе.
    # Отсутствие модуля - доказательство, только если пришло и описание формы, которое не менялось после снимка.
    # Одна разметка ничего не доказывает, даже прежняя: её могли изменить и вернуть.
    emptied = set()
    for path in paths:
        module = path[:-4] + "/Module.bsl"
        if not path.endswith("/Ext/Form.xml") or module in paths or baseline.get(module, "") in {"", *EMPTY_MODULES}:
            continue
        if unchanged(output, descriptor_path(path), baseline, stop):
            emptied.add(module)
    return emptied


def picture_owner(rel):
    """A backup or a note in Items is not a picture of the form."""
    owner, sep, item = rel.partition("/Ext/Form/Items/")
    if sep:
        name, _, filename = item.rpartition("/")
        if local_picture(name, filename) == "Items/" + item:
            return owner


def missing_files(output, paths, baseline, stop=None):
    """Pictures and pages beside Ext/X.xml that this export proves to be absent from the base."""
    # Расширение может вернуть разметку со всеми картинками без описания формы.
    layouts = {path for path in paths if path.endswith("/Ext/Form.xml")}
    folders = set()
    for path in paths:
        name = ("/" + path).rpartition("/Ext/")[2]
        if (name.endswith(".xml") and "/" not in name and name != "Form.xml" and name[:-4] not in SINGLE_XML
                and unchanged(output, descriptor_path(path), baseline, stop)):
            folders.add(path[:-4])
    if not folders and not layouts:
        return set()

    def companion(rel):
        head, inside, tail = ("/" + rel).rpartition("/Ext/")
        name, nested, _ = tail.partition("/")
        return nested and (head + inside + name)[1:] in folders

    missing = set()
    required = {}
    for rel in baseline:
        if layouts and "/Ext/Form/Items/" in rel and (owner := picture_owner(rel)):
            layout = owner + "/Ext/Form.xml"
            if layout not in layouts or rel in paths or not accepted(rel):
                continue
            if layout not in required:
                try:
                    required[layout] = picture_paths(safe_file(output, layout).read_bytes(), layout)
                except ValueError:
                    # An unfamiliar link proves nothing about the other pictures. Keep them all.
                    required[layout] = None
            if required[layout] is not None and rel not in required[layout] and not safe_file(output, rel).is_file():
                missing.add(rel)
        elif folders and companion(rel) and accepted(rel) and not checked(output / rel).is_file():
            missing.add(rel)
    return missing
