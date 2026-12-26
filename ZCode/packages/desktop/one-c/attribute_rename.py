"""Rename an embedded metadata object by the occurrences of one usage search."""
from collections import OrderedDict, defaultdict
from html import unescape
import re
from threading import Lock
from uuid import uuid4

import git_restore
import project_writes as writes
import usages
from attribute_removal import files, stamp
from extension_borrow import field_chain
from metadata import validate_name, xml
from metadata_merge import accepted
from object_check import Check, FIELDS, GUID
from projects import prefix
from properties import _spans, _STANDARD_NAMES
from standard_attributes import DEFAULTS
from xml_schema import REGISTERS, SECTIONS

STALE = "Файлы изменились. Повторите поиск перед переименованием."
PLANS = OrderedDict()
LOCK = Lock()
SOURCE = re.compile(r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\s+(\w+)\s*\.\s*(\w+)(?:\s*\.\s*(\w+))?"
                    r"(?:\s+(?:КАК|AS)\s+(\w+))?", re.I)
LINKS = {"ChoiceParameterLinks", "LinkByType", "TypeLink"}
MEMBERS = {"Attribute": "Реквизиты Attributes", "TabularSection": "ТабличныеЧасти TabularSections",
           "Dimension": "Измерения Dimensions", "Resource": "Ресурсы Resources"}


def children(parent, table):
    if table:
        parent = next((e for e in parent.findall("ChildObjects/TabularSection")
                       if e.findtext("Properties/Name", "").casefold() + "." == table), None)
    return parent.findall("ChildObjects/*") if parent is not None else []


