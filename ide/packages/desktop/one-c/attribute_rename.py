"""Review and publish a rename of an embedded metadata attribute."""

from collections import OrderedDict, defaultdict
import re
from threading import Lock
from uuid import UUID, uuid4
from xml.sax.saxutils import escape

from attribute_removal import EXCLUDED_FOLDERS, files
import creation
from module_methods import line_breaks
from module_slots import ROOT_MODULES, module_owner
from data_types import attribute_source
from extension_forms import original
from language import tr
from member_clipboard import base_names, standard_names
from metadata import existing_name, validate_name, xml
import project_writes as writes
from properties import _spans, inspect_xml
from storage import checked, project_lock
import usages
from workspace_mcp import sources_changed


STALE = "Исходники или правила поддержки изменились. Повторите обзор переименования."
INDEX = "ConfigDumpInfo.xml"
LIMITS = ["Поиск по сохранённым XML и BSL выбранного проекта.",
          "Связанные проекты проверьте через find_usages. Их файлы не участвуют в записи.",
          "Черновики, двоичные формы и имена, собранные из частей, вне области поиска."]
REPORTS = OrderedDict()
REPORT_LOCK = Lock()
FORM_NAME = re.compile(r"""\sname\s*=\s*(['"])(.*?)\1""")


def address(fqn):
    parts = fqn.split(".") if isinstance(fqn, str) else []
    if (len(parts) not in (4, 6) or parts[-2] != "Attribute"
            or len(parts) == 6 and parts[2] != "TabularSection"):
        raise ValueError("Укажите полный адрес реквизита объекта или табличной части")
    for part in parts:
        existing_name(part)
    return parts


def elements(root, ref="0", parents=()):
    yield root, ref, parents
    if root.tag != "BaseForm":
        for i, child in enumerate(root):
            yield from elements(child, f"{ref}.{i}", (*parents, root.tag))


def qualified_reference(rel, parents, tag):
    pair = parents[-1:] + (tag,)
    if rel.endswith("/Ext/Rights.xml") and parents == ("Rights", "object"):
        return tag == "name"
    if parents[:2] == ("MetaDataObject", "FilterCriterion") and pair == ("Content", "Item"):
        return True
    return "Properties" in parents and (
        pair in {("InputByString", "Field"), ("References", "Item"), ("LinkByType", "DataPath")}
        or pair == ("Link", "DataPath") and "ChoiceParameterLinks" in parents
    ) and parents[:1] == ("MetaDataObject",)


def form_reference(parents, tag):
    if parents[:2] in (("Form", "ChildItems"), ("Form", "AutoCommandBar")):
        return tag.endswith("DataPath")
    return parents in (("Form", "Attributes", "Attribute", "Save"),
                       ("Form", "Attributes", "Attribute", "UseAlways")) and tag == "Field"


def form_declaration(rel, text, pos):
    if not rel.endswith("/Ext/Form.xml"):
        return False
    start = text.rfind("<", 0, pos)
    tag = usages.TAG.match(text, start) if start >= 0 else None
    name = FORM_NAME.search(text, tag.start(3), tag.end(3)) if tag and tag[3] and pos < tag.end() else None
    return name and name.start(2) <= pos < name.end(2)


def location(rel, text, pos, before, *, previous=None, **extra):
    offset, line, column = previous or (0, 1, 1)
    line += line_breaks(text, offset, pos)
    start = max(text.rfind("\n", offset, pos), text.rfind("\r", offset, pos)) + 1
    column = (1 if start else column) + len(text[max(start, offset):pos].encode("utf-16-le")) // 2
    sample, at = text[max(0, pos-75):pos+100], min(pos, 75)
    return dict(path=rel, line=line, column=column, before=before,
                text=sample[usages.line_start(sample, at):usages.line_end(sample, at)].strip(), **extra)


def attention_row(row):
    # 译文只用于显示，不能参与复核源文件是否发生变化。
    if not row.get("restriction"):
        return row
    result = row.copy()
    owner = usages.restriction_title(result.pop("context"))
    result["reason"] = tr("Роль {role}, {owner}. Проверьте ограничение доступа и исправьте ссылки вручную.",
                          {"role": row["path"].split("/")[-3], "owner": owner})
    return result


