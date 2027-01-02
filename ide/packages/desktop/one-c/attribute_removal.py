"""Project-wide, revision-bound review for deletion of a single metadata attribute."""
from language import tr
from collections import OrderedDict
from hashlib import sha256
import hmac
import os
import re
import secrets
import stat
import threading

from metadata import xml
from managed_forms import MAIN_DCS, patch_report_schema
from module_methods import EOL, line_breaks
from reader_core import core
from storage import is_removal_name
import form_titles
from properties import _spans, _new_slot, inspect_xml, patch_xml


_SECRET = secrets.token_bytes()
_LOCK = threading.Lock()
_REPORTS = OrderedDict()


def fold_table():
    # A cheap byte prefilter for UTF-8 Russian and English. Exact matching still uses Unicode.
    table = bytearray(bytes(range(256)).lower())
    table[0xd1] = 0xd0
    for n in range(0x80, 0xc0):
        table[n] = n & 0x1f
    table[0x91] = table[0x81] = table[0xb1] = table[0xa1] = 1
    return bytes(table)


_FOLD = fold_table()


def checked_patch(raw, changes, orders, data, mode, removals=(), *, dump=None):
    for values in (changes, orders):
        if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
            raise ValueError(tr("Некорректный набор свойств"))
    languages = form_titles.languages(dump, raw, changes)
    if data.rules:
        nodes = inspect_xml(raw, title_languages=languages)["nodes"]
        data.annotate(nodes, mode)
        moved = set(orders) | set(orders.values()) | set(removals)
        if MAIN_DCS in changes:
            moved.add(nodes[0]["id"])
        for n in nodes:
            if not n["support"] and (n["id"] in moved or any(p["id"] in changes for p in n["props"])):
                if nodes[0]["kind"] == "Form":
                    raise ValueError(tr("Изменение вложенного объекта запрещено правилами поддержки"))
                raise ValueError(tr("Изменение вложенного объекта запрещено правилами поддержки. Выберите доступный для изменения элемент."))
    # The report reference is validated against the dump. Insert a missing slot only
    # after positional property IDs have been consumed.
    value = changes.get(MAIN_DCS)
    if value is not None:
        changes = {key: v for key, v in changes.items() if key != MAIN_DCS}
    updated = patch_xml(raw, changes, orders, removals, title_languages=languages)
    return patch_report_schema(dump, updated, value) if value is not None else updated


EXCLUDED_FOLDERS = {".git", ".build", ".bettertools", ".metadata", ".better-tools", ".svn", ".hg"}


def files(dump, nested=()):
    folders = [str(dump.source_root)]
    if dump.external:
        yield dump.external, dump.path(dump.external).stat()
    while folders:
        folder = folders.pop()
        with os.scandir(folder) as entries:
            for item in entries:
                if is_removal_name(item.name) or item.name.casefold() in EXCLUDED_FOLDERS:
                    continue
                info = item.stat(follow_symlinks=False)
                if item.is_symlink() or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    if item.is_dir() or item.name.lower().endswith((".bsl", ".xml")):
                        raise ValueError(tr("Нельзя проверить ссылку в проекте: {name}", {'name': item.name}))
                    continue
                if item.is_dir(follow_symlinks=False):
                    if item.path not in nested:
                        folders.append(item.path)
                elif item.name.lower().endswith((".bsl", ".xml")) and item.is_file(follow_symlinks=False):
                    yield item.path[len(str(dump.root)):].lstrip("\\/").replace("\\", "/"), info


def stamp(info):
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


