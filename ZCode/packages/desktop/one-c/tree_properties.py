"""Revision-checked editors for Designer properties and external resources."""
from language import tr
import hashlib
import re
from uuid import UUID, uuid4
from xml.sax.saxutils import escape, quoteattr

from designer_xml import ext_xml, formatted
from metadata import object_path, validate_name, xml
from properties import _spans
from storage import checked

EXTERNAL = "http://v8.1c.ru/8.3/xcf/extrnprops"
XSI = "{http://www.w3.org/2001/XMLSchema-instance}"
GROUPS = {
    "types": ("CharacteristicTypes", ["KeyField", "TypesFilterField", "TypesFilterValue",
                                      "DataPathField", "MultipleValuesUseField"]),
    "values": ("CharacteristicValues", ["ObjectField", "TypeField", "ValueField",
                                        "MultipleValuesKeyField", "MultipleValuesOrderField"]),
}
REQUIRED = {"KeyField", "ObjectField", "TypeField", "ValueField"}
STANDARD = {
    "Ref": "Ссылка", "DeletionMark": "ПометкаУдаления", "Parent": "Родитель", "IsFolder": "ЭтоГруппа",
    "Owner": "Владелец", "Code": "Код", "Description": "Наименование", "Date": "Дата", "Number": "Номер",
    "Posted": "Проведен", "Predefined": "Предопределенный", "PredefinedDataName": "ИмяПредопределенныхДанных",
    "LineNumber": "НомерСтроки", "Period": "Период", "Recorder": "Регистратор", "Active": "Активность",
}


def fields(obj):
    props = obj.find("Properties")
    standard = ["Ref", "DeletionMark"]
    if obj.tag == "TabularSection":
        standard = ["Ref", "LineNumber"]
    elif obj.tag.endswith("Register"):
        standard = ["Period", "Recorder", "LineNumber", "Active"]
    elif obj.tag == "Document":
        standard += ["Date", "Number", "Posted"]
    else:
        if props.findtext("Hierarchical") == "true":
            standard += ["Parent"]
            if props.findtext("HierarchyType") != "HierarchyOfItems":
                standard.append("IsFolder")
        if props.find("Owners/*") is not None:
            standard.append("Owner")
        standard += [k for k in ("Code", "Description") if props.findtext(k + "Length") != "0"]
        standard += ["Predefined", "PredefinedDataName"]
    result = {k: {"label": STANDARD[k], "kind": "StandardAttribute"} for k in standard}
    for item in obj.findall("ChildObjects/*"):
        name = item.findtext("Properties/Name")
        if name and item.tag in ("Attribute", "Dimension", "Resource", "AddressingAttribute"):
            result[name] = {"label": name, "kind": item.tag}
    return result


def tables(obj):
    root = obj.tag + "." + obj.findtext("Properties/Name")
    return {root: fields(obj), **{root + ".TabularSection." + part.findtext("Properties/Name"): fields(part)
                                for part in obj.findall("ChildObjects/TabularSection")}}


def read_characteristic(entry):
    if entry.tag != "Characteristic" or sorted(el.tag for el in entry) != sorted(tag for tag, _ in GROUPS.values()):
        raise ValueError(tr("Формат характеристики не поддерживается. Исходные данные сохранены."))
    row = {}
    for key, (tag, keys) in GROUPS.items():
        part = entry.find(tag)
        if part is None or any(el.tag not in keys or len(el) for el in part):
            raise ValueError(tr("Формат характеристики не поддерживается. Исходные данные сохранены."))
        row[key] = part.get("from", "")
        for name in keys:
            value = part.findtext(name, "")
            row[name] = "" if value == "-1" and name != "TypesFilterValue" else value
    value = entry.find("CharacteristicTypes/TypesFilterValue")
    row["valueType"] = value.get(XSI + "type", "xs:string") if value is not None else "xs:string"
    return row


def characteristic(row, sources):
    parts = []
    for key, (tag, keys) in GROUPS.items():
        source = row.get(key, "")
        if not isinstance(source, str) or source not in sources:
            raise ValueError(tr("Выберите источник видов и значений характеристик"))
        children = []
        for name in keys:
            value = row.get(name, "")
            if not isinstance(value, str):
                raise ValueError(tr("Проверьте поля характеристики"))
            if name == "TypesFilterValue":
                typ = row.get("valueType", "xs:string")
                if not re.fullmatch(r"(?:xs|xr|v8|cfg):\w+(?:\.\w+)*", typ):
                    raise ValueError(tr("Неверный тип значения отбора"))
                if value and not row.get("TypesFilterField"):
                    raise ValueError(tr("Выберите поле отбора видов"))
                if not value:
                    children.append('<xr:TypesFilterValue xsi:nil="true"/>')
                    continue
                children.append(f'<xr:{name} xsi:type="{typ}">{escape(value)}</xr:{name}>')
            else:
                if value and value not in sources[source] or not value and name in REQUIRED:
                    raise ValueError(tr("Укажите ключ, объект, вид и значение из выбранных источников"))
                children.append(f"<xr:{name}>{escape(value or '-1')}</xr:{name}>")
        parts.append(f'<xr:{tag} from={quoteattr(source)}>{"".join(children)}</xr:{tag}>')
    return "<xr:Characteristic>" + "".join(parts) + "</xr:Characteristic>"


