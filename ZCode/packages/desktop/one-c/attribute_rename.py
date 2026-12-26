"""Rename an embedded metadata object by the occurrences of one usage search."""
from collections import OrderedDict, defaultdict
from html import unescape
import re
from threading import Lock
from uuid import uuid4

import git_restore
import project_writes as writes
import rename_query
import usages
from attribute_removal import files, stamp
from extension_borrow import field_chain
from metadata import validate_name, xml
from metadata_merge import accepted, descriptor_path
from object_check import Check, FIELDS, GUID
from projects import prefix
from properties import _spans, _STANDARD_NAMES
from standard_attributes import DEFAULTS
from xml_schema import REGISTERS, SECTIONS

STALE = "Файлы изменились. Повторите поиск перед переименованием."
PLANS = OrderedDict()
LOCK = Lock()
SEARCHES = {}
LINKS = {"ChoiceParameterLinks", "LinkByType", "TypeLink"}
MEMBERS = {"Attribute": "Реквизиты Attributes", "TabularSection": "ТабличныеЧасти TabularSections",
           "Dimension": "Измерения Dimensions", "Resource": "Ресурсы Resources"}


def children(parent, table):
    if table:
        parent = next((e for e in parent.findall("ChildObjects/TabularSection")
                       if e.findtext("Properties/Name", "").casefold() + "." == table), None)
    return parent.findall("ChildObjects/*") if parent is not None else []


class Member(usages.Member):
    def __init__(self, dump, owner, body, objects):
        super().__init__(dump, owner, body)
        field = self.field
        self.new = validate_name(body["newName"])
        if not field or not GUID.fullmatch(field.uid) or owner.kind not in SECTIONS | REGISTERS:
            raise ValueError("Выберите сохранённый реквизит, табличную часть, измерение или ресурс.")
        if writes.digest(field.raw) != body["revision"]:
            raise ValueError(STALE)
        self.old, self.table = field.name.casefold(), field.table.casefold()
        self.kind = field.fqn.split(".")[-2]
        if self.kind == "Resource" and owner.kind in REGISTERS - {"InformationRegister"}:
            raise ValueError("Ресурсы этого регистра переименовать нельзя. В виртуальных таблицах у них составные имена.")
        self.container = self.fqn.rsplit(".", 2)[0].casefold()
        self.dump, self.objects, self.references = dump, objects, {}
        root = xml(field.raw)[0]
        chain = field_chain(root, body["ref"])
        parent = chain[0][0] if len(chain) > 1 else root
        item = chain[-1][0]
        if root.tag != owner.kind or root.findtext("Properties/Name") != owner.name or field.name == self.new:
            raise ValueError("Проверьте объект и укажите новое имя.")
        if item.findtext("Properties/ObjectBelonging") == "Adopted":
            raise ValueError("Реквизит заимствован. Измените его в основной конфигурации вместе с расширением.")
        reserved = Check.reserved(parent, field.fqn)
        reserved.update(usages.words("ЭтотОбъект ThisObject Истина True Ложь False Неопределено Undefined Null"))
        for key in DEFAULTS.get(parent.tag, ()):
            reserved.update((key.casefold(), usages.identifier(_STANDARD_NAMES.get(key, key)).casefold()))
        if self.new.casefold() in reserved or any(
                e is not item and e.tag in FIELDS and e.findtext("Properties/Name", "").casefold() == self.new.casefold()
                for e in parent.findall("ChildObjects/*")):
            raise ValueError("Имя уже занято в этом объекте.")
        props = item.find("Properties")
        ref = f'{body["ref"]}.{list(item).index(props)}.{list(props).index(props.find("Name"))}'
        start = _spans(field.raw, {ref})[ref][0]
        self.declaration = len(field.raw[:start].decode("utf-8-sig"))
        self.types = {f"{owner.kind}{suffix}.{owner.name}.{field.name}".casefold()
                      for suffix in ("TabularSection", "TabularSectionRow")} if self.kind == "TabularSection" else set()

    def follow(self, source, steps):
        """Return the table after following only single, declared reference types."""
        for step in steps:
            if not source:
                return None
            if source not in self.references:
                self.references[source] = self.links(source)
            source = self.references[source].get(step.casefold())
        return source

    def links(self, source):
        if "." not in source:
            return {}
        kind, name, *tail = source.split(".")
        kind = usages.KIND_BY_NAME.get(kind)
        name = self.objects.get((kind, name))
        if not name:
            return {}
        path = self.dump.path(usages.object_path(kind, name))
        if not path.is_file():
            return {}
        root = xml(path)[0]
        links = {}
        for item in children(root, tail[-1] + "." if tail else ""):
            key = item.findtext("Properties/Name", "").casefold()
            if item.tag == "TabularSection":
                links[key] = source + ".tabularsection." + key
            elif item.tag in MEMBERS:
                links[key] = field_type(item.find("Properties"))
        return links

    def query(self, before, after):
        return rename_query.classify(self, before, after)

    def code(self, code, rel, match, same):
        if match.group().casefold() != self.old:
            return None
        token = code.token(match.start())
        if not token or token[0][0] == "'":
            return None
        if token[0][0] in '"|':
            return self.string(code, token, match)
        names, _ = code.chain(match.start())
        if code.next(match.end()) == "(" or code.parameter(match.start()):
            return None
        if names and names[0] and ".".join(names) + "." in code.form_paths:
            if code.shadowed(match.start(), names[0]):
                return usages.MEMBER
            return "код"
        if (len(names) == 1 and names[0] in ("этотобъект", "thisobject")
                and not self.owner.own(rel) and rel.endswith("/Ext/ObjectModule.bsl")):
            return None
        if names and names[0] in usages.METADATA:
            path = names[1:]
            if len(path) < 3 or not self.owns(*path[:2]):
                return None if len(path) == 3 and path[0] in usages.OWNER_KIND else usages.MEMBER
            if self.table:
                if len(path) != 5 or path[3] + "." != self.table:
                    return None
            elif len(path) != 3:
                return None
            return "код" if path[-1] in usages.words(MEMBERS[self.kind]) else None
        if self.owner.own(rel):
            if rel.endswith("/Ext/ObjectModule.bsl"):
                if not names and not self.table:
                    if code.shadowed(match.start(), self.old):
                        return None
                    return usages.MEMBER if code.shadowed(match.start(), self.new.casefold()) else "код"
                if names in (["этотобъект"], ["thisobject"]):
                    return None if self.table else "код"
        return usages.MEMBER if names else None