class Target:
    def __init__(self, dump, rel, raw, edit, data, mode, *, search=False):
        ref = edit.get("ref")
        nodes = inspect_xml(raw)["nodes"]
        data.annotate(nodes, mode)
        by_id = {n["id"]: n for n in nodes}
        node = by_id.get(ref)
        if not node or node["kind"] not in ("Attribute", "TabularSection") or not node.get("parent"):
            raise ValueError(tr("Выберите реквизит или табличную часть"))
        if not search and (not mode or not node["support"] or any(
                not child["support"] and child["id"].startswith(ref + ".") for child in nodes)):
            raise ValueError(tr("Изменение элемента запрещено правилами поддержки"))
        root = nodes[0]
        parent = by_id[node["parent"]]
        if root["kind"] == "Form" or (parent is not root and parent["kind"] != "TabularSection"):
            raise ValueError(tr("Удалять можно только реквизиты объекта и его табличных частей"))
        self.name = node["name"]
        self.owner = root["name"]
        self.table = "" if parent is root else parent["name"] + "."
        self.fqn = root["kind"] + "." + self.owner + "."
        if self.table:
            self.fqn += "TabularSection." + self.table
        self.fqn += node["kind"] + "." + self.name
        orders = edit.get("orders", {})
        changes = edit.get("changes", {})
        if orders or changes:
            raw = checked_patch(raw, changes, orders, data, mode)
            ref = ".".join(_new_slot(ref, orders))
        start, end = _spans(raw, {ref}, whole=True)[ref]
        element = xml(raw)
        for index in ref.split(".")[1:]:
            element = element[int(index)]
        if element.tag != node["kind"] or element.findtext("Properties/Name") != self.name:
            raise ValueError(tr("Реквизит изменился. Повторите проверку."))
        self.uid = element.get("uuid", "")
        self.needle = self.name.encode().translate(_FOLD) if re.fullmatch("[А-Яа-яЁёA-Za-z_0-9]+", self.name) else b""
        self.uuid_bytes = [self.uid.encode().translate(_FOLD)] if self.uid else []
        self.raw = raw
        self.span = start, end
        self.rel = rel
        self.key = "\0".join((str(dump.root), rel, self.fqn, ref, sha256(raw).hexdigest())).encode()
        self.pattern = re.compile(r"(?<!\w)(?:" + re.escape(self.name) +
                                  ("|" + re.escape(self.uid) if self.uid else "") + r")(?!\w)", re.I)
        self.local = re.compile(r"(?:Объект|ЭтотОбъект|ThisObject|Object|Запись)\s*\.\s*" +
                                re.escape(self.table) + r"$", re.I)

    def classify(self, rel, text, match):
        left = text[max(0, match.start()-512):match.start()]
        token = match.group()
        if self.uid and token.casefold() == self.uid.casefold():
            return "UUID"
        if (left + token).casefold().endswith(self.fqn.casefold()):
            return tr.mark("Метаданные")
        local = rel == self.rel or rel.startswith(self.rel[:-4]+"/")
        if local and self.local.search(left):
            return tr.mark("Путь к данным") if rel.endswith("/Ext/Form.xml") else tr.mark("Обращение к объекту")
        if local and rel.endswith("/Ext/ObjectModule.bsl") and not self.table and not left.rstrip().endswith("."):
            return tr.mark("Модуль объекта")
        return "По имени"

    def find(self, rel, text, draft=False):
        if rel == self.rel and not draft:
            start, end = self.span
            # Exclude the declaration without shifting any line or column offsets.
            start = len(self.raw[:start].decode("utf-8-sig"))
            end = len(self.raw[:end].decode("utf-8-sig"))
            text = text[:start] + re.sub(r"[^\r\n]", " ", text[start:end]) + text[end:]
        is_xml = rel.lower().endswith(".xml")
        line, offset, line_start = 1, 0, 0
        for match in self.pattern.finditer(text):
            pos, end = match.span()
            if is_xml:
                prefix = text[max(0, pos-64):pos]
                if re.search(r"(?:</?(?:\w+:)?|<(?:\w+:)?Name>\s*)$", prefix):
                    continue
            line += line_breaks(text, offset, pos)
            line_start = max(line_start, text.rfind("\n", offset, pos)+1, text.rfind("\r", offset, pos)+1)
            offset = pos
            left = max(line_start, pos-72)
            eol = EOL.search(text, end, end+96)
            right = eol.start() if eol else -1
            snippet = text[left:right if right >= 0 else end+96].strip()
            yield dict(path=rel, line=line, column=pos-line_start+1, text=snippet,
                       kind=self.classify(rel, text, match), draft=draft)

    def scan(self, dump, prior=None):
        stamps, matches = {}, {}
        usage = core.UsageFilter(_FOLD, [self.needle, *self.uuid_bytes]) if core and self.needle else None
        for rel, info in files(dump):
            stamps[rel] = stamp(info)
            if prior and prior["stamps"].get(rel) == stamps[rel]:
                if rel in prior["matches"]:
                    matches[rel] = prior["matches"][rel]
                continue
            if rel == "ConfigDumpInfo.xml":
                continue
            if rel == self.rel:
                raw = self.raw
            else:
                with open(os.path.join(dump.root, rel), "rb") as stream:
                    raw = stream.read()
            if self.needle and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                if usage:
                    if not usage.contains(raw):
                        continue
                else:
                    folded = raw.translate(_FOLD)
                    if self.needle not in folded and not any(key in folded for key in self.uuid_bytes):
                        continue
            try:
                text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError(tr("Не удалось проверить кодировку файла {rel}", {'rel': rel})) from exc
            hits = list(self.find(rel, text))
            if hits:
                matches[rel] = hits
        if self.rel not in stamps:
            raise ValueError(tr("Объект отсутствует в проверяемом проекте"))
        digest = sha256()
        for rel in sorted(matches):
            digest.update(repr(matches[rel]).encode())
        checksum = digest.hexdigest()
        token = checksum + "." + hmac.digest(_SECRET, self.key + checksum.encode(), "sha256").hex()
        return dict(stamps=stamps, matches=matches, token=token)

    def remove(self, dump, edit, verify):
        token = edit.get("reviewToken", "")
        if not isinstance(token, str) or not re.fullmatch("[a-f0-9]{64}[.][a-f0-9]{64}", token):
            raise ValueError(tr("Сначала проверьте использование метаданных"))
        checksum, signature = token.split(".")
        expected = hmac.digest(_SECRET, self.key + checksum.encode(), "sha256").hex()
        if edit.get("confirmed") is not True:
            raise ValueError(tr("Требуется подтверждение удаления после проверки"))
        if not hmac.compare_digest(signature, expected):
            raise ValueError(tr("Проверка состава объекта и ссылок устарела. Повторите проверку перед удалением."))
        if verify:
            with _LOCK:
                prior = _REPORTS.get(token)
            if self.scan(dump, prior)["token"] != token:
                raise ValueError(tr("Места использования изменились. Отмените удаление и повторите проверку."))
        start, end = self.span
        return self.raw[:start] + self.raw[end:]