def indexes(root):
    if root.tag != "AdditionalIndexes":
        raise ValueError(tr("Неизвестный формат списка индексов"))
    result = []
    for item in root:
        if (item.tag != "AdditionalIndex" or set(item.attrib) != {"id"}
                or any(el.tag not in ("Name", "Table", "IndexedFields", "AdditionalFields") for el in item)
                or any(el.tag != "Field" for el in item.findall("*/*"))):
            raise ValueError(tr("Неподдерживаемое описание индекса. Исходные данные сохранены."))
        result.append(dict(id=item.get("id"), name=item.findtext("Name"), table=item.findtext("Table"),
                           indexed=[e.text for e in item.findall("IndexedFields/Field")],
                           additional=[e.text for e in item.findall("AdditionalFields/Field")]))
    return result


def index_xml(rows, available, existing, version):
    names, ids, parts = set(), set(), []
    for row in rows:
        name = validate_name(row.get("name"))
        uid = str(UUID(row["id"])) if row.get("id") else str(uuid4())
        if name.casefold() in names or uid in ids or row.get("id") and uid not in existing:
            raise ValueError(tr("Проверьте имена и идентификаторы индексов"))
        names.add(name.casefold())
        ids.add(uid)
        table = row.get("table")
        fields = available.get(table)
        if not fields or not row.get("indexed"):
            raise ValueError(tr("Выберите таблицу и хотя бы одно индексируемое поле"))
        used = set()
        parts.append(f'<AdditionalIndex id="{uid}"><Name>{name}</Name><Table>{escape(table)}</Table>')
        for key, tag in (("indexed", "IndexedFields"), ("additional", "AdditionalFields")):
            parts.append("<" + tag + ">")
            if not isinstance(row.get(key), list):
                raise ValueError(tr("Нужен список полей индекса"))
            for field in row[key]:
                if not isinstance(field, str) or field not in fields or field in used:
                    raise ValueError(tr("Проверьте доступность полей индекса и повторы"))
                used.add(field)
                parts.append(f"<Field>{escape(field)}</Field>")
            parts.append("</" + tag + ">")
        parts.append("</AdditionalIndex>")
    return ext_xml("AdditionalIndexes", EXTERNAL, "v8 xr xs xsi", "".join(parts), version, versioned=True)