def field_type(node):
    if node is None:
        return None
    types = node.findall("Type/Type")
    if len(types) != 1 or node.find("Type/TypeSet") is not None:
        return None
    value = (types[0].text or "").split(":")[-1]
    match = re.fullmatch(r"(\w+?)(?:Object|Ref|RecordManager|Record|RecordSet)\.(\w+)", value)
    if match and match[1] in SECTIONS | REGISTERS:
        return ".".join(match.groups()).casefold()
    return None


MANUAL = "Путь списка с собственным запросом. Имя колонки сохраняется."
SCHEMA = "Поле схемы компоновки. Имя колонки сохраняется."


class Form:
    def __init__(self, root, member, local):
        self.sources, self.manual, self.paths = {}, set(), set()
        for attr in root.findall("Attributes/Attribute"):
            key = attr.get("name", "").casefold()
            if attr.findtext("Settings/ManualQuery", "").lower() in ("true", "1"):
                self.manual.add(key)
                continue
            source = attr.findtext("Settings/MainTable", "").casefold() or field_type(attr)
            if not source and attr.find("Type") is None and local and attr.findtext("MainAttribute") == "true":
                source = member.owner.fqn.casefold()
            self.sources[key] = source
        if local and root.find("Attributes") is None:
            self.sources.update(dict.fromkeys(("объект", "object", "запись", "record"), member.owner.fqn.casefold()))
        for key, source in self.sources.items():
            if source == member.owner.fqn.casefold():
                self.paths.add(key + "." + member.table)
        for table in root.iter("Table"):
            path = table.findtext("DataPath", "").casefold()
            key = table.get("name", "").casefold()
            if path in self.manual:
                self.manual.update(("items." + key + ".currentdata", "элементы." + key + ".текущиеданные"))
            if member.table and path + "." in self.paths:
                self.paths.update(("items." + key + ".currentdata.", "элементы." + key + ".текущиеданные."))

    def resolve(self, member, before, stack):
        fields = before.rstrip(".").split(".") if before else []
        tags = {tag for tag, _ in stack}
        if "ListSettings" in tags:
            key = next((name for tag, name in stack if tag == "Attribute"), "")
            if key in self.manual:
                return MANUAL
            if stack[-1][0] not in ("left", "right", "field", "dataPath", "Field"):
                return None
            fields.insert(0, key)
        if not fields:
            return None
        if fields[0] in self.manual or ".".join(fields[:3]) in self.manual:
            return MANUAL
        if before in self.paths or member.follow(self.sources.get(fields[0]), fields[1:]) == member.container:
            if "ChoiceParameterLinks" in tags:
                return "параметр выбора"
            return "связь по типу" if tags & LINKS else "путь к данным"
        return None