def review(dump, body, project, object_target=None):
    rel = body["path"]
    token = body.get("reviewToken")
    if token:
        with _LOCK:
            report = _REPORTS.get(token)
        if not report or report["root"] != dump.root or report["rel"] != rel:
            raise ValueError(tr("Результаты устарели. Повторите проверку."))
    else:
        path = dump.path(rel)
        raw = path.read_bytes()
        if path != dump.root / rel or path.stat().st_nlink != 1 or sha256(raw).hexdigest() != body.get("revision"):
            raise ValueError(tr("Файл изменился. Обновите карточку объекта."))
        data = dump.support
        mode, _ = dump.permission(rel, raw, data)
        if body.get("structure"):
            raw = project(dump, raw, body["structure"], data, mode, rel)
        search = body.get("searchOnly") is True
        target = (object_target or Target)(dump, rel, raw, body, data, mode, search=search)
        if search:
            target.key = b"search-only:" + target.key
        report = target.scan(dump)
        rows = [row for group in report["matches"].values() for row in group]
        for draft in body.get("drafts", []):
            rows.extend(target.find(draft["file"], draft["text"], True))
        rows.sort(key=lambda row: (not row.get("attribute"), row["kind"] == "По имени", not row["draft"], row["path"], row["line"]))
        report.update(rows=rows, root=dump.root, rel=rel, fqn=target.fqn, revision=body["revision"],
                      typed=sum(bool(r.get("attribute")) for r in rows),
                      possible=sum(r["kind"] == "По имени" for r in rows))
        with _LOCK:
            _REPORTS[report["token"]] = report
            while len(_REPORTS) > 4:
                _REPORTS.popitem(last=False)
    offset, limit = body.get("offset", 0), body.get("limit", 100)
    if type(offset) != int or offset < 0 or type(limit) != int or not 1 <= limit <= 1000:
        raise ValueError(tr("Неверный диапазон результатов"))
    return dict(fqn=report["fqn"], reviewToken=report["token"], total=len(report["rows"]),
                typed=report["typed"], revision=report["revision"],
                possible=report["possible"], files=len(report["stamps"]),
                results=[dict(row, kind=tr(row["kind"])) if row["kind"] != "По имени" else row.copy()
                         for row in report["rows"][offset:offset+limit]])
