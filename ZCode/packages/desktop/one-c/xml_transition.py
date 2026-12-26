"""One adjacent Designer transition, expressed as non-overlapping edits of the original bytes."""
from language import tr
from dataclasses import dataclass, field
import re
from xml.parsers import expat
from xml.sax.saxutils import escape

from xml_schema import form_fields, form_elements

MD = "http://v8.1c.ru/8.3/MDClasses"
FORM = "http://v8.1c.ru/8.3/xcf/logform"
VERSIONED = {MD, FORM, "http://v8.1c.ru/8.2/roles", "http://v8.1c.ru/8.3/xcf/extrnprops"}
OPEN = re.compile(rb"""<(?:"[^"]*"|'[^']*'|[^"'>])*>""")
ATTR = re.compile(rb"""(\s+)([^\s=]+)\s*=\s*(["'])(.*?)\3""", re.S)
INDENT = re.compile(rb"(?:\r\n|\n|\r)[\t ]*$")


def document_version(raw):
    parser = expat.ParserCreate(namespace_separator="|")

    class Found(Exception):
        pass

    def start(name, attrs):
        if name != MD + "|MetaDataObject" or not attrs.get("version"):
            raise ValueError(tr("Ожидается заголовок MetaDataObject с версией формата"))
        raise Found(attrs["version"])

    parser.StartElementHandler = start
    try:
        parser.Parse(raw, True)
    except Found as result:
        return result.args[0]
    except expat.ExpatError as exc:
        raise ValueError(tr("Некорректный заголовок Configuration.xml · {exc}", {'exc': format(exc)})) from exc
    raise ValueError(tr("Нет заголовка Configuration.xml"))


@dataclass
class Element:
    uri: str
    name: str
    start: int
    empty: bool
    end: int = 0
    children: dict = field(default_factory=dict)


def indentation(raw, pos):
    start = max(raw.rfind(b"\n", 0, pos), raw.rfind(b"\r", 0, pos))
    if start < 0:
        return b""
    if raw[start-1:start+1] == b"\r\n":
        start -= 1
    match = INDENT.match(raw, start, pos)
    return match[0] if match else b""