XML = re.compile(r"<!\[CDATA\[.*?\]\]>|" + usages.TAG.pattern, re.S)
ATTRIBUTE = re.compile(r"""([\w:.-]+)\s*=\s*(["'])(.*?)\2""", re.S)


def values(text, pattern):
    """Keep source offsets, including attributes and CDATA. Ignore comments and tag names."""
    stack, start = [], 0
    for tag in XML.finditer(text):
        if stack:
            for match in pattern.finditer(text, start, tag.start()):
                yield match, stack, "", start, tag.start()
        start = tag.end()
        if tag[0].startswith("<![CDATA["):
            for match in pattern.finditer(text, tag.start() + 9, start - 3):
                yield match, stack, "CDATA", tag.start() + 9, start - 3
        elif tag[1] and stack:
            stack.pop()
        elif tag[2]:
            attrs = list(ATTRIBUTE.finditer(text, tag.start(3), tag.end(3)))
            name = next((a[3].casefold() for a in attrs if a[1] == "name"), "")
            stack.append((tag[2], name))
            for attr in attrs:
                for match in pattern.finditer(text, attr.start(3), attr.end(3)):
                    yield match, stack, attr[1], attr.start(3), attr.end(3)
            if tag[3].endswith("/"):
                stack.pop()


class Search(usages.Search):
    def __init__(self, target, *args):
        super().__init__(target, *args, detailed=True)
        self.xml_pattern = re.compile(r"(?:(?<!\w)|(?<=\bTotal))" + re.escape(target.old) +
                                      r"(?!\w)|(?<!\w)" + re.escape(target.field.uid) + r"(?!\w)", re.I)

    def module(self, dump, rel, text):
        code = usages.Code(text, assignments=not rel.endswith("/Ext/ObjectModule.bsl"))
        code.form_paths = set()
        if rel.endswith("/Ext/Form/Module.bsl"):
            path = dump.path(rel.removesuffix("/Module.bsl") + ".xml")
            if path.is_file():
                code.form_paths = Form(xml(path), self.target, self.target.owner.own(rel)).paths
        return code

    def markup(self, rel, text, extends, dump):
        member = self.target
        if not self.xml_pattern.search(text):
            return
        form = Form(xml(text.encode()), member, member.owner.own(rel)) if rel.endswith("/Ext/Form.xml") else None
        schema = rel.endswith("/Ext/Template.xml") and "DataCompositionSchema" in text
        indexes = rel.endswith("/Ext/AdditionalIndexes.xml")
        for match, stack, attr, start, end in values(text, self.xml_pattern):
            if not stack:
                continue
            tag = stack[-1][0]
            if match[0].casefold() != member.old:
                if tag == "ExtendedConfigurationObject" and dump is not self.dumps[0][0]:
                    label = next(label for d, label, _ in self.dumps if d is dump)
                    raise ValueError(f"{label} · {rel}. Поле заимствовано. Согласуйте изменение в расширении.")
                continue
            if dump is self.dumps[0][0] and rel == member.rel and match.start() == member.declaration:
                yield match, "имя", "", ""
                continue
            left, right = text[start:match.start()], text[match.end():end]
            if tag in usages.QUERIES and attr in ("", "CDATA") and not left.casefold().endswith("total"):
                if attr != "CDATA":
                    left, right = unescape(left), unescape(right)
                kind = member.query(left, right)
                if kind:
                    yield match, kind, "", ""
                continue
            before = left.strip().casefold()
            total = before.endswith(".total")
            if total:
                before = before[:-5]
            simple = not right.strip() or right.lstrip().startswith(".")
            key = before + member.old
            tags = {t for t, _ in stack}
            if simple and not total and key.removeprefix("cfg:") == member.fqn.casefold():
                yield match, "ссылка", "", ""
            elif simple and not total and key.removeprefix("cfg:") in member.types:
                yield match, "тип табличной части", "", ""
            elif (simple and form and (not total or member.table) and (before or not attr) and
                  not re.search(r"""(?:^|\s)(?:xsi:)?type=["']xs:string["']""", text[text.rfind("<", 0, start):start])
                  and (kind := form.resolve(member, before, stack))):
                if kind == MANUAL:
                    yield match, usages.POSSIBLE, "", MANUAL
                else:
                    yield match, kind, "", ""
            elif indexes and tag == "Field" and not before and not right.strip():
                base = text.rfind("<AdditionalIndex", 0, start)
                index = re.search(r"<Table>\s*([^<]+?)\s*</Table>", text[base:start])
                if index and index[1].casefold() == member.container and member.kind != "TabularSection":
                    yield match, "поле индекса", "", ""
                elif not index:
                    yield match, usages.POSSIBLE, "", "Не удалось определить таблицу индекса"
            elif (simple and rel == member.rel and tags & LINKS and before == member.table
                  and tag in ("DataPath", "Field", "LinkByType", "Attribute")):
                yield match, "связь", "", ""
            elif not before and not right.strip() and (attr == "name" and form or
                                                       not attr and tag in usages.TEXTS + ("Title", "title")):
                continue
            elif schema and tag in ("dataPath", "field", "left", "right", "expression"):
                yield match, usages.POSSIBLE, "", SCHEMA
            else:
                yield match, usages.POSSIBLE, "", "Не удалось определить владельца поля в XML"

    def access(self, dump, rel, rows):
        if not accepted(rel):
            return "Файл вне состава конфигурации"
        try:
            git_restore.boundary(dump.root, dump.root / rel)
            writes.inspect(dump.root / rel, True)
            rules = dump.support
            if rules.error or rules.rules or not rules.mode(""):
                raw = git_restore.read(dump.root, rel)
                proposed = replace(raw, rows)
                git_restore.check_support(dump, {rel: (raw, proposed)}, None, rename=True)
        except (OSError, ValueError) as exc:
            return str(exc)
        return ""

    def review(self, workspace):
        main = self.dumps[0][0]
        member = self.target
        self.workspace_revision = workspace.state["revision"]
        self.support = {d: d.support.revision for d, _, _ in self.dumps}
        self.projects = {d: self.scopes[d].strip("@/") or "main" for d, _, _ in self.dumps}
        for dump, label, _ in self.dumps[1:]:
            path = dump.path(member.rel)
            if not path.is_file():
                continue
            owner = xml(path)[0]
            for child in children(owner, member.table):
                name = child.findtext("Properties/Name", "").casefold()
                if child.tag in FIELDS and name in (member.old, member.new.casefold()):
                    reason = ("Реквизит заимствован. Согласуйте имя в расширении и основной конфигурации."
                              if child.findtext("Properties/ObjectBelonging") == "Adopted"
                              else "В расширении уже есть поле с таким именем.")
                    raise ValueError(f"{label} · {member.rel}. {reason}")
        self.run()
        if self.error:
            raise ValueError(self.error)
        if self.unread:
            raise ValueError("Не удалось проверить все ссылки. Не прочитаны " + ", ".join(self.unread[:10]))
        if self.revisions.get((main, member.rel)) != writes.digest(member.field.raw):
            raise ValueError(STALE)
        address = self.scopes[main] + member.rel
        if not any(r["path"] == address and r["kind"] == "имя" for r in self.rows):
            raise ValueError(STALE)
        self.blocked = ""
        by_path = defaultdict(list)
        for i, row in enumerate(self.rows):
            fixed = row["kind"] not in (usages.POSSIBLE, "код", "запрос")
            row.update(id=i, required=fixed, replacement=member.new + row.get("tail", "") + row.get("alias", ""))
            by_path[row["path"]].append(row)
        for path, rows in by_path.items():
            if self.stopped.is_set():
                raise ValueError("Поиск остановлен.")
            dump, rel, _ = workspace.resolve(path)
            locked = self.access(dump, rel, rows)
            for row in rows:
                reason = row.get("note", "")
                if reason in (MANUAL, SCHEMA):
                    lock = "Имя не меняется"
                else:
                    partial = locked and len(rows) > 1 and descriptor_path(rel) == rel
                    lock = self.access(dump, rel, [row]) if partial else locked
                certain = row["kind"] != usages.POSSIBLE
                row.update(checked=not lock and certain, locked=lock)
                if lock and certain and rel.lower().endswith(".xml") and not self.blocked:
                    self.blocked = f'Нельзя изменить ссылку. {path}, строка {row["line"]} · {lock}'
        return dict(rows=self.rows, blocked=self.blocked, projects=list(self.projects.values()))

    def apply(self, workspace, body):
        chosen = body.get("selected")
        if self.blocked:
            raise ValueError(self.blocked)
        if not isinstance(chosen, list) or not all(type(i) is int and 0 <= i < len(self.rows)
                                                   and not self.rows[i]["locked"] for i in chosen):
            raise ValueError("Проверьте выбранные места.")
        selected = set(chosen)
        edits = defaultdict(list)
        main = self.dumps[0][0]
        # The first source owns the journal, even when the first checked use was in an extension.
        edits[main, self.target.rel] = []
        for row in self.rows:
            if row["required"] or row["id"] in selected:
                dump, rel, _ = workspace.resolve(row["path"])
                edits[dump, rel].append(row)
        roots = [d.root for d in self.projects]
        with writes.locked(roots):
            if workspace.state["revision"] != self.workspace_revision or any(
                    workspace.resolve(self.scopes[d] + "Configuration.xml")[0] is not d for d in self.projects):
                raise ValueError(STALE)
            if any(workspace.busy(key) for key in self.projects.values()):
                raise ValueError("Дождитесь завершения операции платформы 1С.")
            if {(d, rel): stamp(info) for d in self.projects
                for rel, info in files(d, workspace.nested(d))} != self.snapshot:
                raise ValueError(STALE)
            if any(d.support.revision != revision for d, revision in self.support.items()):
                raise ValueError(STALE)
            changes = {}
            groups = defaultdict(dict)
            for (dump, rel), rows in edits.items():
                raw = git_restore.read(dump.root, rel)
                if writes.digest(raw) != self.revisions[dump, rel]:
                    raise ValueError(STALE)
                new = replace(raw, rows)
                if rel.lower().endswith(".xml"):
                    xml(new)
                changes[dump.root / rel] = groups[dump][rel] = raw, new
            for dump, group in groups.items():
                git_restore.check(workspace, self.projects[dump], dump, group, None, rename=True)
            guard = git_restore.publication_guard(workspace, roots, changes)
            token = uuid4().hex
            writes.commit(changes, token, held=True, guard=guard, rename=True,
                          title=f"Переименование {self.target.fqn} в {self.target.new}")
        return dict(token=token, project=self.projects[main], files=len(changes))


