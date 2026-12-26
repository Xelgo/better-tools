"""Offline XDTO name resolution and XSD 1.0 projection. Never dereference an import URI."""
from language import tr
import re
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

XS = "http://www.w3.org/2001/XMLSchema"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
XDTO = "http://v8.1c.ru/8.1/xdto"
CORE = "http://v8.1c.ru/8.1/data/core"
BUILTINS = """string boolean decimal float double duration dateTime time date gYearMonth gYear gMonthDay
gDay gMonth hexBinary base64Binary anyURI QName NOTATION normalizedString token language NMTOKEN NMTOKENS
Name NCName ID IDREF IDREFS ENTITY ENTITIES integer nonPositiveInteger negativeInteger long int short byte
nonNegativeInteger unsignedLong unsignedInt unsignedShort unsignedByte positiveInteger anySimpleType anyType""".split()
FACETS = "length minLength maxLength whiteSpace minInclusive minExclusive maxInclusive maxExclusive totalDigits fractionDigits".split()
FIELDS = {
    "package": "targetNamespace elementFormQualified attributeFormQualified",
    "import": "namespace",
    "property": "name ref type lowerBound upperBound nillable fixed default form localName qualified",
    "objectType": "name base open abstract mixed ordered sequenced",
    "valueType": "name base variety itemType memberTypes " + " ".join(FACETS),
    "enumeration": "value",
    "pattern": "value",
}
CHILDREN = {"package": ["import", "property", "valueType", "objectType"],
            "property": ["valueType", "objectType"], "objectType": ["property"],
            "valueType": ["enumeration", "pattern", "valueType"]}
REFS = {"ref", "type", "base", "itemType"}
FLAGS = "elementFormQualified attributeFormQualified nillable fixed qualified open abstract mixed ordered sequenced".split()
NAME = re.compile(r"[^\W\d][\w.-]*")
OPTIONS = {"form": ("Element", "Attribute", "Text"), "variety": ("Atomic", "List", "Union"),
           "whiteSpace": ("preserve", "replace", "collapse"), **{k: ("true", "false") for k in FLAGS}}


def split(value, own):
    if value.startswith("xs:"):
        return XS, value[3:]
    if value.startswith("{") and "}" in value:
        ns, _, name = value[1:].partition("}")
        return ns, name
    return own, value


