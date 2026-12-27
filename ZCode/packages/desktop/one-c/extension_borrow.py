"""Plan adoption from the linked Designer dump. Only the extension is a write target."""

from language import tr
import re
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4
from xml.etree import ElementTree as ET

import creation
import module_slots
from data_types import ALL_GROUPS
from designer_xml import formatted
from metadata import existing_name, indexed, xml
from metadata_merge import CONFIG, commit, read, validate_structure
from object_kinds import KINDS, object_path
from properties import _spans
from storage import checked

FORMS = {"Form", "CommonForm"}
FIELDS = {"Attribute", "TabularSection", "Dimension", "Resource", "AddressingAttribute",
          "AccountingFlag", "ExtDimensionAccountingFlag", "Column", "EnumValue"}
GATES = {
    "Language": {"LanguageCode"},
    "FunctionalOption": {"Location"},
    "InformationRegister": {"InformationRegisterPeriodicity", "WriteMode"},
    "CommonModule": {"Global", "ClientManagedApplication", "Server", "ExternalConnection",
                     "ClientOrdinaryApplication", "ServerCall"},
    "Catalog": {"CodeLength", "CodeType", "CodeAllowedLength"},
    "ChartOfCharacteristicTypes": {"CodeLength", "CodeAllowedLength"},
}
CONTAINERS = {"Catalog", "ChartOfCharacteristicTypes"}
SEPARATELY = (tr.mark("Отдельно можно добавить объект, его форму, реквизит, табличную часть, измерение, ресурс или значение "
              "перечисления. Команда добавляется вместе с её модулем."))
STALE = tr.mark("Состав метаданных изменился. Обновите дерево и повторите заимствование.")


def field_chain(obj, wanted, parent="0.0", *, members_only=True):
    for child, ref in indexed(obj, parent, "ChildObjects"):
        if members_only and child.tag not in FIELDS:
            continue
        if ref == wanted:
            return [(child, ref)]
        if (not members_only or child.tag == "TabularSection") and wanted.startswith(ref + "."):
            return [(child, ref), *field_chain(child, wanted, ref, members_only=members_only)]
    raise ValueError(tr(STALE))


def object_name(obj):
    return existing_name(obj.findtext("Properties/Name"))


def object_parts(rel, error):
    parts = rel.removesuffix(".xml").split("/")
    if not rel.endswith(".xml") or len(parts) < 2 or len(parts) % 2:
        raise ValueError(error)
    return [existing_name(part) for part in parts]


def adoption_id(obj):
    return str(UUID(obj.get("uuid", "")))


def verify_adoption(target, source):
    if (target.tag != source.tag or object_name(target) != object_name(source)
            or target.findtext("Properties/ObjectBelonging") != "Adopted"
            or target.findtext("Properties/ExtendedConfigurationObject", "").lower() != adoption_id(source)):
        raise ValueError(tr("В расширении уже есть другой объект с именем {object_name}", {'object_name': (object_name(source))}))


def insert_child(raw, parent, ref, kind, content):
    children = parent.find("ChildObjects")
    if children is None:
        raise ValueError(tr("В расширении нет списка дочерних объектов"))
    before = creation.child_position(parent.tag, children, kind)
    return creation.insert(raw, ref + "." + str(list(parent).index(children)), content, before)


def reference(text):
    kind, sep, name = text.removeprefix("cfg:").partition(".")
    if sep and "." not in name:
        kind = ALL_GROUPS.get(kind, kind)
        if kind in KINDS:
            return kind, existing_name(name)


def references(obj):
    for element in obj.findall("Properties/Type/*"):
        if element.tag in ("Type", "TypeSet") and (element.text or "").startswith("cfg:"):
            pair = reference(element.text)
            if pair:
                yield pair


# 1С 8.5.1, справка по таблицам регистра бухгалтерии с корреспонденцией и без неё.
RECORDS = {"", "RecordsWithExtDimensions"}
TURNOVER_TABLES = {"Turnovers", "BalanceAndTurnovers", "DrCrTurnovers"}
PERIOD_COLUMNS = {
    "secondperiod", "minuteperiod", "hourperiod", "dayperiod", "weekperiod", "tendaysperiod",
    "monthperiod", "quarterperiod", "halfyearperiod", "yearperiod",
    "периодсекунда", "периодминута", "периодчас", "периоддень", "периоднеделя", "периоддекада",
    "периодмесяц", "периодквартал", "периодполугодие", "периодгод",
}
SIDES = ("dr", "cr", "дт", "кт")
BALANCED = ("balanced", "кор")
BALANCED_TURNOVERS = ("balancedturnover", "balancedturnoverdr", "balancedturnovercr",
                      "короборот", "короборотдт", "коробороткт")
