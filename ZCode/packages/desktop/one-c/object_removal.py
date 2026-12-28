"""Review and archive a registered Designer object or an owned form."""
from language import tr
from hashlib import sha256
import os
from pathlib import Path
import re
from uuid import uuid4
from xml.parsers import expat

import creation
import managed_forms
from attribute_removal import Target, _FOLD
from metadata import xml, object_path, LABELS
from properties import _spans
from sources import linked
from storage import MAX_DIFF_BYTES, TEXT_SOURCES, checked, move_verified, project_data, remember_source, restore_files


def asset_digest(folder, *, remember_root=None):
    digest = sha256()
    if not folder.exists():
        if folder.is_symlink():
            raise ValueError(tr("Каталог объекта является ссылкой"))
        return digest.digest()
    checked(folder)
    queue = [folder]
    while queue:
        parent = queue.pop()
        with os.scandir(parent) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                if linked(entry):
                    raise ValueError(tr("В каталоге объекта обнаружена ссылка"))
                digest.update(os.fsencode(entry.path) + b"\0")
                if entry.is_dir():
                    queue.append(entry.path)
                elif entry.is_file() and os.stat(entry.path, follow_symlinks=False).st_nlink == 1:
                    path = Path(entry.path)
                    with open(entry.path, "rb") as stream:
                        if remember_root and path.suffix.lower() in TEXT_SOURCES:
                            content = stream.read(MAX_DIFF_BYTES + 1)
                            digest.update(content)
                            remember_source(remember_root, path, content)
                        while block := stream.read(1024 * 1024):
                            digest.update(block)
                else:
                    raise ValueError(tr("Обнаружен файл с несколькими ссылками"))
    return digest.digest()