def validate(root, packages, imported):
    issues = []
    own = root["values"].get("targetNamespace", "")
    groups = {"import": {}, "type": {}, "property": {}}

    def error(n, message):
        issues.append(dict(id=n["id"], message=message))

    if not own or re.search(r'[\s{}]', own) or own in (XS, XSI, XDTO):
        error(root, tr("Укажите пространство имён пакета без пробелов и фигурных скобок"))
    elif own in packages:
        error(root, tr("Пространство имён уже занято другим пакетом: {own}", {'own': own}))
    for n in root["children"]:
        a, k = n["values"], n["kind"]
        if k == "import":
            key = a.get("namespace", "")
            if key in packages and packages[key] is None:
                error(n, tr("Найдено несколько пакетов с пространством имён «{key}»", {'key': format(key)}))
            elif not key or key == own or key not in imported:
                error(n, tr("Импортируемый пакет типов «{key}» не определён", {'key': format(key)}))
        else:
            key = a.get("name", "")
        group = groups[k if k in groups else "type"]
        if key and key in group:
            error(n, tr("Имя или пространство имён повторяется: {key}", {'key': key}))
        group[key] = n

    def resolve(n, key, value):
        ns, name = split(value, own)
        target = "property" if key == "ref" else "type"
        kind = None
        if ns == own:
            other = groups[target].get(name)
            kind = other and other["kind"]
        elif ns == XS and name in BUILTINS and target == "type":
            kind = "objectType" if name == "anyType" else "valueType"
        elif ns in groups["import"]:
            kind = imported.get(ns, {}).get(target, {}).get(name)
        elif ns != XS:
            error(n, tr("Добавьте директиву импорта: {ns}", {'ns': ns}))
            return
        if not kind:
            error(n, tr("Не найдена ссылка: {value}", {'value': value}))
        elif key == "ref":
            form = (groups["property"][name]["values"].get("form", "Element") if ns == own else
                    imported[ns].get("forms", {}).get(name, "Element"))
            if form != n["values"].get("form", "Element"):
                error(n, tr("Форма свойства не совпадает с формой по ссылке: {value}", {'value': value}))
        elif key == "base" and kind != n["kind"] and not (n["kind"] == "objectType" and kind == "valueType"):
            error(n, tr("Несовместимый базовый тип: {value}", {'value': value}))
        elif kind == "objectType" and (key in ("itemType", "memberTypes") or
                                      n["values"].get("form") in ("Attribute", "Text")):
            error(n, tr("Требуется тип значения: {value}", {'value': value}))

    def check(n, parent):
        a, k, children = n["values"], n["kind"], n["children"]
        name = a.get("name", "")
        top = parent == "package"
        if k in ("objectType", "valueType", "property") and (top or k == "property") and not (
                k == "property" and a.get("ref") and not name):
            if not NAME.fullmatch(name):
                error(n, tr("Неверное или пустое имя: {name}", {'name': name}))
        if a.get("localName") and not NAME.fullmatch(a["localName"]):
            error(n, tr("Неверное локальное имя"))
        for key, value in a.items():
            if key in OPTIONS and value not in OPTIONS[key]:
                error(n, tr("Недопустимое значение {key}: {value}", {'key': format(key), 'value': format(value)}))
            if key in REFS and value:
                resolve(n, key, value)
            if key == "memberTypes":
                for v in value.split():
                    resolve(n, key, v)
        numbers = {}
        for key in ("lowerBound", "upperBound", "length", "minLength", "maxLength", "totalDigits", "fractionDigits"):
            if key not in a:
                continue
            value = a[key]
            if not re.fullmatch(r"[0-9]{1,9}", value) and not (key == "upperBound" and value == "-1"):
                error(n, tr("Недопустимое число: {key}", {'key': key}))
            else:
                numbers[key] = int(value)
        if k == "property":
            if sum((bool(a.get("ref")), bool(a.get("type")), len(children))) > 1:
                error(n, tr("Выберите один источник типа: ссылка, тип или вложенное определение"))
            if a.get("form") == "Attribute" and any(c["kind"] == "objectType" for c in children):
                error(n, tr("Атрибуту требуется тип значения"))
            if top and (a.get("ref") or a.get("form") == "Text"):
                error(n, tr("Глобальному свойству нужно собственное определение"))
            low, high = numbers.get("lowerBound", 1), numbers.get("upperBound", 1)
            if high != -1 and high < low:
                error(n, tr("Минимальное количество превышает максимальное"))
            if a.get("form") in ("Attribute", "Text") and (high != 1 or low > 1):
                error(n, tr("Атрибут или текст не может повторяться"))
            if a.get("fixed") == "true" and "default" not in a:
                error(n, tr("Укажите фиксированное значение"))
        if k == "objectType":
            used = set()
            for child in children:
                v = child["values"]
                key = v.get("localName") or v.get("name") or v.get("ref")
                if key in used and key:
                    error(child, tr("Имя свойства повторяется: {key}", {'key': key}))
                used.add(key)
            if sum(c["values"].get("form") == "Text" for c in children) > 1:
                error(n, tr("Допустимо одно текстовое свойство"))
        if k == "valueType":
            variety = a.get("variety", "Atomic")
            nested = [c for c in children if c["kind"] == "valueType"]
            required = {"Atomic": "base", "Union": "memberTypes", "List": "itemType"}.get(variety)
            if variety != "Atomic" and not a.get(required) and not nested:
                error(n, tr("Не указан базовый тип, тип элемента или состав объединения"))
            if any(a.get(key) for key in ("base", "itemType", "memberTypes") if key != required):
                error(n, tr("Тип не соответствует варианту определения"))
            if variety != "Union" and len(nested) + bool(a.get(required)) > 1:
                error(n, tr("Лишнее вложенное определение типа"))
            if numbers.get("minLength", 0) > numbers.get("maxLength", 10**10):
                error(n, tr("Минимальная длина превышает максимальную"))
            if "length" in numbers and not numbers.get("minLength",0) <= numbers["length"] <= numbers.get("maxLength",10**10):
                error(n, tr("Длина вне указанного диапазона"))
            if numbers.get("totalDigits") == 0 or numbers.get("fractionDigits", 0) > numbers.get("totalDigits", 10**10):
                error(n, tr("Проверьте общее и дробное количество цифр"))
            if ("minInclusive" in a and "minExclusive" in a) or ("maxInclusive" in a and "maxExclusive" in a):
                error(n, tr("Укажите один вариант каждой границы"))
            try:
                lo = Decimal(a.get("minInclusive", a.get("minExclusive", "-Infinity")))
                hi = Decimal(a.get("maxInclusive", a.get("maxExclusive", "Infinity")))
                if lo > hi or lo == hi and ("minExclusive" in a or "maxExclusive" in a):
                    error(n, tr("Неверный диапазон значений"))
            except InvalidOperation:
                pass
        for child in children:
            check(child, k)

    check(root, "")
    # 递归的对象属性是合法的，继承、列表和联合定义则不能引用自身。
    done, active = set(), set()
    for name in groups["type"]:
        pending = [(name, False)]
        while pending:
            key, exiting = pending.pop()
            if exiting:
                active.remove(key)
                done.add(key)
                continue
            if key in done or key not in groups["type"]:
                continue
            n = groups["type"][key]
            if key in active:
                error(n, tr("Цикл определений типов: {key}", {'key': key}))
                continue
            active.add(key)
            pending.append((key, True))
            values = n["values"]
            for ref in ("base","memberTypes","itemType"):
                for token in values.get(ref, "").split():
                    ns, local = split(token, own)
                    if ns == own:
                        pending.append((local, False))
    return issues