BALANCES = (
    "balance", "balancedr", "balancecr", "splittedbalancedr", "splittedbalancecr",
    "остаток", "остатокдт", "остатоккт", "развернутыйостатокдт", "развернутыйостатоккт",
    "развёрнутыйостатокдт", "развёрнутыйостатоккт",
)
TURNOVERS = ("turnover", "turnoverdr", "turnovercr", "оборот", "оборотдт", "обороткт")
RESOURCE_SUFFIXES = {
    "Balance": BALANCES,
    "Turnovers": TURNOVERS,
    "DrCrTurnovers": TURNOVERS,
    "BalanceAndTurnovers": TURNOVERS + tuple(
        prefix + suffix for suffix in BALANCES
        for prefix in (("opening", "closing") if suffix.isascii() else ("начальный", "конечный"))
    ),
}


def accounting_columns(table):
    """Standard fields by table. # stands for a positive ExtDimension number."""
    chart = ("ChartOfAccounts",)
    extra = (*chart, "ExtDimensionTypes")
    columns = {}

    def add(names, *properties):
        columns.update(dict.fromkeys(names, properties))

    if table != "Balance":
        add(("period", "период", "recorder", "регистратор", "linenumber", "номерстроки"))
        add(("periodadjustment", "уточнениепериода"), "PeriodAdjustmentLength")
    if table in RECORDS:
        add(("active", "активность", "pointintime", "моментвремени"))
    if table in TURNOVER_TABLES:
        add(PERIOD_COLUMNS)
    if not table:
        add(("recordtype", "виддвижения"))
    if table != "DrCrTurnovers":
        add(("account", "счет"), *chart)
        if table:
            add(("extdimension#", "субконто#"), *extra)
    if table in RECORDS or table == "DrCrTurnovers":
        add(("accountdr", "accountcr", "счетдт", "счеткт"), *chart, "Correspondence")
    if table in ("RecordsWithExtDimensions", "DrCrTurnovers"):
        add(("extdimensiondr#", "extdimensioncr#", "субконтодт#", "субконтокт#"), *extra, "Correspondence")
    if table == "RecordsWithExtDimensions":
        add(("extdimensiontype#", "видсубконто#"), *extra)
        add(("extdimensiontypedr#", "extdimensiontypecr#", "видсубконтодт#", "видсубконтокт#"), *extra, "Correspondence")
    if table == "Turnovers":
        add(("balancedaccount", "корсчет"), *chart, "Correspondence")
        add(("balancedextdimension#", "корсубконто#"), *extra, "Correspondence")
    return columns


def register_suffixes(accounting, table, kind):
    if kind not in ("Resource", "Dimension"):
        return ()
    suffixes = RESOURCE_SUFFIXES.get(table, ()) if kind == "Resource" else ()
    if not accounting:
        if table in TURNOVER_TABLES and kind == "Resource":
            suffixes += ("receipt", "expense", "приход", "расход")
    elif table == "Turnovers":
        suffixes += BALANCED_TURNOVERS if kind == "Resource" else BALANCED
    elif table in RECORDS or table == "DrCrTurnovers":
        suffixes += SIDES
    return suffixes


def register_paths(obj, paths, virtual):
    """Match whole generated names. A literal field wins, then the longest suffix."""
    fields = {object_name(c).casefold(): c.tag for c in obj.findall("ChildObjects/*") if c.tag in FIELDS}
    columns = {}
    accounting = obj.tag == "AccountingRegister"
    required = {"Correspondence"} if virtual == "DrCrTurnovers" else set()
    names = {p[0].casefold() for p in paths if p} - fields.keys()
    for name in sorted(fields, key=len):
        for suffix in register_suffixes(accounting, virtual, fields[name]):
            column = name + suffix
            if column not in names:
                continue
            names.remove(column)
            columns[column] = name
            if suffix in SIDES + BALANCED + BALANCED_TURNOVERS:
                required.add("Correspondence")
    unknown = set()
    if accounting:
        standard = accounting_columns(virtual)
        for name in names:
            key = re.sub(r"(?<!\d)[1-9][0-9]*$", "#", name.replace("ё", "е"))
            if key in standard:
                required.update(standard[key])
            else:
                unknown.add(name)
    return {(columns.get(p[0].casefold(), p[0]), *p[1:]) for p in paths if p}, required, unknown