class Property:
    def __init__(self, dump, rel, kind):
        self.dump, self.rel, self.kind = dump, rel, kind
        self.owner = dump.path(rel)
        if dump.external or self.owner != dump.root / rel or self.owner.stat().st_nlink != 1:
            raise ValueError(tr("Проверьте путь владельца"))
        self.source = self.owner.read_bytes()
        root = xml(self.source)
        self.obj, self.version = root[0], root.get("version", "2.20")
        name = self.obj.findtext("Properties/Name")
        cfg = xml(dump.path("Configuration.xml"))[0]
        if (self.obj.tag not in ("Document", "Catalog") or rel != object_path(self.obj.tag, validate_name(name))
                or not any(el.text == name for el in cfg.findall("ChildObjects/" + self.obj.tag))):
            raise ValueError(tr("Выберите документ или справочник конфигурации"))
        self.support = dump.support
        mode, _ = dump.permission(rel, self.source, self.support)
        self.cfg = cfg
        self.ext = self.owner.with_suffix("") / "Ext"
        self.digest = hashlib.sha256(self.source)
        self.raw = {}
        self.data = dict(support=mode)
        if kind == "Indexes":
            raw = self.resource("AdditionalIndexes.xml")
            self.data.update(rows=indexes(xml(raw)) if raw is not None else [], tables=tables(self.obj))
        elif kind == "Help":
            raw = self.resource("Help.xml")
            help_doc = xml(raw) if raw is not None else None
            pages = [p.text for p in help_doc.findall("Page")] if help_doc is not None else []
            if help_doc is not None and (help_doc.tag != "Help" or not pages):
                raise ValueError(tr("Неизвестный формат списка страниц справки"))
            lang = cfg.findtext("Properties/DefaultLanguage", "").split(".")[-1]
            language = dump.path(object_path("Language", lang)) if lang.isidentifier() else None
            default = xml(language)[0].findtext("Properties/LanguageCode") if language and language.is_file() else "ru"
            self.language = default if default in pages or not pages else pages[0]
            if not re.fullmatch(r"[\w-]+", self.language or ""):
                raise ValueError(tr("Проверьте язык справки"))
            self.page = "Help/" + self.language + ".html"
            content = self.resource(self.page)
            self.data.update(language=self.language, text=(content or b"").decode("utf-8-sig"))
        elif kind == "Characteristics":
            self.data.update(rows=[read_characteristic(el) for el in self.obj.findall("Properties/Characteristics/*")])
        else:
            raise ValueError(tr("Неизвестное свойство"))
        self.data["revision"] = self.digest.hexdigest()

    def resource(self, file):
        path = checked(self.ext / file)
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError(tr("Недопустимый файл свойства"))
        raw = path.read_bytes() if path.exists() else None
        self.raw[file] = raw
        self.digest.update(b"\0" if raw is None else b"\1" + hashlib.sha256(raw).digest())
        return raw

    def characteristics(self, rows):
        props = self.obj.find("Properties")
        node = props.find("Characteristics")
        prefix = "0.0." + str(list(self.obj).index(props))
        originals = self.data["rows"]
        spans = {}
        if node is not None:
            ref = prefix + "." + str(list(props).index(node))
            spans = _spans(self.source, {ref, *(f"{ref}.{i}" for i in range(len(node)))}, whole=True)

        cache, parts = {}, []
        for row in rows:
            # Unmodified rows can reference objects missing from a partial dump.
            if row in originals:
                start, end = spans[f"{ref}.{originals.index(row)}"]
                parts.append(self.source[start:end])
                continue
            for key in GROUPS:
                source = row.get(key)
                if not isinstance(source, str) or not re.fullmatch(r"\w+\.\w+(?:\.TabularSection\.\w+)?", source):
                    raise ValueError(tr("Укажите источник характеристики"))
                kind, name = source.split(".")[:2]
                if source in cache:
                    continue
                if not any(e.tag == kind and e.text == name for e in self.cfg.findall("ChildObjects/*")):
                    raise ValueError(tr("Источник отсутствует в конфигурации"))
                owner = xml(self.dump.path(object_path(kind, name)))[0]
                for path, options in tables(owner).items():
                    cache[path] = {path + "." + v["kind"] + "." + k for k, v in options.items()}
            parts.append(formatted(characteristic(row, cache), 4).encode())
        fragment = (b"<Characteristics>\r\n\t\t\t\t" + b"\r\n\t\t\t\t".join(parts) +
                    b"\r\n\t\t\t</Characteristics>") if parts else b"<Characteristics/>"
        if b"\r\n" not in self.source:
            fragment = fragment.replace(b"\r\n", b"\n")
        if node is None:
            from creation import insert
            updated = insert(self.source, prefix, fragment.decode(), container="Properties")
        else:
            start, end = spans[ref]
            updated = self.source[:start] + fragment + self.source[end:]
        xml(updated)
        return updated

    def save(self, body, commit, conflict):
        if not self.data["support"]:
            raise ValueError(tr("Изменение запрещено правилами поддержки"))
        if self.data["revision"] != body.get("revision"):
            raise ValueError(tr("Свойство изменилось на диске. Откройте редактор заново."))
        def publish(file, content):
            path = checked(self.ext / file)
            commit(self.dump, path.relative_to(self.dump.root).as_posix(), path, self.raw[file], content,
                   self.support, conflict, self, resolve=lambda rel: checked(self.dump.root / rel))
        if self.kind == "Help":
            text = body.get("text")
            if not isinstance(text, str) or "\0" in text:
                raise ValueError(tr("Проверьте текст справки"))
            content = text.encode("utf-8-sig")
            publish(self.page, content)
            if self.raw["Help.xml"] is None:
                try:
                    publish("Help.xml", ext_xml("Help", EXTERNAL, "xs xsi", f"<Page>{self.language}</Page>",
                                                self.version, versioned=True))
                except Exception:
                    page = checked(self.ext / self.page)
                    if self.raw[self.page] is None and page.read_bytes() == content:
                        page.unlink()
                    raise
        else:
            rows = body.get("rows")
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError(tr("Ожидается список свойств"))
            if self.kind == "Characteristics":
                updated = self.characteristics(rows)
                commit(self.dump, self.rel, self.owner, self.source, updated, self.support, conflict)
            else:
                existing = {r["id"] for r in self.data["rows"]}
                publish("AdditionalIndexes.xml", index_xml(rows, self.data["tables"], existing, self.version))
        return {"saved": True}
