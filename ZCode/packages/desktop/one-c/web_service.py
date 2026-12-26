"""Designer WebService fields with namespace-sensitive values."""
from language import tr
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from xdto_schema import XS, BUILTINS

LABELS = {
    "Namespace": "URI пространства имен",
    "XDTOPackages": "Пакеты XDTO",
    "DescriptorFileName": "Имя файла публикации",
    "ReuseSessions": "Повторное использование сеансов",
    "SessionMaxAge": "Время жизни сеанса",
    "XDTOReturningValueType": "Тип возвращаемого значения",
    "XDTOValueType": "Тип значения",
    "Nillable": "Возможно пустое значение",
    "Transactioned": "В транзакции",
    "ProcedureName": "Имя процедуры",
    "DataLockControlMode": "Режим управления блокировкой данных",
    "TransferDirection": "Направление передачи",
}
TYPES = {"XDTOReturningValueType", "XDTOValueType"}


def type_names(raw, root):
    # A prefix is often declared on the value itself and reused by its siblings.
    elements = iter(root.iter())
    stack, pending, names = [{}], {}, {}
    for event, item in ET.iterparse(BytesIO(raw), events=("start-ns", "start", "end")):
        if event == "start-ns":
            pending[item[0]] = item[1]
        elif event == "start":
            el = next(elements)
            stack.append(stack[-1] | pending if pending else stack[-1])
            pending = {}
            if el.tag in TYPES and not len(el) and not el.attrib:
                token = (el.text or "").strip()
                prefix, _, name = token.rpartition(":")
                uri = stack[-1].get(prefix)
                if uri and name:
                    names[el] = f"{name} ({uri})"
                elif not token:
                    names[el] = ""
        else:
            stack.pop()
    return names


def encode_type(tag, value):
    match = re.fullmatch(r"([^\W\d][\w.-]*) \(([^\s{}]+)\)", value)
    if not match:
        raise ValueError(tr("Укажите тип XDTO в виде Имя (URI пространства имен)"))
    name, uri = match.groups()
    if uri == XS and name not in BUILTINS:
        raise ValueError(tr("Неизвестный тип XML Schema"))
    prefix = "xs" if uri == XS else "t"
    return f"<{tag} xmlns:{prefix}={quoteattr(uri)}>{prefix}:{name}</{tag}>".encode()


def package_values(field):
    if field.attrib or (field.text or "").strip():
        return None
    values = []
    for item in field:
        value = item.find("Value")
        if item.tag != "Item" or value is None or len(value) or not value.text or len(item.findall("Value")) != 1:
            return None
        values.append(value.text)
    return "\n".join(values)


def encode_packages(raw, path, before, value, spans):
    items = [v.strip() for v in value.splitlines() if v.strip()]
    if len(set(items)) != len(items):
        raise ValueError(tr("В списке пакетов XDTO есть повторы"))
    paths = {v: f"{path}.{i}" for i, v in enumerate(before.splitlines())}
    opening = b"<XDTOPackages>"
    if path:
        locations = spans(raw, set(paths.values()) | {path}, whole=True)
        start, end = locations[path]
        if b"<!--" in raw[start:end] or b"<?" in raw[start:end] or b"<![CDATA[" in raw[start:end]:
            raise ValueError(tr("Список пакетов содержит дополнительные данные XML"))
        # Keep declarations inherited by the original items.
        opening = raw[start:raw.index(b">", start)].rstrip(b"/") + b">"
    result = []
    for token in items:
        if token in paths:
            left, right = locations[paths[token]]
            result.append(raw[left:right])
            continue
        if re.fullmatch(r"XDTOPackage\.\w+", token):
            kind = "xr:MDObjectRef"
        elif re.fullmatch(r"[A-Za-z][\w+.-]*:[^\s{}]+", token):
            kind = "xs:string"
        else:
            raise ValueError(tr("Укажите URI пакета XDTO или ссылку XDTOPackage.Имя"))
        result.append(('<xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>'
                       f'<xr:Value xsi:type="{kind}">{escape(token)}</xr:Value></xr:Item>').encode())
    if not result:
        return b"<XDTOPackages/>"
    return opening + b"".join(result) + b"</XDTOPackages>"
