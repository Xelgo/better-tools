"""Designer template companions. Paths and formats are determined by the descriptor."""
import hashlib
import json
import re
from xml.etree import ElementTree as ET


TYPES = {
    "SpreadsheetDocument": "Табличный документ",
    "TextDocument": "Текстовый документ",
    "BinaryData": "Двоичные данные",
    "ActiveDocument": "Active document",
    "HTMLDocument": "HTML-документ",
    "GeographicalSchema": "Географическая схема",
    "GraphicalSchema": "Графическая схема",
    "DataCompositionSchema": "Схема компоновки данных",
    "DataCompositionAppearanceTemplate": "Макет оформления компоновки данных",
    "AddIn": "Внешняя компонента",
}
SCHEMES = {
    "GraphicalSchema": {"GraphicalSchema"},
    "GeographicalSchema": {"GeographicalScheme", "GeographicalSchema"},
}
FILES = {**dict.fromkeys(("BinaryData", "ActiveDocument", "AddIn"), "Template.bin"),
         **dict.fromkeys(SCHEMES, "Template.xml")}
RESOURCE = re.compile(r"(?P<base>CommonTemplates/\w+|(?:\w+/)+Templates/\w+)/Ext/"
                      r"(?P<file>Template\.(?:bin|txt|xml)|Template/[\w-]+\.html)")
LIMIT = 128 * 1024 * 1024


def upload(stream, size):
    # A single JSON line carries the usual create/save command. The rest is opaque.
    if not 0 < size <= LIMIT + 65536:
        raise ValueError("Максимальный размер файла макета — 128 МБ")
    header = stream.readline(min(size, 65536))
    if not header.endswith(b"\n"):
        raise ValueError("Неверный заголовок файла макета")
    body = json.loads(header)
    if not isinstance(body, dict):
        raise ValueError("Неверный формат запроса")
    length = size - len(header)
    if length > LIMIT:
        raise ValueError("Максимальный размер файла макета — 128 МБ")
    body["templateFile"] = stream.read(length)
    if len(body["templateFile"]) != length:
        raise ValueError("Файл макета передан не полностью")
    return body


def validate(kind, raw):
    if kind not in FILES or not isinstance(raw, bytes) or len(raw) > LIMIT:
        raise ValueError("Выберите файл макета размером до 128 МБ")
    if kind in SCHEMES:
        try:
            if b"<!DOCTYPE" not in raw and b"\0" not in raw:
                root = ET.fromstring(raw)
                if root.tag.rpartition("}")[2] in SCHEMES[kind]:
                    return
        except ET.ParseError:
            pass
        raise ValueError(f"Нужен XML выгрузки 1С для типа «{TYPES[kind]}»")


def entries(kind, ext):
    if kind in FILES:
        yield FILES[kind], "templateFile", TYPES[kind]
    elif kind == "TextDocument":
        yield "Template.txt", "plaintext", TYPES[kind]
    elif kind == "HTMLDocument":
        folder = ext / "Template"
        pages = sorted((p for p in folder.glob("*.html") if re.fullmatch(r"[\w-]+\.html", p.name)
                        and p.is_file()), key=lambda p: (p.stem != "ru", p.name))
        for page in pages:
            yield "Template/" + page.name, "html", TYPES[kind] + " · " + page.stem


class Resource:
    def __init__(self, dump, rel, match, owner, source, obj):
        base = match["base"]
        self.owner = owner
        self.source = source
        tag = "CommonTemplate" if base.startswith("CommonTemplates/") else "Template"
        if obj.tag.rpartition("}")[2] != tag or obj.findtext("{*}Properties/{*}Name") != self.owner.stem:
            raise ValueError("Не найдено описание макета")
        self.kind = obj.findtext("{*}Properties/{*}TemplateType")
        self.path = dump.path(rel)
        if self.path != dump.root / rel or (self.path.exists() and
                (not self.path.is_file() or self.path.stat().st_nlink != 1)):
            raise ValueError("Недопустимый путь файла макета")
        ext = self.owner.with_suffix("") / "Ext"
        if not any(file == match["file"] for file, _, _ in entries(self.kind, ext)):
            raise ValueError("Файл не соответствует типу макета")
        self.support = dump.support
        self.mode, self.uid = dump.permission(base + ".xml", self.source, self.support)
        self.raw = self.path.read_bytes() if self.path.exists() else None

    def revision(self, raw):
        digest = hashlib.sha256(self.source)
        if raw is not None:
            digest.update(b"\0")
            digest.update(raw)
        return digest.hexdigest()

    def document(self, raw):
        doc = dict(revision=self.revision(raw), support=self.mode, supportId=self.uid,
                   size=len(raw) if raw is not None else None)
        if self.kind not in FILES:
            doc["text"] = (raw or b"").decode("utf-8-sig")
        return doc


def resource(dump, rel):
    match = RESOURCE.fullmatch(rel)
    if not match:
        return None
    descriptor = match["base"] + ".xml"
    owner = dump.path(descriptor)
    if owner != dump.root / descriptor:
        raise ValueError("Недопустимый путь описания макета")
    if match["file"] == "Template.xml" and not owner.is_file():
        return None
    source = owner.read_bytes()
    obj = ET.fromstring(source)[0]
    if match["file"] == "Template.xml" and obj.findtext("{*}Properties/{*}TemplateType") not in SCHEMES:
        return None
    return Resource(dump, rel, match, owner, source, obj)
