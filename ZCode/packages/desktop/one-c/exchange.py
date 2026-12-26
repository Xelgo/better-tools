"""Designer exchange plan composition. Patch only explicitly changed Item elements."""
from language import tr
from hashlib import sha256
from pathlib import Path
import re
from xml.sax.saxutils import escape

from metadata import LABELS, object_path, xml
from properties import _spans


KINDS = (
    "Constant", "Catalog", "Document", "Sequence", "ChartOfCharacteristicTypes",
    "ChartOfAccounts", "ChartOfCalculationTypes", "InformationRegister",
    "AccumulationRegister", "AccountingRegister", "CalculationRegister", "BusinessProcess", "Task",
    "ExchangePlan",
)


def matches(path):
    return path.name.lower() == "content.xml" and path.parent.name.lower() == "ext"


def owner_path(rel):
    p = Path(rel)
    if (not matches(p) or len(p.parts) != 4 or p.parts[0] != "ExchangePlans"
            or ".." in p.parts or rel != p.as_posix()):
        raise ValueError(tr("Неверный путь состава плана обмена"))
    return object_path("ExchangePlan", p.parts[1])


def empty(version):
    if not re.fullmatch(r"\d+\.\d+", version):
        raise ValueError(tr("Неизвестная версия выгрузки"))
    return ('<?xml version="1.0" encoding="UTF-8"?>\r\n'
            '<ExchangePlanContent xmlns="http://v8.1c.ru/8.3/xcf/extrnprops" '
            'xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
            f'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="{version}"/>').encode("utf-8-sig")


class ExchangeContent:
    def __init__(self, dump, rel):
        descriptor = owner_path(rel)
        path, self.owner = dump.path(rel), dump.path(descriptor)
        if path != dump.root / rel or self.owner != dump.root / descriptor:
            raise ValueError(tr("Путь плана обмена содержит ссылку"))
        self.source = self.owner.read_bytes()
        plan = xml(self.source)
        cfg = xml(dump.path("Configuration.xml"))
        members = cfg.findall("Configuration/ChildObjects/*")
        if (plan.findtext("ExchangePlan/Properties/Name") != self.owner.stem or
                not any(e.tag == "ExchangePlan" and (e.text or "").strip() == self.owner.stem for e in members)):
            raise ValueError(tr("План обмена не найден в конфигурации"))
        self.support = dump.support
        self.mode, self.uid = dump.permission(rel, support=self.support)
        self.version = plan.get("version", cfg.get("version", ""))
        self.available = {kind: [] for kind in KINDS}
        self.allowed = set()
        for entry in members:
            name = (entry.text or "").strip()
            if entry.tag in self.available and name:
                self.available[entry.tag].append(name)
                self.allowed.add(f"{entry.tag}.{name}")
        self.read(path.read_bytes() if path.exists() else None)

    def revision(self, raw):
        return sha256(sha256(self.source).digest() + (b"0" if raw is None else b"1" + raw)).hexdigest()

    def read(self, raw):
        self.raw = raw
        self.buffer = raw if raw is not None else empty(self.version)
        if b"<!DOCTYPE" in self.buffer or not re.search(rb"<ExchangePlanContent[\s/>]", self.buffer):
            raise ValueError(tr("Неподдерживаемый формат Content.xml"))
        root = xml(self.buffer)
        if root.tag != "ExchangePlanContent":
            raise ValueError(tr("В Content.xml нет состава плана обмена"))
        self.members, self.paths = {}, {}
        seen = set()
        for i, item in enumerate(root):
            if item.tag != "Item":
                continue
            ref = item.findtext("Metadata", "").strip()
            auto = item.findtext("AutoRecord", "").strip()
            if not ref or ref.casefold() in seen or len(item.findall("Metadata")) != 1:
                raise ValueError(tr("Пустая или повторная ссылка в составе плана обмена {ref}", {'ref': ref}))
            if auto not in ("Allow", "Deny") or len(item.findall("AutoRecord")) != 1:
                raise ValueError(tr("Проверьте авторегистрацию объекта {ref}", {'ref': ref}))
            seen.add(ref.casefold())
            self.members[ref] = auto
            self.paths[ref] = (f"0.{i}", item)

    def document(self):
        groups = [dict(kind=k, label=LABELS[k], names=names)
                  for k, names in self.available.items() if names]
        return dict(revision=self.revision(self.raw), support=self.mode, supportId=self.uid,
                    exists=self.raw is not None, exchange=dict(groups=groups, members=self.members))

    def patch(self, changes):
        if not isinstance(changes, dict) or not changes:
            raise ValueError(tr("Нет изменений состава"))
        raw = self.buffer
        newline = "\r\n" if b"\r\n" in raw else "\n"
        updates, remove, additions = {}, set(), []
        seen = {ref.casefold() for ref in self.members}
        for ref, value in changes.items():
            if value not in ("Allow", "Deny", None):
                raise ValueError(tr("Неизвестное значение авторегистрации"))
            if ref not in self.members:
                if ref not in self.allowed or ref.casefold() in seen or value is None:
                    raise ValueError(tr("Недопустимый объект плана обмена {ref}", {'ref': ref}))
                seen.add(ref.casefold())
                additions.append(newline.join(["\t<Item>", f"\t\t<Metadata>{escape(ref)}</Metadata>",
                                               f"\t\t<AutoRecord>{value}</AutoRecord>", "\t</Item>"]))
                continue
            path, item = self.paths[ref]
            if value is None:
                if item.attrib or len(item) != 2 or any(len(c) or c.attrib for c in item):
                    raise ValueError(tr("У объекта есть дополнительные свойства {ref}", {'ref': ref}))
                remove.add(path)
            elif value != self.members[ref]:
                pos = list(item).index(item.find("AutoRecord"))
                updates[f"{path}.{pos}"] = value

        edits = []
        if updates:
            for p, (start, end, _, _) in _spans(raw, updates).items():
                edits.append((start, end, updates[p].encode()))
        spans = _spans(raw, remove | {"0"}, whole=True)
        for p in remove:
            start, end = spans[p]
            if b"<!--" in raw[start:end] or b"<?" in raw[start:end]:
                raise ValueError(tr("Нельзя удалить запись с дополнительной разметкой"))
            edits.append((start, end, b""))
        if additions:
            start, end = spans["0"]
            data = (newline.join(additions) + newline).encode()
            if raw[end-2:end] == b"/>":
                edits.append((end-2, end, b">" + newline.encode() + data + b"</ExchangePlanContent>"))
            else:
                pos = raw.rindex(b"</", start, end)
                edits.append((pos, pos, data))
        chunks = []
        cursor = 0
        for start, end, data in sorted(edits):
            chunks.extend((raw[cursor:start], data))
            cursor = end
        chunks.append(raw[cursor:])
        self.read(b"".join(chunks))
        return self.document()