class Descriptor:
    """Source indices and verbatim property spans preserve namespaces and type qualifiers."""

    def __init__(self, raw):
        root = xml(raw)
        if root.tag != "MetaDataObject" or len(root) != 1:
            raise ValueError(tr("Не найдено описание объекта конфигурации"))
        self.obj = root[0]
        self.raw = raw
        self.spans = None

    def properties(self, obj, ref, names):
        if self.spans is None:
            refs = set()

            def collect(node, key):
                refs.update(k for _, k in indexed(node, key, "Properties"))
                for child, child_ref in indexed(node, key, "ChildObjects"):
                    if child.tag in FIELDS:
                        collect(child, child_ref)

            collect(self.obj, "0.0")
            self.spans = _spans(self.raw, refs, whole=True)
        for prop, key in indexed(obj, ref, "Properties"):
            if prop.tag in names and (prop.tag != "Owners" or len(prop)):
                start, end = self.spans[key]
                yield re.sub(r">\s+<", "><", self.raw[start:end].decode("utf-8"))

    def owner_properties(self, shell=False):
        obj = self.obj
        names = set(GATES.get(obj.tag, ()))
        if obj.tag in CONTAINERS:
            if shell or obj.findtext("Properties/CodeLength") == "0":
                names.clear()
            if not shell:
                names.update({"Owners", "DescriptionLength"})
                if obj.findtext("Properties/Hierarchical") == "true":
                    names.update({"Hierarchical", "HierarchyType"})
        return names

    def fragment(self, obj, ref, property_state, shell=False):
        kind, name = obj.tag, object_name(obj)
        info = ""
        extra = ""
        names = self.owner_properties(shell) if ref == "0.0" else set()
        if kind in FORMS:
            if obj.findtext("Properties/FormType", "Managed") != "Managed":
                raise ValueError(tr("В расширение можно добавить только управляемую форму"))
            if property_state:
                info = ("<InternalInfo><xr:PropertyState><xr:Property>Form</xr:Property>"
                        "<xr:State>Extended</xr:State></xr:PropertyState></InternalInfo>")
            extra = "<FormType>Managed</FormType>"
        elif kind == "TabularSection":
            info = creation.internal(self.obj.tag, object_name(self.obj) + "." + name, True)
        elif ref == "0.0":
            info = creation.internal(kind, name)
            if kind == "Document":
                extra = "<RegisterRecords/>"
            if kind == "Subsystem":
                extra = "<Content/>"
        if kind in creation.TYPED or kind in ("StyleItem", "AccountingFlag", "ExtDimensionAccountingFlag"):
            names.add("Type")
        if names:
            extra += "".join(self.properties(obj, ref, names))
        kids = "<ChildObjects/>" if kind == "TabularSection" or (
            ref == "0.0" and kind not in FORMS
            and (obj.find("ChildObjects") is not None or kind in creation.CONTAINERS)) else ""
        return formatted(
            f'<{kind} uuid="{uuid4()}">{info or "<InternalInfo/>"}<Properties>'
            f'<ObjectBelonging>Adopted</ObjectBelonging><Name>{name}</Name><Comment/>'
            f'<ExtendedConfigurationObject>{adoption_id(obj)}</ExtendedConfigurationObject>'
            f'{extra}</Properties>{kids}</{kind}>', ref.count("."),
        )


def missing_language(dump):
    base = getattr(dump, "base_dump", None)
    if not base:
        return {}
    try:
        default = xml(base.path(CONFIG)).findtext("Configuration/Properties/DefaultLanguage", "")
        if not default.startswith("Language."):
            return {}
        name = existing_name(default.removeprefix("Language."))
        cfg = xml(dump.path(CONFIG))[0]
        if (any(item.text == name for item in cfg.findall("ChildObjects/Language"))
                and dump.path(object_path("Language", name)).is_file()):
            return {}
    except (OSError, ValueError, ET.ParseError):
        return {}
    return dict(languageWarning=dict(name=name, message=tr(
        'В расширении нет языка "{name}". Конфигуратор покажет имена вместо заголовков. '
        'В основной конфигурации выберите язык и нажмите "Добавить в расширение" (Alt+Shift+F2).', {"name": name})))