class Plan:
    def __init__(self, workspace, dump, project, fqn, new, *, wizard=False, review=None):
        parts = address(fqn)
        self.setup(workspace, dump, project, fqn, new, parts, wizard)
        self.name = parts[-1]
        owner = usages.Object(dump, ".".join(parts[:2]), usages.registered(dump), [dump], set())
        self.rel = owner.rel
        file = self.local(self.rel)
        raw = file.read_bytes()
        self.revision = writes.digest(raw)
        nodes = inspect_xml(raw)["nodes"]
        parent = nodes[0]
        fields = parts[2:]
        for kind, name in zip(fields[::2], fields[1::2]):
            found = [n for n in nodes if n["parent"] == parent["id"] and n["kind"] == kind
                     and n["name"].casefold() == name.casefold()]
            if len(found) != 1 or found[0]["name"] != name:
                raise ValueError("Реквизит не найден или его имя неоднозначно")
            parent = found[0]
        ref = parent["id"]
        mode, _ = dump.permission(self.rel, raw, self.support)
        self.support.annotate(nodes, mode)
        if not parent["support"]:
            raise ValueError(tr("Переименование запрещено правилами поддержки. Выберите реквизит, который можно изменять."))

        root = xml(raw)
        by_ref = {slot: element for element, slot, _ in elements(root)}
        member = by_ref[ref]
        if (member.findtext("Properties/ObjectBelonging") == "Adopted"
                or member.findtext("Properties/ExtendedConfigurationObject")):
            raise ValueError("Заимствованный реквизит можно переименовать только в основной конфигурации")
        self.uid = str(UUID(member.get("uuid", "")))
        holder = by_ref[ref.rsplit(".", 2)[0]]
        base = getattr(dump, "base_dump", None)
        if base:
            self.watch(base.root / writes.CONFIG)
            self.watch(base.root / self.rel)
        taken = standard_names(holder.tag) | base_names(dump, self.rel, root[0], holder)
        taken.update(e.findtext("Properties/Name", "").casefold() for e in holder.findall("ChildObjects/*") if e is not member)
        if new is not None and self.new.casefold() in taken:
            raise ValueError("Имя уже занято в этом объекте: " + self.new)
        names = member.findall("Properties/Name")
        if len(names) != 1:
            raise ValueError("В описании нет однозначного имени реквизита")
        self.declaration = next(slot for slot, element in by_ref.items() if element is names[0])
        target = usages.Member(dump, owner, {"ref": ref, "member": parts[-1]})
        if target.fqn != fqn or target.field.raw != raw:
            raise writes.Changed(STALE)
        self.target = target
        self.scanner = usages.Search(target, [(dump, "", True)], {}, [], workspace)
        self.collect(raw, review)
        self.verify()

    def setup(self, workspace, dump, project, fqn, new, parts, wizard):
        self.workspace, self.dump = workspace, dump
        self.wizard = wizard
        self.fqn = fqn
        self.new = parts[-1] if wizard and new is None else new
        self.new_fqn = ".".join((*parts[:-1], self.new))
        if new is not None and fqn == self.new_fqn:
            raise ValueError("Новое имя совпадает с текущим")
        workspace.check_kind(project)
        self.nested = workspace.nested(dump)
        self.expected, self.pairs = {}, {}
        self.changes, self.attention = [], []
        self.watch(dump.root / writes.CONFIG)
        self.watch(dump.root / writes.RULES)
        self.watch(dump.root / INDEX)
        self.support = dump.support

    def local(self, rel):
        file = self.dump.root / rel
        if any(file.is_relative_to(folder) for folder in self.nested):
            raise ValueError("Файл принадлежит другому проекту: " + rel)
        return checked(file)

    def watch(self, file):
        if file not in self.expected:
            self.expected[file] = writes.fingerprint(file)

    def verify(self, _=None):
        if (self.workspace.nested(self.dump) != self.nested or self.dump.support is not self.support
                or any(writes.fingerprint(file) != old for file, old in self.expected.items())):
            raise writes.Changed(STALE)

    def updated(self, file):
        self.expected[file] = writes.digest(self.pairs[file][1])
        self.verify()

    def form_roots(self, rel, root):
        attrs = root.findall("Attributes/Attribute")
        if root.find("BaseForm") is not None and (base := getattr(self.dump, "base_dump", None)):
            descriptor = rel.removesuffix("/Ext/Form.xml") + ".xml"
            self.watch(self.local(descriptor))
            self.watch(base.root / rel)
            self.watch(base.root / descriptor)
            source = original(self.dump, rel)
            if source:
                local = {e.get("name", "").casefold() for e in attrs}
                attrs += [e for e in xml(source[1]).findall("Attributes/Attribute")
                          if e.get("name", "").casefold() not in local]
        by_name = defaultdict(list)
        for attr in attrs:
            by_name[attr.get("name", "").casefold()].append(attribute_source(attr))
        owner = self.target.owner
        return {name for name, sources in by_name.items() if name and len(sources) == 1 and sources[0]
                and sources[0][0] == owner.kind and sources[0][1].casefold() == owner.key}

    def xml_edits(self, rel, raw):
        root = xml(raw)
        target = self.target.field
        is_form = root.tag == "Form" and rel.endswith("/Ext/Form.xml")
        roots = self.form_roots(rel, root) if is_form else set()
        field_path = (target.table + target.name).casefold().split(".")
        candidates = {}
        for node, ref, parents in elements(root):
            value = (node.text or "").strip()
            if len(node) or not value:
                continue
            if rel == self.rel and ref == self.declaration:
                candidates[ref] = (value, self.new, "имя реквизита")
            elif value.casefold() == self.fqn.casefold() and qualified_reference(rel, parents, node.tag):
                candidates[ref] = (value, value.rsplit(".", 1)[0] + "." + self.new, "ссылка метаданных")
            elif roots and form_reference(parents, node.tag):
                parts = value.split(".")
                end = len(field_path) + 1
                if parts[0].casefold() in roots and [p.casefold() for p in parts[1:end]] == field_path:
                    parts[end-1] = self.new
                    candidates[ref] = (value, ".".join(parts), "путь к данным формы")
        return candidates

    def writable(self, rel, raw, refs):
        file = self.local(rel)
        writes.inspect(file, True)
        descriptor = rel.removesuffix("/Ext/Form.xml") + ".xml" if rel.endswith("/Ext/Form.xml") else rel
        if rel.endswith("/Ext/Rights.xml"):
            descriptor = rel.removesuffix("/Ext/Rights.xml") + ".xml"
        owners = writes.dependencies([rel])
        for owner in owners:
            self.watch(self.local(owner))
        creation.owner_chain(self.dump, descriptor)
        mode, _ = self.dump.permission(rel, raw, self.support)
        if not mode or any(self.expected[self.dump.root / name] is not None
                           and not self.dump.permission(name, support=self.support)[0]
                           for name in owners - {writes.RULES}):
            raise ValueError(tr("Изменение файла запрещено правилами поддержки: {path}. "
                                "Выберите реквизит, который можно переименовать без правки этого файла.", {"path": rel}))
        if self.support.rules and descriptor == rel:
            nodes = inspect_xml(raw)["nodes"]
            self.support.annotate(nodes, mode)
            if any(not n["support"] and any(ref.startswith(n["id"] + ".") for ref in refs) for n in nodes):
                raise ValueError(tr("Изменение вложенного объекта запрещено правилами поддержки: {path}. "
                                    "Выберите реквизит, который можно переименовать без правки этого файла.", {"path": rel}))

    def stage(self, rel, raw, text, candidates):
        self.writable(rel, raw, candidates)
        spans = _spans(raw, candidates)
        updated, covered = raw, []
        for ref, (start, end, _, _) in sorted(spans.items(), key=lambda item: item[1][0], reverse=True):
            before, after, reason = candidates[ref]
            content = raw[start:end]
            start += len(content) - len(content.lstrip())
            end -= len(content) - len(content.rstrip())
            value = raw[start:end]
            if value != before.encode("utf-8") and xml(b"<value>" + value + b"</value>").text != before:
                raise ValueError("Не удалось точно выделить ссылку в XML: " + rel)
            pos = len(raw[:start].decode("utf-8-sig"))
            covered.append((pos, pos + len(value.decode("utf-8"))))
            change = location(rel, text, pos, before, after=after, kind=reason)
            if self.wizard:
                change["part"] = (2 if self.target.field.table else 1) if reason == "путь к данным формы" else before.count(".")
                change["length"] = len(value.decode("utf-8").encode("utf-16-le")) // 2
            self.changes.append(change)
            updated = updated[:start] + escape(after).encode("utf-8") + updated[end:]
        xml(updated)
        self.pairs[self.local(rel)] = raw, updated
        return covered

    def module_rows(self, rel, raw, text):
        matches = list(usages.word_pattern([self.name]).finditer(text))
        if not matches:
            return []
        for owner in writes.dependencies([rel]):
            self.watch(self.local(owner))
        try:
            writes.inspect(self.local(rel), True)
            if rel not in ROOT_MODULES:
                module_owner(self.dump, rel)
            editable = bool(self.dump.permission(rel, raw, self.support)[0])
        except (OSError, ValueError):
            editable = False
        code = usages.Code(text, lambda: self.scanner.members(rel))
        rows = []
        for match in matches:
            pos = match.start()
            start = max(usages.line_start(text, pos), pos - 75)
            row = location(rel, text, pos, match.group(), kind="BSL", editable=editable, offset=pos,
                           left=text[start:pos], right=text[match.end():usages.line_end(text, pos)][:100])
            token = code.token(pos)
            if isinstance(self.target, usages.Object):
                if editable and not code.deleted(pos) and self.target.place(code, rel, match) in ("код", "запрос", "тип в коде"):
                    row["confirmed"] = True
            elif (editable and not self.target.field.table and token and token.span() == match.span()
                    and not code.deleted(pos) and code.next(match.end()) != "("):
                tokens = code.back(pos)
                dot, receiver = next(tokens, None), next(tokens, None)
                if dot and dot.group() == "." and receiver and re.fullmatch(r"[^\W\d]\w*", receiver.group()):
                    at = receiver.start()
                    row["receiver"] = dict(line=line_breaks(text, 0, at),
                                           character=len(text[usages.line_start(text, at):at].encode("utf-16-le")) // 2)
            rows.append(row)
        return rows

    def replace_modules(self, selected, expected):
        if not isinstance(selected, list) or any(type(i) != int or not 0 <= i < len(self.attention)
                                                 or not self.attention[i].get("editable") for i in selected):
            raise ValueError(tr("Проверьте выбор замен в модулях."))
        groups = defaultdict(list)
        for i in sorted(set(selected)):
            row = self.attention[i]
            groups[row["path"]].append(row)
        for owner in writes.dependencies(groups):
            path = self.local(owner)
            if path not in self.expected and writes.fingerprint(path) != expected.get(path):
                raise writes.Changed(STALE)
        for rel, rows in groups.items():
            file = self.local(rel)
            raw = file.read_bytes()
            if writes.digest(raw) != expected.get(file):
                raise writes.Changed(STALE)
            encoding = module_encoding(raw)
            text = raw.decode(encoding)
            chunks, start = [], 0
            for row in rows:
                pos = row["offset"]
                chunks.extend((text[start:pos], self.new))
                start = pos + len(row["before"])
            chunks.append(text[start:])
            self.pairs[file] = raw, "".join(chunks).encode(encoding)

    def candidates(self):
        prefilter = getattr(self.scanner.filter, "rename_candidates", None)
        if prefilter and self.wizard:
            return prefilter(self.dump.source_root, EXCLUDED_FOLDERS, self.nested, 8)
        return (rel for rel, _ in files(self.dump, self.nested) if rel != INDEX)

    def collect(self, declaration, review=None):
        if review is None:
            paths = self.candidates()
        else:
            # Apply the reviewed list. Files added elsewhere belong to the next review.
            self.attention = review["attention"]
            paths = {row["path"] for row in review["changes"]}
        for rel in sorted(paths):
            file = self.local(rel)
            raw = declaration if rel == self.rel else file.read_bytes()
            utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
            bsl = rel.lower().endswith(".bsl")
            if not utf16 and self.scanner.needles and not self.scanner.contains(raw) and (bsl or b"&#" not in raw):
                continue
            if bsl and self.wizard:
                rows = self.module_rows(rel, raw, raw.decode(module_encoding(raw)))
                if rows:
                    self.attention.extend(rows)
                    self.expected[file] = writes.digest(raw)
                continue
            text = raw.decode("utf-16" if utf16 else "utf-8-sig")
            candidates = {} if bsl else self.xml_edits(rel, raw)
            if candidates and utf16:
                raise ValueError("Для записи ссылки нужен XML в кодировке UTF-8: " + rel)
            covered = self.stage(rel, raw, text, candidates) if candidates else []
            if review is not None:
                self.expected.setdefault(file, writes.digest(raw))
                continue
            scan = self.scanner.code if bsl else self.scanner.markup
            rows = []
            previous = None
            for match, kind, _, note in scan(rel, text, True):
                pos = match.start()
                if (match.group().casefold() != self.name.casefold() or form_declaration(rel, text, pos)
                        or any(start <= pos < end for start, end in covered)):
                    continue
                row = location(rel, text, pos, match.group(), previous=previous, kind=kind)
                previous = pos, row["line"], row["column"]
                if isinstance(match, usages.ConditionMatch):
                    row.update(restriction=True, length=match.length, context=match.context)
                else:
                    row["reason"] = note or usages.REASONS.get(kind) or (
                        "Проверьте тип получателя, запрос или динамический вызов" if bsl else
                        "Ссылка не разрешена однозначно для автоматической записи")
                rows.append(row)
            self.attention.extend(rows)
            if candidates or rows:
                revision = writes.digest(raw)
                if self.expected.setdefault(file, revision) != revision:
                    raise writes.Changed(STALE)
        if self.local(self.rel) not in self.pairs:
            raise writes.Changed(STALE)
        self.changes.sort(key=lambda row: (row["kind"] not in ("имя реквизита", "имя объекта"), row["path"], row["line"], row["column"]))

    def matches_snapshot(self, expected):
        # Unselected modules are not part of the write. Selected ones are checked as they are loaded.
        return self.expected.items() <= expected.items() if self.wizard else self.expected == expected

    def publish(self):
        writes.commit(self.pairs, uuid4().hex, source=self.dump.root, held=True,
                      title=tr(writes.ATTRIBUTE_TITLE, {"fqn": self.fqn}),
                      guard=None if self.wizard else (self.verify, self.updated))
        return dict(previousFqn=self.fqn, fqn=self.new_fqn,
                    revision=writes.digest(self.pairs[self.dump.root / self.rel][1]),
                    files={file.relative_to(self.dump.root).as_posix(): writes.digest(after)
                           for file, (_, after) in self.pairs.items()})

    def report(self):
        if self.wizard:
            # The review is bound to the old name, UUID and source positions. The user is still typing.
            return dict(fqn=self.fqn, uuid=self.uid, revision=self.revision, attention=self.attention,
                        changes=[{k: v for k, v in row.items() if k != "after"} for row in self.changes])
        return dict(fqn=self.fqn, newFqn=self.new_fqn, uuid=self.uid, revision=self.revision,
                    changes=self.changes, attention=self.attention, limitations=LIMITS,
                    files={file.relative_to(self.dump.root).as_posix(): writes.digest(raw)
                           for file, (raw, _) in self.pairs.items()})


def module_encoding(raw):
    if raw.startswith(b"\xff\xfe"):
        return "utf-16-le"
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be"
    return "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"


def suggestions(workspace, dump, report, expected, offset, limit):
    kind, owner, *_ = address(report["fqn"])
    ru, en = usages.SINGULAR[kind]
    types = {f"{name}.{owner}".casefold() for name in (
        ru + "Объект", ru + "Ссылка", ru + "Выборка", "ЭтотОбъект:" + ru,
        en + "Object", en + "Ref", en + "Selection", "ThisObject:" + en)}
    language = workspace.language(dump)
    if language.state != "ready" or language.skip_analyzer:
        return dict(checked=[], unavailable=True)
    groups = defaultdict(list)
    for i, row in enumerate(report["attention"][offset:offset + limit], offset):
        if "receiver" in row:
            groups[row["path"]].append((i, row["receiver"]))
    result = []
    for rel, positions in groups.items():
        file = checked(dump.path(rel))
        raw = file.read_bytes()
        if writes.digest(raw) != expected.get(file):
            raise writes.Changed(STALE)
        try:
            inferred = language.receiver_types(file, raw.decode(module_encoding(raw)), positions)
        except (OSError, RuntimeError, TimeoutError):
            return dict(checked=result, unavailable=True)
        result.extend(i for i, name in inferred.items() if name.casefold() in types)
    return dict(checked=result)


def run(workspace, body, *, apply=False):
    dump, path, scope = workspace.resolve(body["path"])
    if dump.external:
        raise ValueError("Выберите конфигурацию или расширение")
    project = scope[1:-1] if scope else "main"
    wizard = body.get("wizard") is True
    fqn = body["fqn"]
    new = None if wizard and not apply else validate_name(body.get("newName"))
    offset, limit = body.get("offset", 0), body.get("limit", 100)
    if type(offset) != int or offset < 0 or type(limit) != int or not 1 <= limit <= 1000:
        raise ValueError("Неверный диапазон обзора")
    plan_type = Plan
    if wizard and body.get("objectRename") is True:
        from object_rename import ObjectPlan
        if (not isinstance(fqn, str) or fqn.count(".") != 1 or fqn.split(".")[0] not in usages.KINDS
                or usages.object_path(*fqn.split(".")) != path):
            raise ValueError(tr("Выберите редактируемый объект конфигурации"))
        plan_type = ObjectPlan
    key = (workspace.runtime, project, dump.root, fqn, None if wizard else new, plan_type)
    token = body.get("reviewToken")
    if token:
        with REPORT_LOCK:
            cached = REPORTS.get(token)
        if not cached or cached[0] != key:
            raise ValueError(tr("Обзор переименования недоступен. Вызовите review_attribute_rename заново "
                                "и передайте полученные reviewToken и revision."))
        _, expected, report = cached
        if wizard and not apply and "previewPath" in body:
            rel = body["previewPath"]
            if not any(row["path"] == rel for rows in (report["changes"], report["attention"]) for row in rows):
                raise writes.Changed(STALE)
            file = checked(dump.root / rel)
            if any(file.is_relative_to(folder) for folder in workspace.nested(dump)):
                raise writes.Changed(STALE)
            raw = file.read_bytes()
            if writes.digest(raw) != expected.get(file):
                raise writes.Changed(STALE)
            return dict(text=raw.decode(module_encoding(raw)))
        if wizard and not apply and plan_type is Plan and body.get("analyze"):
            return suggestions(workspace, dump, report, expected, offset, limit)
    elif apply:
        raise ValueError("Сначала выполните обзор переименования")
    else:
        plan = plan_type(workspace, dump, project, fqn, new, wizard=wizard)
        report = plan.report()
        token = uuid4().hex
        with REPORT_LOCK:
            REPORTS[token] = key, plan.expected, report
            if len(REPORTS) > 8:
                REPORTS.popitem(last=False)

    result = dict(report, reviewToken=token, applied=apply)
    if apply:
        if body.get("confirmed") is not True:
            raise ValueError("Требуется подтверждение переименования после обзора")
        if body.get("revision") != report["revision"]:
            raise writes.Changed(STALE)
        with project_lock(dump.root):
            if workspace.busy(project):
                raise ValueError("Дождитесь завершения операции платформы 1С")
            if not wizard and any(writes.fingerprint(file) != old for file, old in expected.items()):
                raise writes.Changed(STALE)
            plan = plan_type(workspace, dump, project, fqn, new, wizard=wizard, review=report if wizard else None)
            if not plan.matches_snapshot(expected) or plan.report() != report:
                raise writes.Changed(STALE)
            if wizard:
                plan.replace_modules(body.get("selected"), expected)
            result.update(plan.publish())
            if not wizard:
                sources_changed(workspace, dump, result["files"])

    changes, attention = report["changes"], report["attention"]
    total = len(changes) + len(attention)
    first = offset - len(changes)
    result.update(changedCount=len(changes), attentionCount=len(attention),
                  changes=changes[offset:offset+limit],
                  attention=[attention_row(r) for r in attention[max(0, first):max(0, first+limit)]],
                  nextOffset=offset+limit if offset+limit < total else None)
    return result