class ObjectTarget(Target):
    def __init__(self, dump, rel, raw, edit, data, mode, *, search=False):
        parts = Path(rel).parts
        form = (len(parts) == 3 if dump.external else len(parts) >= 4) and parts[-2] == "Forms"
        if (not form and (dump.external or len(parts) != 2)) or (not search and not mode):
            raise ValueError(tr("Выберите редактируемый объект конфигурации"))
        self.source = rel
        self.path = dump.path(rel)
        self.folder = self.path.with_suffix("")
        descriptor = xml(raw)
        obj = descriptor[0]
        name = creation.validate_name(obj.findtext("Properties/Name"))
        kind = obj.tag
        self.rel = "/".join(parts[:-2]) + ".xml" if form else "Configuration.xml"
        if dump.external and self.rel != dump.external:
            raise ValueError(tr("Форма не принадлежит этому объекту"))
        self.cfg = dump.path(self.rel)
        self.raw = self.cfg.read_bytes()
        cfg = xml(self.raw)[0]
        if form:
            chain = creation.owner_chain(dump, rel)
            if (kind != "Form" or name != chain[-1] or cfg.findtext("Properties/Name") != chain[-2]
                    or kind not in creation.SEPARATE.get(cfg.tag, ())
                    or rel != self.rel[:-4] + "/" + object_path(kind, name)):
                raise ValueError(tr("Форма не принадлежит этому объекту"))
            self.fqn = managed_forms.reference(cfg, chain[:-1]) + ".Form." + name
        else:
            if cfg.tag != "Configuration" or kind not in creation.KINDS or rel != object_path(kind, name):
                raise ValueError(tr("Неверный объект конфигурации"))
            self.fqn = kind + "." + name
        if kind in ("Form", "CommonForm") and any(
                p.tag.endswith("Form") and (p.text or "").strip().casefold() == self.fqn.casefold()
                for p in cfg.findall("Properties/*")):
            raise ValueError(tr("Сначала снимите назначение формы и сохраните объект."))
        if (descriptor.tag != "MetaDataObject" or len(descriptor) != 1
                or self.path != dump.root / rel or self.cfg != dump.root / self.rel
                or self.path.stat().st_nlink != 1 or self.cfg.stat().st_nlink != 1
                or (not search and not dump.permission(self.rel, self.raw, data)[0])):
            raise ValueError(tr("Неверный объект или изменение конфигурации запрещено"))
        children = cfg.find("ChildObjects")
        refs = [i for i, e in enumerate(children) if e.tag == kind and (e.text or "").strip() == name]
        if len(refs) != 1:
            raise ValueError(tr("Нет однозначной регистрации объекта в конфигурации"))
        ref = f"0.0.{list(cfg).index(children)}.{refs[0]}"
        self.span = _spans(self.raw, {ref}, whole=True)[ref]
        self.name = name
        self.uid = obj.get("uuid")
        if not search and (not self.uid or any(not data.mode(el.get("uuid").lower()) for el in obj.iter() if el.get("uuid"))):
            raise ValueError(tr("Объект или часть его состава защищены от удаления"))
        for key, uid in data.names.items():
            if not search and key.startswith(self.fqn+".") and not data.mode(uid):
                raise ValueError(tr("Недоступно удаление вложенного объекта {key}", {'key': key}))
        self.assets = b"" if search else asset_digest(self.folder)
        # 导出可能没有 ConfigDumpInfo，独立描述文件中的 UUID 仍受供应商规则约束。
        if not search and data.rules:
            for path in self.folder.rglob("*.xml"):
                child = path.relative_to(dump.root).as_posix()
                if "Ext" not in path.relative_to(self.folder).parts and not data.mode(dump.owner_id(child)):
                    raise ValueError(tr("Недоступно удаление вложенного объекта {child}", {'child': child}))
        self.key = (str(dump.root) + "\0" + rel + "\0").encode() + sha256(raw).digest() + sha256(self.raw).digest() + self.assets
        self.generated = {e.get("name", "").casefold() for e in obj.findall("InternalInfo/GeneratedType")}
        self.generated.update((kind + suffix + "." + name).casefold() for suffix in ("Ref", "Object", "List", "Manager"))
        self.ids = {self.uid.lower()} if self.uid else set()
        self.ids.update(e.text.strip().lower() for e in obj.findall("InternalInfo/GeneratedType/TypeId") if e.text)
        self.needle = name.encode().translate(_FOLD) if re.fullmatch("[А-Яа-яЁёA-Za-z_0-9]+", name) else b""
        self.uuid_bytes = [uid.encode().translate(_FOLD) for uid in self.ids]
        self.pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, [name, *sorted(self.ids)])) + r")(?!\w)", re.I)
        self.prefix = re.compile(r"(?<!\w)(?:" + re.escape(kind) + "|" + re.escape(LABELS.get(kind, kind).replace(" ","")) +
                                 r"|Справочник|Документ|Перечисление)\s*\.\s*$", re.I)

    def classify(self, rel, text, match):
        if match.group().lower() in self.ids:
            return "UUID"
        left = text[max(0,match.start()-240):match.start()]
        if (left + match.group()).casefold().endswith(self.fqn.casefold()):
            return tr.mark("Метаданные")
        type_name = re.search(r"(\w+)\.$", left)
        if type_name and (type_name[1]+"."+self.name).casefold() in self.generated:
            return tr.mark("Тип данных")
        if self.prefix.search(left):
            return tr.mark("Обращение к объекту") if rel.endswith(".bsl") else tr.mark("Метаданные")
        return "По имени"

    def find(self, rel, text, draft=False):
        if rel == self.source or rel.startswith(self.source[:-4] + "/"):
            return
        rows = list(super().find(rel, text, draft))
        if not draft and rel.endswith(".xml") and any(r["kind"] in ("Тип данных","UUID") for r in rows):
            contexts = self.type_contexts(text)
            for row in rows:
                context = contexts.get((row["line"], row["column"]))
                if context:
                    row["kind"] = tr.mark("Составной тип") if context[1] else tr.mark("Тип реквизита")
                    row["attribute"] = context[0]
        yield from rows

    def type_contexts(self, text):
        # Use XML scope and exact source coordinates, including one-line Designer exports.
        parser = expat.ParserCreate()
        stack, fields, result = [], [], {}
        def start(tag, attrs):
            key = tag.split(":")[-1]
            node = dict(key=key, name=attrs.get("name", ""), types=[], refs=[])
            stack.append(node)
            if key in ("Attribute", "Column", "Dimension", "Resource", "TabularSection",
                       "CommonAttribute", "Constant", "DefinedType", "SessionParameter"):
                fields.append(node)
        def content(value):
            if not fields or not stack:
                return
            field = fields[-1]
            if stack[-1]["key"] == "Name" and len(stack)>1 and stack[-2]["key"]=="Properties":
                field["name"] += value.strip()
            if stack[-1]["key"] not in ("Type", "TypeId", "TypeSet") or not value.strip():
                return
            val = value.strip().split(":")[-1].casefold()
            field["types"].append(val)
            if val in self.generated or val in self.ids:
                pos = value.casefold().rfind(self.name.casefold()) if val in self.generated else value.lower().find(val)
                field["refs"].append((parser.CurrentLineNumber, parser.CurrentColumnNumber + pos + 1))
        def end(tag):
            node = stack.pop()
            if fields and fields[-1] is node:
                path = ".".join(f["name"] for f in fields if f["name"])
                for pos in node["refs"]:
                    result[pos] = path, len(node["types"]) > 1
                fields.pop()
        parser.StartElementHandler = start
        parser.CharacterDataHandler = content
        parser.EndElementHandler = end
        try:
            parser.Parse(text, True)
        except expat.ExpatError as exc:
            raise ValueError(tr("Ошибка разбора ссылки в XML: {str}", {'str': (str(exc))})) from exc
        return result


def archive(dump, body, commit, conflict, release):
    rel = body["path"]
    raw = dump.path(rel).read_bytes()
    data = dump.support
    if sha256(raw).hexdigest() != body.get("revision"):
        raise conflict(tr("Объект изменился. Повторите проверку."))
    target = ObjectTarget(dump, rel, raw, body, data, dump.permission(rel, raw, data)[0])
    updated = target.remove(dump, body, True)
    base = checked(project_data(dump.root) / "Removed")
    base.mkdir(parents=True, exist_ok=True)
    backup = base / uuid4().hex
    backup.mkdir()
    descriptor = backup / rel
    descriptor.parent.mkdir(parents=True)
    (backup / target.rel).write_bytes(target.raw)
    release()
    remember_source(dump.root, target.path, raw)
    if (dump.support is not data or checked(target.path).read_bytes() != raw
            or asset_digest(target.folder, remember_root=dump.root) != target.assets or target.cfg.read_bytes() != target.raw):
        raise conflict(tr("Состав объекта изменился. Повторите проверку."))
    moved = []
    try:
        for source, saved in [(target.path, descriptor), (target.folder, descriptor.with_suffix(""))]:
            if source.exists():
                move_verified(source, saved)
                moved.append((source, saved))
        commit(dump, target.rel, target.cfg, target.raw, updated, data, tr("Конфигурация изменилась. Повторите проверку."))
    except BaseException as error:
        # 配置写入失败后，目录中有文件被占用也要恢复对象描述。
        restore_files(moved, backup, error, recursive=True)
        raise
    return dict(removed=target.fqn, backup=str(backup),
                revision=sha256(updated).hexdigest())