class BorrowPlan:
    def __init__(self, source, target):
        self.source = source
        self.target = target
        self.inputs = {}
        self.original = {}
        self.files = {}
        self.descriptors = {}
        self.adopted = {}
        self.objects = []
        self.unknown_columns = set()
        base = xml(self.input(CONFIG))[0]
        cfg = self.current(CONFIG)
        root = xml(cfg)
        if (source.root == target.root or base.tag != "Configuration"
                or base.find("Properties/ConfigurationExtensionPurpose") is not None
                or root[0].tag != "Configuration"
                or root[0].find("Properties/ConfigurationExtensionPurpose") is None):
            raise ValueError(tr("Ожидаются основная конфигурация и её расширение"))
        self.default_language = base.findtext("Properties/DefaultLanguage", "")
        self.names = {(c.tag, c.text) for c in base.findall("ChildObjects/*")}
        self.property_state = tuple(map(int, root.get("version", "2.20").split("."))) >= (2, 19)
        self.header = re.match(rb".*?<MetaDataObject\b[^>]*>", cfg, re.S).group()
        self.line = b"\r\n" if b"\r\n" in cfg else b"\n"

    def input(self, rel):
        if rel not in self.inputs:
            self.inputs[rel] = checked(self.source.root / rel).read_bytes()
        return self.inputs[rel]

    def current(self, rel):
        if rel not in self.original:
            self.original[rel] = read(self.target.root, rel)
        return self.files.get(rel, self.original[rel])

    def descriptor(self, rel):
        if rel not in self.descriptors:
            doc = Descriptor(self.input(rel))
            if object_path(doc.obj.tag, object_name(doc.obj)) != "/".join(rel.split("/")[-2:]):
                raise ValueError(tr(STALE))
            self.descriptors[rel] = doc
        return self.descriptors[rel]

    def dependency(self, kind, name):
        rel = object_path(kind, name)
        if (kind, name) not in self.names or not checked(self.source.root / rel).is_file():
            raise ValueError(tr("Зависимость отсутствует в основной конфигурации: {kind}.{name}", {'kind': format(kind), 'name': format(name)}))
        return self.ensure(rel, shell=True)

    def option_location(self, location):
        parts = location.split(".")
        if len(parts) == 2 and parts[0] == "Constant":
            self.dependency(*parts)
            return
        if len(parts) == 4 and (parts[0], parts[2]) in {("Catalog", "Attribute"), ("InformationRegister", "Resource")}:
            rel = self.dependency(*parts[:2])
            for member, ref in indexed(self.descriptor(rel).obj, "0.0", "ChildObjects"):
                if member.tag == parts[2] and object_name(member) == parts[3]:
                    self.field(rel, [(member, ref)])
                    return
        raise ValueError(tr("Не найдено место хранения функциональной опции: {location}", {"location": location}))

    def ensure(self, rel, shell=False):
        if rel in self.adopted:
            return rel
        doc = self.descriptor(rel)
        obj = doc.obj
        kind, name = obj.tag, object_name(obj)
        owner = CONFIG
        if len(Path(rel).parts) > 2:
            owner = self.ensure(rel.rsplit("/", 2)[0] + ".xml", shell=shell)
            if not any(e.text == name for e in self.descriptor(owner).obj.findall("ChildObjects/" + kind)):
                raise ValueError(tr(STALE))
        elif (kind, name) not in self.names:
            raise ValueError(tr(STALE))
        raw = self.current(rel)
        parent_raw = self.current(owner)
        parent = xml(parent_raw)[0]
        siblings = parent.findall("ChildObjects/" + kind)
        registered = any((item.text or "").casefold() == name.casefold() for item in siblings)
        if registered != (raw is not None):
            raise ValueError(tr("Нарушена регистрация объекта расширения: {name}", {'name': name}))
        if raw is not None:
            verify_adoption(xml(raw)[0], obj)
        else:
            uid = adoption_id(obj)
            for item in siblings:
                previous = existing_name((item.text or "").strip())
                other = self.current(Path(rel).with_name(previous + ".xml").as_posix())
                if other and xml(other).findtext(f"{kind}/Properties/ExtendedConfigurationObject", "").strip().lower() == uid:
                    raise ValueError(tr('Объект уже заимствован. Переименуйте "{previous}" в "{name}" в расширении через Конфигуратор.',
                                        {"previous": previous, "name": name}))
            folder = checked(self.target.root / rel[:-4])
            if folder.exists() and any(folder.iterdir()):
                raise ValueError(tr("Каталог объекта уже содержит файлы: {name}", {'name': name}))
            content = doc.fragment(obj, "0.0", self.property_state, shell).replace("\r\n", "\n").encode()
            self.files[rel] = (self.header + self.line + b"\t" + content.replace(b"\n", self.line)
                               + self.line + b"</MetaDataObject>")
            self.files[owner] = insert_child(parent_raw, parent, "0.0", kind, f"<{kind}>{name}</{kind}>")
        if kind == "Language" and self.default_language == "Language." + name:
            self.set_language(parent)
        prefix = self.adopted[owner] + "." if owner != CONFIG else ""
        self.adopted[rel] = prefix + kind + "." + name
        if raw is None:
            self.objects.append(self.adopted[rel])
            if kind == "FunctionalOption" and (location := obj.findtext("Properties/Location")):
                self.option_location(location)
            for pair in references(obj):
                self.dependency(*pair)
            if kind in CONTAINERS and not shell:
                for item in obj.findall("Properties/Owners/Item"):
                    pair = reference(item.text or "")
                    if pair:
                        self.dependency(*pair)
        return rel

    def set_language(self, cfg):
        props = cfg.find("Properties")
        if props.findtext("DefaultLanguage"):
            return
        raw = self.current(CONFIG)
        key = "0.0." + str(list(cfg).index(props))
        tag = f"<DefaultLanguage>{self.default_language}</DefaultLanguage>"
        node = props.find("DefaultLanguage")
        if node is None:
            # 平台导出时语言属性位于短标题之后、简短说明之前。
            before = next((i for i, p in enumerate(props) if p.tag == "BriefInformation"), None)
            self.files[CONFIG] = creation.insert(raw, key, tag, before)
        else:
            ref = key + "." + str(list(props).index(node))
            start, end = _spans(raw, {ref}, whole=True)[ref]
            self.files[CONFIG] = raw[:start] + tag.encode() + raw[end:]

    def field(self, rel, chain):
        doc = self.descriptor(rel)
        parent = xml(self.current(rel))[0]
        ref = "0.0"
        fqn = self.adopted[rel]
        for obj, source_ref in chain:
            name, uid = object_name(obj), adoption_id(obj)
            fqn += "." + obj.tag + "." + name
            matches = [(c, key) for c, key in indexed(parent, ref, "ChildObjects") if c.tag == obj.tag
                       and (c.findtext("Properties/Name", "").casefold() == name.casefold()
                            or c.findtext("Properties/ExtendedConfigurationObject", "").lower() == uid)]
            if matches:
                if len(matches) != 1:
                    raise ValueError(tr("Повторяющийся реквизит расширения: {name}", {'name': name}))
                parent, ref = matches[0]
                verify_adoption(parent, obj)
                continue
            part = doc.fragment(obj, source_ref, self.property_state)
            raw = insert_child(self.current(rel), parent, ref, obj.tag, part)
            self.files[rel] = raw
            self.objects.append(fqn)
            parent, ref = next((c, key) for c, key in all_fields(xml(raw)[0])
                               if c.findtext("Properties/ExtendedConfigurationObject", "").lower() == uid)
            for pair in references(obj):
                self.dependency(*pair)
        return ref

    def form_owner(self, rel, doc, required):
        # Справочник мог уже попасть в расширение как тип ссылки без свойств владельца.
        # Связанные поля формы требуют свойств, определяющих стандартные реквизиты.
        raw = self.current(rel)
        parent = xml(raw)[0]
        required.update(doc.owner_properties())
        if parent.tag in ("Document", "Task", "BusinessProcess"):
            required.update({"NumberType", "NumberLength", "NumberAllowedLength"})
        props = parent.find("Properties")
        missing = required.difference(c.tag for c in props)
        if not missing:
            return
        parts = "".join(doc.properties(doc.obj, "0.0", missing))
        if not parts:
            return
        anchor = next((i for i, child in enumerate(props) if child.tag in ("RegisterRecords", "Correspondence")), None)
        key = "0.0." + str(list(parent).index(props))
        self.files[rel] = creation.insert(raw, key, formatted(parts, 3), anchor)
        if "Owners" in missing:
            for item in doc.obj.findall("Properties/Owners/Item"):
                pair = reference(item.text or "")
                if pair:
                    self.dependency(*pair)

    def accounting_links(self, obj, required, unknown, paths, list_attr):
        if unknown and list_attr is not None:
            from dynamic_list import unknown_accounting_fields

            common = {name.casefold(): name for kind, name in self.names if kind == "CommonAttribute"}
            for key in sorted(unknown & common.keys()):
                self.dependency("CommonAttribute", common[key])
            unknown = unknown_accounting_fields(list_attr, unknown - common.keys())
            self.unknown_columns.update(p[0] for p in paths if p and p[0].casefold() in unknown)
        if "ChartOfAccounts" not in required:
            return
        pair = reference(obj.findtext("Properties/ChartOfAccounts", ""))
        if not pair:
            raise ValueError(tr(STALE))
        chart = self.dependency(*pair)
        if "ExtDimensionTypes" in required:
            required.remove("ExtDimensionTypes")
            doc = self.descriptor(chart)
            self.form_owner(chart, doc, {"ExtDimensionTypes", "MaxExtDimensionCount"})
            types = reference(doc.obj.findtext("Properties/ExtDimensionTypes", ""))
            if types:
                self.dependency(*types)

    def list_warning(self):
        if not self.unknown_columns:
            return {}
        return dict(listWarning=tr("Проверьте поля списка регистра бухгалтерии. IDE не распознала {fields}.",
                                   {"fields": ", ".join(sorted(self.unknown_columns))}))

    def form_fields(self, rel, paths, all_members, *, virtual="", list_attr=None):
        doc = self.descriptor(rel)
        required = set()
        if doc.obj.tag == "AccountingRegister" or (virtual and doc.obj.tag == "AccumulationRegister"):
            paths, required, unknown = register_paths(doc.obj, paths, virtual)
            if doc.obj.tag == "AccountingRegister":
                self.accounting_links(doc.obj, required, unknown, paths, list_attr)
        self.form_owner(rel, doc, required)
        paths = {tuple(part.casefold() for part in path) for path in paths}
        for obj, ref in indexed(doc.obj, "0.0", "ChildObjects"):
            if obj.tag not in FIELDS or obj.tag == "EnumValue":
                continue
            name = object_name(obj).casefold()
            remaining = {p[1:] for p in paths if p and p[0] == name}
            if not all_members and not remaining:
                continue
            chain = [(obj, ref)]
            target_ref = self.field(rel, chain)
            if doc.obj.tag == "AccountingRegister" and obj.findtext("Properties/Balance") == "false":
                raw = self.current(rel)
                target = next(c for c, key in indexed(xml(raw)[0], "0.0", "ChildObjects") if key == target_ref)
                if target.find("Properties/Balance") is None:
                    key = target_ref + "." + str(list(target).index(target.find("Properties")))
                    self.files[rel] = creation.insert(raw, key, "<Balance>false</Balance>")
            if obj.tag == "TabularSection":
                # cfe-borrow §5.3：表单关联整张表，单列命令则只走 field()。
                for column, key in indexed(obj, ref, "ChildObjects"):
                    if column.tag == "Attribute":
                        self.field(rel, [*chain, (column, key)])
            elif any(remaining):
                for kind, dependency in references(obj):
                    self.form_fields(self.dependency(kind, dependency), remaining, False)

    def enum_values(self, base):
        # 设计期引用精确到枚举值，仅加入实际使用的值，保留源顺序。
        values = {}
        for node in base.iter("Value"):
            if node.get("{http://www.w3.org/2001/XMLSchema-instance}type") != "xr:DesignTimeRef":
                continue
            match = re.fullmatch(r"Enum\.(\w+)\.EnumValue\.(\w+)", node.text or "")
            if match:
                values.setdefault(match[1], set()).add(match[2])
        for name, pending in values.items():
            path = self.dependency("Enum", name)
            for member, ref in indexed(self.descriptor(path).obj, "0.0", "ChildObjects"):
                if member.tag == "EnumValue" and object_name(member) in pending:
                    self.field(path, [(member, ref)])
                    pending.remove(object_name(member))
            if pending:
                raise ValueError(tr("Не найдены значения перечисления {name}: {join}", {'name': name, 'join': (", ".join(sorted(pending)))}))

    def form_links(self, body, projected):
        from extension_forms import form_dependencies, list_field_paths
        from form_resources import picture_paths, safe_file

        missing = []
        base = xml(projected).find("BaseForm")
        try:
            self.enum_values(base)
        except ValueError as error:
            missing.append(str(error))
        for kind, name in sorted(form_dependencies(projected, self.names)):
            try:
                self.dependency(kind, name)
            except ValueError as error:
                fqn = f"{kind}.{name}"
                missing.append(str(error) if fqn in str(error) else f"{fqn} — {error}")
        for item in sorted(picture_paths(projected, body)):
            if self.current(item) is not None:
                continue
            if not safe_file(self.source.root, item).is_file():
                missing.append(tr("Не найдена картинка исходной формы · {item}", {"item": item}))
            else:
                self.files[item] = self.input(item)
        if missing:
            raise ValueError(tr("Не удалось добавить в расширение\n{details}", {"details": "\n".join(missing)}))
        for kind, name, virtual, attr, paths in list_field_paths(base):
            self.form_fields(self.dependency(kind, name), paths, False, virtual=virtual, list_attr=attr)

    def form(self, rel, mode, attribute, updating=False):
        from extension_forms import borrowed_form_xml, form_attribute_paths, refresh

        body = rel[:-4] + "/Ext/Form.xml"
        source = self.source.path(body)
        raw = self.input(body)
        existing = self.current(body)
        if self.original[rel] is None and existing is not None:
            raise ValueError(tr("Каталог формы уже существует"))
        if updating:
            projected = refresh(source, existing)
            mode = "Form" if any(a.findtext("MainAttribute") == "true" for a in
                                 xml(projected).findall("BaseForm/Attributes/Attribute")) else ""
        else:
            projected = borrowed_form_xml(source, mode, existing, attribute)
        self.files[body] = projected
        self.form_links(body, projected)
        if mode:
            main = next((a for a in xml(raw).findall("Attributes/Attribute")
                         if a.findtext("MainAttribute") == "true"), None)
            if main is not None:
                paths = form_attribute_paths(source)
                value = main.findtext("Type/Type", "")
                if value == "cfg:ConstantsSet":
                    names = {p.casefold() for p in paths}
                    for kind, name in sorted(self.names):
                        if kind == "Constant" and (mode == "All" or name.casefold() in names):
                            self.dependency(kind, name)
                else:
                    table = main.findtext("Settings/MainTable", "")
                    pair = reference(table or value)
                    if pair:
                        fields = {tuple(p.split(".")) for p in paths}
                        self.form_fields(self.dependency(*pair), fields, mode == "All", list_attr=main if table else None)

    def module(self, rel, mode):
        form_module = rel.endswith("/Ext/Form/Module.bsl")
        if mode and not form_module:
            raise ValueError(tr("Выберите модуль формы"))
        if rel.startswith("Ext/"):
            if rel not in module_slots.ROOT_MODULES:
                raise ValueError(tr("Неизвестный модуль конфигурации"))
            self.input(rel)
        else:
            owner, obj, command = module_slots.module_owner(self.source, rel)
            self.ensure(owner, shell=not mode)
            doc = self.descriptor(owner)
            if adoption_id(obj) != adoption_id(doc.obj):
                raise ValueError(tr(STALE))
            if command:
                match = next(((child, ref) for child, ref in indexed(doc.obj, "0.0", "ChildObjects")
                              if child.tag == "Command" and object_name(child) == command), None)
                if not match:
                    raise ValueError(tr(STALE))
                self.field(owner, [match])
            elif obj.tag in FORMS:
                from extension_forms import empty_snapshot

                existing = self.current(owner[:-4] + "/Ext/Form.xml")
                if mode or existing is None:
                    self.form(owner, mode, "")
                elif empty_snapshot(xml(existing).find("BaseForm")):
                    # 旧版空布局可以自动补全，合并冲突时仍允许编辑模块。
                    try:
                        self.form(owner, mode, "")
                    except ValueError as error:
                        return tr('Разметка не обновлена. Устраните причину и нажмите "Обновить форму". {reason}',
                                  {"reason": str(error)})
        if not form_module and self.current(rel) is None:
            self.files[rel] = b"\xef\xbb\xbf"

    def publish(self, *, preview=False, held=False):
        # 先验证整个变更集，再从子文件到 Configuration.xml 提交，复用合并的版本检查和回滚。
        writes = {}
        for rel in sorted(self.files, key=lambda r: -r.count("/")):
            new, old = self.files[rel], self.original[rel]
            if new == old:
                continue
            if rel.endswith(".xml"):
                xml(new)
            # A file without a saved owner belongs to a new object, whose parent is checked by its own file.
            allowed, uid = self.target.permission(rel, old)
            if not allowed and (old is not None or uid or self.target.support.error):
                raise ValueError(tr("Изменение расширения запрещено правилами поддержки"))
            writes[self.target.root / rel] = (old, new)
        if not writes:
            return []
        validate_structure(self.target.root, writes)
        if any(checked(self.source.root / rel).read_bytes() != raw for rel, raw in self.inputs.items()):
            raise ValueError(tr(STALE))
        if any(read(self.target.root, rel) != raw for rel, raw in self.original.items()):
            raise ValueError(tr(STALE))
        if not preview:
            commit(writes, uuid4().hex, held=held)
        return [p.relative_to(self.target.root).as_posix() for p in writes]