class Member(usages.Member):
    def __init__(self, dump, owner, body):
        super().__init__(dump, owner, body)
        field = self.field
        self.new = validate_name(body["newName"])
        if not field or not GUID.fullmatch(field.uid) or owner.kind not in SECTIONS | REGISTERS:
            raise ValueError("Выберите сохранённый реквизит, табличную часть, измерение или ресурс.")
        if writes.digest(field.raw) != body["revision"]:
            raise ValueError(STALE)
        self.old, self.table = field.name.casefold(), field.table.casefold()
        self.kind = field.fqn.split(".")[-2]
        root = xml(field.raw)[0]
        chain = field_chain(root, body["ref"])
        parent = chain[0][0] if len(chain) > 1 else root
        item = chain[-1][0]
        if root.tag != owner.kind or root.findtext("Properties/Name") != owner.name or field.name == self.new:
            raise ValueError("Проверьте объект и укажите новое имя.")
        if item.findtext("Properties/ObjectBelonging") == "Adopted":
            raise ValueError("Реквизит заимствован. Измените его в основной конфигурации вместе с расширением.")
        reserved = Check.reserved(parent, field.fqn)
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

    def source(self, kind, name, table):
        return self.owns(kind, name) and (table + "." if table else "").casefold() == self.table

    def query(self, before, after):
        """Only the column, never its alias, parameter, string or another table's column."""
        left, right = before.rsplit(";", 1)[-1], after.split(";", 1)[0]
        if (left.count('"') % 2 or re.search(r"(?:&|\b(?:КАК|AS)\s+)$", left, re.I)
                or re.match(r"\s*\(", right)):
            return None
        if re.search(r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\s+(?:\w+\s*\.\s*)?$", left, re.I):
            return None
        if self.kind == "TabularSection" and (path := re.search(r"\b(\w+)\s*\.\s*(\w+)\s*\.\s*$", left)):
            return "запрос" if self.owns(*path.groups()) else None
        alias = re.search(r"\b(\w+)\s*\.\s*$", left)
        statement = left + self.field.name + right
        if not alias and re.match(r"\s*\.", right):
            return None
        sources = [(kind, name, table) for kind, name, table, label in SOURCE.findall(statement)
                   if not alias or (label or table or name).casefold() == alias[1].casefold()]
        if len(sources) != 1 or sources[0][0].casefold() not in usages.KIND_BY_NAME:
            return usages.QUERY_FIELD
        return "запрос" if self.source(*sources[0]) else None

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
        if names and names[0] in code.form_fields:
            if code.shadowed(match.start(), names[0]):
                return usages.MEMBER
            return "код" if ".".join(names) + "." in code.form_paths else None
        if self.other(rel, names):
            return None
        if names and names[0] in usages.METADATA:
            path = names[1:]
            if len(path) < 3 or not self.owns(*path[:2]):
                return None
            if self.table:
                if len(path) != 5 or path[3] + "." != self.table:
                    return None
            elif len(path) != 3:
                return None
            return "код" if path[-1] in usages.words(MEMBERS[self.kind]) else None
        if self.owner.own(rel):
            if rel.endswith("/Ext/ObjectModule.bsl"):
                if not names and not self.table:
                    return None if code.shadowed(match.start(), self.old) else "код"
                if names in (["этотобъект"], ["thisobject"]):
                    return None if self.table else "код"
        return usages.MEMBER if names and names[0] not in usages.FORM_PARTS else None


def form_sources(root, member, local):
    """The name of the main attribute and the name of a table control are both arbitrary."""
    paths = set()
    for attr in root.findall("Attributes/Attribute"):
        name = attr.get("name", "").casefold()
        types = [(t.text or "").split(":")[-1].casefold() for t in attr.findall("Type/Type")]
        owner = member.owner
        expected = {(owner.kind + suffix + "." + owner.name).casefold()
                    for suffix in ("Object", "Ref", "RecordManager", "Record", "RecordSet")}
        if (len(types) == 1 and types[0] in expected or
                not types and local and attr.findtext("MainAttribute") == "true" or
                attr.findtext("Settings/MainTable", "").casefold() == owner.fqn.casefold()):
            paths.add(name + "." + member.table)
    if local and root.find("Attributes") is None:
        paths.update(n + "." + member.table for n in ("объект", "object", "запись", "record"))
    if member.table:
        for table in root.iter("Table"):
            if table.findtext("DataPath", "").casefold() + "." in paths:
                name = table.get("name", "").casefold()
                paths.update(("items." + name + ".currentdata.", "элементы." + name + ".текущиеданные."))
    return paths


def composition(root, member):
    """A single source and a column exported under its own name tie schema fields to that query."""
    queries = list(root.iter("query"))
    if len(queries) != 1:
        return False
    query = queries[0].text or ""
    tables = SOURCE.findall(query)
    if len(tables) != 1:
        return False
    if not member.source(*tables[0][:3]):
        return None
    columns = re.split(r"\b(?:ИЗ|FROM)\b", query, maxsplit=1, flags=re.I)[0]
    column = r"(?:(?:\w+)\s*\.\s*)?" + re.escape(member.field.name)
    return bool(re.search(r"(?:\bВЫБРАТЬ\b|\bSELECT\b|,)\s*" + column + r"\s*(?:,|$)", columns, re.I))


class Search(usages.Search):
    def module(self, dump, rel, text):
        code = usages.Code(text, assignments=not rel.endswith("/Ext/ObjectModule.bsl"))
        code.form_fields = set()
        if rel.endswith("/Ext/Form/Module.bsl"):
            path = dump.path(rel.removesuffix("/Module.bsl") + ".xml")
            if path.is_file():
                root = xml(path)
                code.form_fields = {a.get("name", "").casefold() for a in root.findall("Attributes/Attribute")}
                code.form_paths = form_sources(root, self.target, self.target.owner.own(rel))
        return code

    def markup(self, rel, text, extends, dump):
        member = self.target
        local = member.owner.own(rel)
        declaration = dump is self.dumps[0][0] and rel == member.rel
        form = rel.endswith("/Ext/Form.xml")
        schema = rel.endswith("/Ext/Template.xml") and "DataCompositionSchema" in text
        paths = form_sources(xml(text.encode()), member, local) if form else set()
        dcs = schema and composition(xml(text.encode()), member)
        for match, stack in usages.places(text, self.pattern.finditer(text)):
            if not stack:
                continue
            tag = stack[-1][0]
            if match.group().casefold() != member.old:
                if tag == "ExtendedConfigurationObject" and dump is not self.dumps[0][0]:
                    label = next(label for d, label, _ in self.dumps if d is dump)
                    raise ValueError(f"{label} · {rel}. Поле заимствовано. Согласуйте изменение в расширении.")
                continue
            tags = {t for t, _ in stack}
            start, end = match.span()
            if declaration and start == member.declaration:
                yield match, "имя", "", ""
                continue
            left = text[text.rfind(">", 0, start) + 1:start]
            right = text[end:text.find("<", end)]
            before = left.strip().casefold()
            if tag in usages.QUERIES:
                cdata = text.rfind("<![CDATA[", 0, start)
                if cdata > text.rfind("]]>", 0, start):
                    left, right = text[cdata + 9:start], text[end:text.find("]]>", end)]
                else:
                    left, right = unescape(left), unescape(right)
                if not usages.commented(left.split("\n")[-1]):
                    kind = member.query(left, right)
                    if kind:
                        yield match, kind, "", ""
                continue
            if "<" in left:
                # The generated types carry the name of a tabular section in an XML attribute.
                if tag == "GeneratedType" and before.split('"')[-1] + member.old in member.types:
                    yield match, "тип табличной части", "", ""
                continue
            if tag in usages.TEXTS + ("Title", "title"):
                continue
            if schema and tag.lower().endswith("expression"):
                # In Сумма(Сумма) the first word names the function and the second one a field.
                if (dcs is not None and not before.endswith((".", "&", "&amp;")) and
                        not unescape(left).count('"') % 2 and not right.lstrip().startswith("(")):
                    yield match, "выражение схемы" if dcs else "по имени", "", ""
                continue
            if right.strip() and not right.lstrip().startswith("."):
                continue
            key = before + member.old
            if key == member.fqn.casefold() or key.removeprefix("cfg:") in member.types:
                yield match, "ссылка", "", ""
            elif form and (tag.endswith("DataPath") or tag == "Field" or tags & LINKS) and before in paths:
                kind = "параметр выбора" if "ChoiceParameterLinks" in tags else "связь по типу" if tags & LINKS else "путь к данным"
                yield match, kind, "", ""
            elif rel == member.rel and tags & LINKS and before == member.table and tag in ("DataPath", "Field", "LinkByType", "Attribute"):
                yield match, "связь", "", ""
            elif dcs is not None and tag in ("dataPath", "field", "left", "right") and not before:
                yield match, "поле схемы" if dcs else "по имени", "", ""

    def access(self, dump, rel, rows):
        if not accepted(rel):
            return "Файл вне состава конфигурации"
        try:
            git_restore.boundary(dump.root, dump.root / rel)
            writes.inspect(dump.root / rel, True)
            rules = dump.support
            if rules.error or rules.rules or not rules.mode(""):
                raw = git_restore.read(dump.root, rel)
                proposed = replace(raw, rows, self.target.new)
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
        for row in self.rows:
            by_path[row["path"]].append(row)
        locks = {}
        for path, rows in by_path.items():
            dump, rel, _ = workspace.resolve(path)
            locks[path] = self.access(dump, rel, rows)
        for i, row in enumerate(self.rows):
            path = row["path"]
            locked = locks[path]
            fixed = row["kind"] not in (usages.POSSIBLE, "код", "запрос")
            row.update(id=i, required=fixed, checked=not locked and row["kind"] != usages.POSSIBLE, locked=locked)
            if locked and fixed:
                self.blocked = "Нельзя изменить обязательную ссылку. " + path + " · " + locked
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
                new = replace(raw, rows, self.target.new)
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


def replace(raw, rows, new):
    encoding = "utf-16-le" if raw.startswith(b"\xff\xfe") else "utf-16-be" if raw.startswith(b"\xfe\xff") else "utf-8-sig"
    text = raw.decode(encoding)
    offset, parts = 0, []
    for row in sorted(rows, key=lambda r: r["offset"]):
        pos = row["offset"] + (encoding != "utf-8-sig")
        if pos < offset or not text.startswith(row["match"], pos):
            raise ValueError(STALE)
        parts.extend((text[offset:pos], new))
        offset = pos + len(row["match"])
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
    target = Member(main, owner, body)
    plan = Search(target, dumps, scopes, unread, workspace, detailed=True)
    result = plan.review(workspace)
    token = uuid4().hex
    with LOCK:
        PLANS[token] = plan
        while len(PLANS) > 4:
            PLANS.popitem(last=False)
    return dict(result, token=token)


def execute(workspace, body):
    token = body["token"]
    if body.get("op") == "undo":
        project = workspace.require(workspace.state["projects"], body["project"])
        root = workspace.resolve(prefix(project["id"]) + "Configuration.xml")[0].root
        return writes.recover(workspace, project, writes.folder_of(root, token), undo=True, rename=True)
    with LOCK:
        plan = PLANS.pop(token, None)
    if not plan or body.get("op") != "apply":
        raise ValueError(STALE)
    return plan.apply(workspace, body)