def schema(root, imported=None):
    a = root["values"]
    own = a["targetNamespace"]
    imported = imported or {}
    simple_types = {n["values"]["name"] for n in root["children"] if n["kind"] == "valueType"}
    names = {n["values"]["name"]: n["values"].get("localName") or n["values"]["name"]
             for n in root["children"] if n["kind"] == "property"}
    prefixes = {own: "tns", XS: "xs"}
    result = ET.Element("xs:schema", {"xmlns:xs": XS, "targetNamespace": own, "xmlns:tns": own})
    for part in ("element", "attribute"):
        result.set(part+"FormDefault", "qualified" if a.get(part+"FormQualified") == "true" else "unqualified")
    for node in root["children"]:
        if node["kind"] == "import":
            ns = node["values"]["namespace"]
            if ns == XS:
                continue
            prefixes[ns] = f"p{len(prefixes)-1}"
            result.set("xmlns:" + prefixes[ns], ns)
            ET.SubElement(result, "xs:import", namespace=ns)

    def simple_base(value):
        ns, key = split(value, own)
        if ns == XS:
            return key != "anyType"
        if ns == own:
            return key in simple_types
        return imported.get(ns, {}).get("type", {}).get(key) == "valueType"

    def q(value, ref=False):
        ns, key = split(value, own)
        if ref:
            # XDTO 按属性名引用，XSD 则引用全局声明的 XML 局部名。
            xml_names = names if ns == own else imported.get(ns, {}).get("xmlNames", {})
            key = xml_names.get(key, key)
        return prefixes[ns] + ":" + key

    def emit(n, parent, top=False):
        a, k, children = n["values"], n["kind"], n["children"]
        attrs = {"name": a["name"]} if top else {}
        if k == "valueType":
            el = ET.SubElement(parent, "xs:simpleType", attrs)
            variant = a.get("variety", "Atomic")
            tag = {"Atomic": "restriction", "List": "list", "Union": "union"}[variant]
            inner = ET.SubElement(el, "xs:" + tag)
            if variant == "Atomic" and not a.get("base") and not any(c["kind"] == "valueType" for c in children):
                inner.set("base", "xs:string")
            for key in ("base", "itemType", "memberTypes"):
                if a.get(key):
                    inner.set(key, " ".join(q(v) for v in a[key].split()))
            for child in children:
                if child["kind"] == "valueType":
                    emit(child, inner)
            facets = [c for c in children if c["kind"] in ("pattern", "enumeration")]
            if variant != "Atomic" and (facets or any(f in a for f in FACETS)):
                el.remove(inner)
                wrap = ET.SubElement(el, "xs:restriction")
                ET.SubElement(wrap, "xs:simpleType").append(inner)
                inner = wrap
            for key in FACETS:
                if key in a and not ("length" in a and key in ("minLength","maxLength")):
                    ET.SubElement(inner, "xs:"+key, value=a[key])
            for child in facets:
                ET.SubElement(inner, "xs:"+child["kind"], value=child["values"].get("value", ""))
        elif k == "property":
            attr = a.get("form") == "Attribute"
            tag = "xs:attribute" if attr else "xs:element"
            name = a.get("localName") or a.get("name")
            el = ET.SubElement(parent, tag)
            if a.get("ref"):
                el.set("ref", q(a["ref"], ref=True))
            else:
                el.set("name", name)
                if a.get("type"):
                    el.set("type", q(a["type"]))
                if not attr and a.get("nillable") == "true":
                    el.set("nillable", "true")
                if not top and "qualified" in a:
                    el.set("form", "qualified" if a["qualified"] == "true" else "unqualified")
            if not top and not attr:
                el.set("minOccurs", a.get("lowerBound", "1"))
                upper = a.get("upperBound", "1")
                el.set("maxOccurs", "unbounded" if upper == "-1" else upper)
            if not top and attr and a.get("lowerBound", "1") == "1" and "default" not in a:
                el.set("use", "required")
            if "default" in a:
                el.set("fixed" if a.get("fixed") == "true" else "default", a["default"])
            for child in children:
                emit(child, el)
        elif k == "objectType":
            elements, attributes, text = [], [], []
            for child in children:
                form = child["values"].get("form", "Element")
                {"Element": elements, "Attribute": attributes, "Text": text}[form].append(child)
            if a.get("abstract") == "true" and top:
                attrs["abstract"] = "true"
            simple = (text or simple_base(a.get("base", ""))) and not elements and a.get("open") != "true"
            if not simple and (text or a.get("mixed") == "true"):
                attrs["mixed"] = "true"
            el = ET.SubElement(parent, "xs:complexType", attrs)
            if a.get("base") or simple:
                content = ET.SubElement(el, "xs:simpleContent" if simple else "xs:complexContent")
                base = a.get("base") or text[0]["values"].get("type", "xs:string")
                el = ET.SubElement(content, "xs:extension", base=q(base))
            opened = a.get("open") == "true"
            if elements or opened:
                unordered = a.get("ordered") == "false"
                if unordered and not opened and not a.get("base") and all(c["values"].get("upperBound","1") == "1" for c in elements):
                    group = ET.SubElement(el, "xs:all")
                elif unordered:
                    group = ET.SubElement(el, "xs:choice", minOccurs="0", maxOccurs="unbounded")
                else:
                    group = ET.SubElement(el, "xs:sequence")
                for child in elements:
                    emit(child, group)
                if opened:
                    ET.SubElement(group, "xs:any", namespace="##other", processContents="lax", minOccurs="0", maxOccurs="unbounded")
            for child in attributes:
                emit(child, el)
            if opened:
                ET.SubElement(el, "xs:anyAttribute", processContents="lax")

    for node in root["children"]:
        if node["kind"] != "import":
            emit(node, result, True)
    ET.indent(result, space="  ")
    return ET.tostring(result, encoding="utf-8", xml_declaration=True).decode()