def initialize_language(source, extension):
    plan = BorrowPlan(source, extension)
    if not plan.default_language:
        return
    kind, _, name = plan.default_language.partition(".")
    if kind != "Language":
        return
    try:
        plan.dependency(kind, existing_name(name))
        changed = plan.publish(preview=True)
    except (OSError, ValueError, ET.ParseError):
        # Повреждённое описание языка не мешает создать расширение. О языке напомнит проверка объекта.
        return
    # 此时项目仍在临时目录内，随整个项目一次发布。
    for rel in changed:
        path = extension.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plan.files[rel])


def all_fields(obj):
    for child, ref in indexed(obj, "0.0", "ChildObjects"):
        yield child, ref
        if child.tag == "TabularSection":
            yield from indexed(child, ref, "ChildObjects")


def borrow(source, extension, rel, body, *, preview=False):
    mode = body.get("mainAttribute", "")
    if rel.endswith(".bsl") and body.get("kind") == "bsl":
        plan = BorrowPlan(source, extension)
        prefix = xml(plan.current(CONFIG))[0].findtext("Properties/NamePrefix", "")
        warning = plan.module(rel, mode)
        if warning:
            # 不发布未完成的表单及其依赖。
            return dict(path=rel, prefix=prefix, created=False, paths=[], objects=[], formWarning=warning,
                        **missing_language(extension))
        changed = plan.publish(preview=preview)
        return dict(path=rel, prefix=prefix, created=bool(changed), paths=changed, objects=plan.objects, **plan.list_warning(),
                    **(missing_language(extension) if rel.endswith("/Ext/Form/Module.bsl") else {}))
    parts = object_parts(rel, tr("Ожидается путь к объекту основной конфигурации"))
    plan = BorrowPlan(source, extension)
    doc = plan.descriptor(rel)
    if "sourceRevision" in body and body["sourceRevision"] != sha256(doc.raw).hexdigest():
        raise ValueError(tr(STALE))
    obj = doc.obj
    if len(parts) == 2 and obj.tag not in KINDS:
        raise ValueError(tr("Этот вид объекта нельзя добавить в расширение"))
    if len(parts) > 2 and obj.tag != "Form":
        raise ValueError(tr(SEPARATELY))
    ref = body.get("ref", "")
    if ref and body["kind"] not in FIELDS:
        raise ValueError(tr(SEPARATELY))
    chain = field_chain(obj, ref) if ref else []
    chosen = chain[-1][0] if chain else obj
    if (chosen.tag, object_name(chosen)) != (body["kind"], body["name"]):
        raise ValueError(tr(STALE))
    attribute = body.get("formAttribute", "")
    if (mode or attribute) and chosen.tag not in FORMS:
        raise ValueError(tr("Выберите форму"))
    if attribute:
        creation.validate_name(attribute)
    shell = (chosen.tag in FORMS and not mode) or (body.get("typeOnly") is True and not ref and len(parts) == 2)
    plan.ensure(rel, shell=shell)
    result_ref = plan.field(rel, chain) if chain else ""
    if chosen.tag in FORMS:
        plan.form(rel, mode, attribute)
    changed = plan.publish(preview=preview)
    return dict(path=rel, ref=result_ref, created=bool(changed), paths=changed, objects=plan.objects, **plan.list_warning(),
                **(missing_language(extension) if chosen.tag in FORMS and not attribute else {}))