class Transition:
    def __init__(self, source, target, forward):
        self.source, self.target = source, target
        self.delta = target if forward else source
        self.forward = forward
        self.identity = source == target
        self.old_controls = form_elements(source.version)
        self.new_controls = form_elements(target.version)

    def header(self, opening, attrs, root, edits):
        if self.identity and not root:
            return
        fields = {m[2]: m for m in ATTR.finditer(opening.string, opening.start(), opening.end())}
        if root:
            if "version" not in attrs:
                raise ValueError(tr("В заголовке документа отсутствует версия XML"))
            if attrs["version"] != self.source.version:
                raise ValueError(tr("Версия документа {value}, у конфигурации {version}", {'value': format(attrs["version"]), 'version': format(self.source.version)}))
            if self.identity:
                return
            version = fields[b"version"]
            edits.append((*version.span(4), self.target.version.encode()))
        for key, (uri, anchor) in self.delta.namespaces.items():
            name = b"xmlns:" + key.encode()
            item = fields.get(name)
            before = fields.get(b"xmlns:" + anchor.encode())
            if item and item[4] != uri.encode():
                raise ValueError(tr("Конфликт пространства имён {key}", {'key': format(key)}))
            if self.forward and before and not item:
                edits.append((before.start(), before.start(), before[1] + name + b'="' + uri.encode() + b'"'))
            if not self.forward and item:
                edits.append((*item.span(), b""))

    def properties(self, raw, kind, props, edits):
        for anchor, additions in self.delta.additions.get(kind, {}).items():
            if self.forward:
                if any(name in props for name in additions):
                    raise ValueError(tr("{kind} содержит свойства другого профиля после {anchor}", {'kind': format(kind), 'anchor': format(anchor)}))
                if anchor not in props:
                    raise ValueError(tr("Для вставки свойств {kind} отсутствует {anchor}", {'kind': format(kind), 'anchor': format(anchor)}))
                point = props[anchor]
                tag = re.match(rb"<([^\s/>]+)", raw[point.start:point.end])[1]
                prefix = tag[:-len(anchor)]
                pad = indentation(raw, point.start)
                block = bytearray()
                for key, value in additions.items():
                    name = prefix + key.encode()
                    block += pad + b"<" + name
                    block += b">" + escape(value).encode() + b"</" + name + b">" if value else b"/>"
                edits.append((point.end, point.end, bytes(block)))
            else:
                for name, default in additions.items():
                    item = props.get(name)
                    if not item:
                        continue
                    data = raw[item.start:item.end]
                    tag = re.match(rb"<([^\s/>]+)", data)[1]
                    expected = b"<" + tag + b">" + escape(default).encode() + b"</" + tag + b">"
                    if data != expected and (default or data != b"<" + tag + b"/>"):
                        raise ValueError(tr("{kind}.{name} нельзя удалить без потери данных", {'kind': format(kind), 'name': format(name)}))
                    edits.append((item.start - len(indentation(raw, item.start)), item.end, b""))

    def scalar(self, raw, owner, item, edits, *, form=False):
        key = item.name
        mapping = self.delta.spellings.get((owner, key))
        unsupported = self.delta.added_values.get((owner, key), ()) if not self.forward else ()
        field = None
        if form:
            old = form_fields(self.source.version, owner).get(key)
            field = form_fields(self.target.version, owner).get(key)
            if old and not field:
                raise ValueError(tr("Свойство {owner}.{key} не поддерживается в {version}", {'owner': format(owner), 'key': format(key), 'version': format(self.target.version)}))
            if field == old or not field or field.kind not in ("choice", "bool"):
                field = None
        compatibility = owner == "Configuration" and key in ("CompatibilityMode", "ConfigurationExtensionCompatibilityMode")
        if not mapping and not field and not compatibility and not unsupported:
            return
        opening = OPEN.match(raw, item.start)
        end = raw.rfind(b"</", opening.end(), item.end)
        content = raw[opening.end():end] if end >= 0 else b""
        value = content.decode("utf8")
        if b"<" in content:
            raise ValueError(tr("Сложное значение {owner}.{key} требует проверки", {'owner': format(owner), 'key': format(key)}))
        if value in unsupported:
            raise ValueError(tr("{owner}.{key}={value} не поддерживается в {version}", {'owner': format(owner), 'key': format(key), 'value': format(value), 'version': format(self.target.version)}))
        if mapping and not self.forward:
            mapping = {v: k for k, v in mapping.items()}
        result = (mapping or {}).get(value, value)
        if compatibility and result.startswith("Version"):
            def parts(version):
                return tuple(int(x) for x in version.removeprefix("Version").split("_"))
            if parts(result) > parts(self.target.compatibility):
                raise ValueError(tr("{key}={value} новее {compatibility}", {'key': format(key), 'value': format(value), 'compatibility': format(self.target.compatibility)}))
        if compatibility and mapping and value not in mapping:
            raise ValueError(tr("Нестандартный {key}={value} требует явного решения", {'key': format(key), 'value': format(value)}))
        if field and field.editor(result) == "readonly":
            raise ValueError(tr("{owner}.{key}={value} не поддерживается в {version}", {'owner': format(owner), 'key': format(key), 'value': format(value), 'version': format(self.target.version)}))
        if result != value:
            edits.append((opening.end(), end, result.encode()))

    def apply(self, raw):
        edits, stack = [], []
        parser = expat.ParserCreate(namespace_separator="|")
        removed = set() if self.forward else set(self.delta.kinds)
        removed_ns = {} if self.forward else {uri: key for key, (uri, _) in self.delta.namespaces.items()}

        def declaration(prefix, uri):
            if uri in removed_ns and prefix != removed_ns[uri]:
                raise ValueError(tr("Нестандартный префикс пространства имён {uri}", {'uri': format(uri)}))

        def check_prefix(value):
            for key in removed_ns.values():
                if key + ":" in value:
                    raise ValueError(tr("Используется пространство имён {key}", {'key': format(key)}))

        def start(qname, attrs):
            uri, _, name = qname.rpartition("|")
            pos = parser.CurrentByteIndex
            if not stack:
                if not uri.startswith("http://v8.1c.ru/"):
                    raise OtherDocument
                if raw[pos:pos+1] != b"<":
                    raise ValueError(tr("Для конвертации требуется XML в UTF-8"))
            if self.identity and stack:
                return
            if removed_ns:
                if uri in removed_ns or any(attr.rpartition("|")[0] in removed_ns for attr in attrs):
                    raise ValueError(tr("Используется удаляемое пространство имён"))
                for value in attrs.values():
                    check_prefix(value)
            if uri == MD and name in removed:
                raise ValueError(tr("{name} не поддерживается в {version}", {'name': format(name), 'version': format(self.target.version)}))
            if uri == FORM and name in self.old_controls and name not in self.new_controls:
                raise ValueError(tr("Элемент формы {name} не поддерживается в {version}", {'name': format(name), 'version': format(self.target.version)}))
            opening = OPEN.match(raw, pos)
            if not stack or raw.find(b"xmlns:", pos, opening.end()) >= 0:
                versioned = uri in VERSIONED or attrs.get("version", "").startswith("2.")
                self.header(opening, attrs, not stack and versioned, edits)
            stack.append(Element(uri, name, pos, raw[opening.end()-2:opening.end()] == b"/>"))

        def end(qname):
            if self.identity:
                return
            item = stack.pop()
            if not stack:
                return
            parent = stack[-1]
            pos = parser.CurrentByteIndex
            item.end = pos if item.empty else raw.index(b">", pos) + 1
            if item.uri == parent.uri == MD:
                if item.name == "Properties":
                    self.properties(raw, parent.name, item.children, edits)
                elif parent.name == "Properties" and len(stack) >= 2:
                    if item.name in parent.children:
                        raise ValueError(tr("Повтор свойства {name}", {'name': format(item.name)}))
                    parent.children[item.name] = item
                    self.scalar(raw, stack[-2].name, item, edits)
            if item.uri == parent.uri == FORM and parent.name in self.old_controls:
                self.scalar(raw, parent.name, item, edits, form=True)

        class OtherDocument(Exception):
            pass

        def reject_dtd(*args):
            raise ValueError(tr("XML с DTD требует отдельной проверки"))

        if removed_ns:
            parser.StartNamespaceDeclHandler = declaration
            parser.CharacterDataHandler = check_prefix
            parser.buffer_text = True
        parser.StartDoctypeDeclHandler = reject_dtd
        parser.StartElementHandler = start
        parser.EndElementHandler = end
        try:
            parser.Parse(raw, True)
        except OtherDocument:
            return raw
        except expat.ExpatError as exc:
            raise ValueError(tr("Некорректный XML · {exc}", {'exc': format(exc)})) from exc
        if not edits:
            return raw
        result = bytearray()
        cursor = 0
        for begin, end, data in sorted(edits, key=lambda edit: edit[0]):
            if cursor > begin:
                raise ValueError(tr("Пересечение правил преобразования XML"))
            result += raw[cursor:begin] + data
            cursor = end
        result += raw[cursor:]
        return bytes(result)