def replace(raw, rows):
    encoding = "utf-16-le" if raw.startswith(b"\xff\xfe") else "utf-16-be" if raw.startswith(b"\xfe\xff") else "utf-8-sig"
    text = raw.decode(encoding)
    offset, parts = 0, []
    edits = {}
    for row in rows:
        pos = row["offset"] + (encoding != "utf-8-sig")
        value = row["replacement"]
        if "alias" in row:
            # A reference in the middle of a path changes its name here and keeps the alias at the end.
            tail = row.get("tail", "")
            end = pos + len(row["match"]) + len(tail)
            edits[end] = "", row["alias"]
            value = value.removesuffix(tail + row["alias"])
        edits[pos] = row["match"], value
    for pos, (old, new) in sorted(edits.items()):
        if pos < offset or not text.startswith(old, pos):
            raise ValueError(STALE)
        parts.extend((text[offset:pos], new))
        offset = pos + len(old)
    parts.append(text[offset:])
    return "".join(parts).encode("utf-8" if encoding == "utf-8-sig" and not raw.startswith(usages.BOM_UTF8) else encoding)


def preview(workspace, body):
    key = body["projectId"]
    project = workspace.require(workspace.state["projects"], key)
    if project["kind"] != "configuration":
        raise ValueError("Выберите объект основной конфигурации.")
    dumps, scopes, unread, objects, commons = usages.group(workspace, key)
    dumps = [entry for entry in dumps if entry[2]]
    main = dumps[0][0]
    owner = usages.Object(main, body["fqn"], objects, [d for d, _, _ in dumps], commons)
    target = Member(main, owner, body, objects)
    plan = Search(target, dumps, scopes, unread, workspace)
    key = body.get("searchId") or uuid4().hex
    with LOCK:
        SEARCHES[key] = plan
    try:
        result = plan.review(workspace)
    finally:
        with LOCK:
            SEARCHES.pop(key, None)
    if plan.stopped.is_set():
        raise ValueError("Поиск остановлен.")
    token = uuid4().hex
    with LOCK:
        PLANS[token] = plan
        while len(PLANS) > 4:
            PLANS.popitem(last=False)
    return dict(result, token=token)


def progress(body):
    with LOCK:
        plan = SEARCHES.get(body["searchId"])
        if not plan:
            return {}
        if body.get("stop"):
            plan.stopped.set()
        return dict(scanned=plan.scanned, files=plan.files)


def execute(workspace, body):
    token = body["token"]
    if body.get("op") == "undo":
        project = workspace.require(workspace.state["projects"], body["project"])
        root = workspace.resolve(prefix(project["id"]) + "Configuration.xml")[0].root
        return writes.recover(workspace, project, writes.folder_of(root, token), undo=True, rename=True)
    with LOCK:
        plan = PLANS.get(token)
    if not plan or body.get("op") != "apply":
        raise ValueError(STALE)
    result = plan.apply(workspace, body)
    with LOCK:
        PLANS.pop(token, None)
    return result