def main_attribute_plan(source, extension, body, main):
    """The same adoption as the command of the main attribute. The caller adds its draft of the form and publishes."""
    descriptor = body.removesuffix("/Ext/Form.xml") + ".xml"
    plan = BorrowPlan(source, extension)
    plan.ensure(descriptor)
    plan.form(descriptor, "Form", main)
    return plan


def form_stamp(dump, body):
    def stat(project, path):
        try:
            info = project.path(path).stat()
            return (info.st_ino, info.st_mtime_ns, info.st_size)
        except (OSError, ValueError):
            return None

    paths = [body, body.removesuffix("/Ext/Form.xml") + ".xml", body[:-4] + "/Module.bsl"]
    if "/Forms/" in body:
        paths.append(body.partition("/Forms/")[0] + ".xml")
    state = [getattr(dump, "base_configuration", None), getattr(dump, "base_prefix", None)]
    for project in (dump, getattr(dump, "base_dump", None)):
        if project is not None:
            state.extend(stat(project, path) for path in paths)
    # Режим интерфейса основной конфигурации задаёт вид формы в предпросмотре.
    state.append(stat(getattr(dump, "base_dump", None) or dump, "Configuration.xml"))
    return sha256(repr(state).encode()).hexdigest()


def refresh_form(source, extension, body, request):
    if not re.fullmatch(r"(?:\w+/\w+/)*\w+/\w+/Ext/Form\.xml", body):
        raise ValueError(tr("Выберите управляемую форму расширения"))
    descriptor = body.removesuffix("/Ext/Form.xml") + ".xml"
    stamp = form_stamp(extension, body)
    plan = BorrowPlan(source, extension)
    existing = plan.current(body)
    raw = plan.current(descriptor)
    if not raw or not existing or xml(raw)[0].tag not in FORMS or xml(existing).find("BaseForm") is None:
        raise ValueError(tr("Обновление доступно только для заимствованной формы"))
    if request.get("stamp") != stamp or request.get("formRevision") != sha256(existing).hexdigest():
        raise ValueError(tr("Форма или её оригинал изменились. Перечитайте форму перед обновлением."))
    plan.ensure(descriptor)
    plan.form(descriptor, "", "", updating=True)
    if form_stamp(extension, body) != stamp:
        raise ValueError(tr(STALE))
    changed = plan.publish()
    return dict(path=body, paths=changed, updated=bool(changed), **plan.list_warning())


def original_location(extension, rel, request):
    """Follow adopted metadata by UUID through each owner, resolving fresh XML refs."""
    source = extension.base_dump
    parts = object_parts(rel, tr("Выберите заимствованный объект расширения"))
    ext = xml(extension.path(CONFIG))[0]
    origin = xml(source.path(CONFIG))[0]
    if (ext.find("Properties/ConfigurationExtensionPurpose") is None
            or origin.find("Properties/ConfigurationExtensionPurpose") is not None):
        raise ValueError(tr("Неверная привязка расширения к основной конфигурации"))
    for index in range(0, len(parts), 2):
        path = "/".join(parts[:index + 2]) + ".xml"
        name = parts[index + 1]
        for dump, owner in ((extension, ext), (source, origin)):
            if not any(item.text == name and object_path(item.tag, name) == "/".join(parts[index:index+2]) + ".xml"
                       for item in owner.findall("ChildObjects/*")):
                raise ValueError(tr("Объект не зарегистрирован у владельца: {name}", {'name': name}))
        try:
            ext = xml(extension.path(path))[0]
            origin = xml(source.path(path))[0]
        except (OSError, IndexError, ValueError) as error:
            raise ValueError(tr("Не удалось прочитать описание объекта или его оригинала: {name}", {'name': name})) from error
        if object_path(ext.tag, object_name(ext)) != "/".join(parts[index:index + 2]) + ".xml":
            raise ValueError(tr(STALE))
        if (ext.findtext("Properties/ObjectBelonging") != "Adopted" or ext.tag != origin.tag
                or object_name(origin) != name
                or ext.findtext("Properties/ExtendedConfigurationObject", "").lower() != adoption_id(origin)):
            raise ValueError(tr("Не подтверждена связь с оригиналом по UUID: {name}", {'name': name}))
    ref = request.get("ref", "")
    original_ref = "0.0"
    if ref:
        for ext, _ in field_chain(ext, ref, members_only=False):
            uid = ext.findtext("Properties/ExtendedConfigurationObject", "").lower()
            if ext.findtext("Properties/ObjectBelonging") != "Adopted" or not uid:
                raise ValueError(tr("Выбран собственный реквизит расширения"))
            matches = [(node, key) for node, key in indexed(origin, original_ref, "ChildObjects")
                       if node.tag == ext.tag and node.get("uuid", "").lower() == uid]
            if len(matches) != 1:
                raise ValueError(tr("Не найден однозначный оригинал реквизита по UUID: {object_name}", {'object_name': (object_name(ext))}))
            origin, original_ref = matches[0]
    if (ext.tag, object_name(ext)) != (request["kind"], request["name"]):
        raise ValueError(tr(STALE))
    result = dict(path=rel, ref=original_ref if ref else "", name=object_name(origin), kind=origin.tag,
                  uuid=adoption_id(origin))
    if request.get("members"):
        # Forms and templates are registered here by name, their descriptors are separate files.
        result["members"] = [f"{child.tag}.{child.findtext('Properties/Name') or child.text}"
                             for child in origin.findall("ChildObjects/*")]
    return result
