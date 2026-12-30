"""Approximate forecast of the restructuring the next update would cause. The rules are in restructure_rules.py.

A snapshot holds only file hashes. The previous description of an object comes from a local cache keyed by SHA-256
and filled in the background while the files still match a snapshot.
"""

from language import error_text, tr, using
import json
import re
import sqlite3
import zlib
from hashlib import sha256
from xml.etree import ElementTree as ET

from data_types import GROUPS
from metadata import xml
from metadata_defaults import base_values
from object_kinds import KINDS as TITLES, plural
from properties import _LABELS
from restructure_rules import (ABSENT, ELEMENTS, FILES, NEUTRAL, NEUTRAL_PREFIXES, NEUTRAL_SUFFIXES, NO, ORDERED, PHRASES,
                               PROPERTY_LABELS, UNKNOWN, YES, described_kinds, element_rule, neutral, object_rule,
                               property_rule)
from storage import checked, open_shared, prepare_private_dir
from xml_profiles import PROFILES

FORMAT = 2
MAX_SIZE = 8 * 1024 * 1024
MAX_DEPTH = 100
MAX_OBJECTS = 2000
MAX_REASONS = 50
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
KIND = {plural(kind): kind for kind in TITLES}
DESCRIBED = {plural(kind) for kind in described_kinds()}
RECALCULATION = re.compile(r"(CalculationRegisters/([^/]+)/Recalculations/([^/]+?))(?:\.xml|/.*)")
REFERENCE = re.compile(r"(?<![\w.])(\w+)\.(\w+)")
FILE_RULES = [(re.compile(pattern), verdict, text) for pattern, verdict, text in FILES]
ADDED = {"m": tr.mark("добавлен"), "f": tr.mark("добавлена"), "n": tr.mark("добавлено")}
DELETED = {"m": tr.mark("удалён"), "f": tr.mark("удалена"), "n": tr.mark("удалено")}
# Описание хранится без нейтральных свойств, поэтому их новый список делает прежний кеш непригодным.
VERSION = int(sha256(json.dumps([
    FORMAT, sorted(NEUTRAL), NEUTRAL_PREFIXES, NEUTRAL_SUFFIXES,
    sorted(tag for tag, rule in ELEMENTS.items() if rule[0] == NO)]).encode()).hexdigest()[:7], 16) + 1


def described(path):
    """The file is a description that can affect the data."""
    if path == "Configuration.xml":
        return True
    if not path.endswith(".xml"):
        return False
    folder, _, rest = path.partition("/")
    return folder in DESCRIBED and ("/" not in rest or bool(
        (match := RECALCULATION.fullmatch(path)) and path == match[1] + ".xml"))


def content(node, depth=0):
    """Text of a property, or a list of its text and tagged parts."""
    if depth > MAX_DEPTH:
        raise ValueError(tr.shared("Слишком большая вложенность"))
    value = (node.text or "").strip()
    if node.tag in ("Type", "TypeSet"):
        # Префикс пространства имён платформа выбирает заново при каждой выгрузке.
        value = value.rpartition(":")[2]
    parts = [[child.tag, content(child, depth + 1)] for child in node]
    return [value, *parts] if parts else value


def comparable(value, names):
    """The order of the parts means nothing. References to a renamed object get its new name."""
    if isinstance(value, str):
        return REFERENCE.sub(lambda m: f"{m[1]}.{names.get(m.groups(), m[2])}", value) if names else value
    text, *parts = value
    return comparable(text, names) + "".join(sorted(f"<{tag}>{comparable(part, names)}</>" for tag, part in parts))


def own_type(node, prop):
    """The part of a borrowed type that the extension adds. The rest only mirrors the extended configuration."""
    if prop.get(XSI_TYPE, "").endswith("ExtendedProperty"):
        parts = [[part.tag, content(part)] for part in prop.findall("ExtendValue")]
        return ["", *parts] if parts else ""
    extended = any(state.findtext("Property") == "Type" and state.findtext("State") == "Extend"
                   for state in node.findall("InternalInfo/PropertyState"))
    return content(prop) if extended else ""


def properties(node):
    values = {}
    borrowed = node.findtext("Properties/ObjectBelonging") == "Adopted"
    for prop in node.findall("Properties/*"):
        if neutral(prop.tag):
            continue
        values[prop.tag] = own_type(node, prop) if borrowed and prop.tag == "Type" else content(prop)
    return values


def describe(raw):
    """Everything in the description that is not known to be harmless."""
    root = xml(raw)
    if root.tag != "MetaDataObject" or len(root) != 1:
        raise ValueError(tr.shared("Не описание объекта метаданных"))
    elements = {}

    def visit(node, owner):
        for child in node.findall("ChildObjects/*"):
            uid = child.get("uuid", "").lower()
            if uid and element_rule("", child.tag)[0] != NO:
                elements[uid] = dict(tag=child.tag, owner=owner, properties=properties(child))
                visit(child, uid)

    visit(root[0], "")
    return dict(format=root.get("version", ""), uuid=root[0].get("uuid", "").lower(),
                properties=properties(root[0]), elements=elements)


def outline(uid, names):
    """The same shape from the 1C index, which knows only UUIDs and full names of the elements."""
    ids = {name: key.lower() for key, name in names.items()}
    elements = {}
    for name, key in ids.items():
        if name.count(".") < 3:
            continue
        owner, tag, title = name.rsplit(".", 2)
        if element_rule("", tag)[0] != NO:
            elements[key] = dict(tag=tag, owner=ids.get(owner, ""), properties=dict(Name=title))
    return dict(outline=True, uuid=uid.lower(), elements=elements)


def borrowed(node):
    return node["properties"].get("ObjectBelonging") == "Adopted"


def default(name, kind, owner, in_section):
    """The value a newer export format writes for a property that did not exist before. None if it is not known."""
    if name in ABSENT:
        return ABSENT[name]
    for profile in PROFILES:
        for fields in profile.additions.get(kind, {}).values():
            if name in fields:
                return fields[name]
    return base_values(kind, "", owner, in_section).get(name)


def changes(*args):
    """Verdict and wording of every difference."""
    return (row[:2] for row in differences(*args))


def differences(kind, old, new, extension=False, names=None):
    """Verdict, wording and place of every difference. The place is None for the object itself, otherwise the title
    of its part, what happened to it and its metadata kind. One side is None for a borrowed object that appears or disappears.

    Names map the kind and the previous name of every renamed object to its new name.
    """
    before, after = old["elements"] if old else {}, new["elements"] if new else {}
    incomplete = bool(old and old.get("outline"))

    def compare(a, b, suffix="", place=None, tag=kind, owner="", in_section=False):
        for key in dict.fromkeys([*b, *a]):
            if a.get(key) == b.get(key) or incomplete and key != "Name":
                continue
            verdict = property_rule(kind, key)
            if key in a and key in b:
                if comparable(a[key], names) == comparable(b[key], None):
                    continue
            elif not incomplete and old["format"] != new["format"]:
                # Новая версия формата добавляет свойства со значениями по умолчанию.
                if (a if key in a else b)[key] == default(key, tag, owner, in_section):
                    continue
                verdict = UNKNOWN
            phrase = tr.shared(PHRASES[key]) if key in PHRASES else tr.shared("изменено свойство \"{value}\"", {'value': tr.shared(PROPERTY_LABELS.get(key) or _LABELS.get(key, key))})
            yield verdict, joined(phrase, suffix) if suffix else phrase, place

    def joined(left, right):
        return tr.shared("{left} {right}", {"left": left, "right": right})

    def title(node, nodes, case):
        name = joined(tr.shared(element_rule(kind, node["tag"])[case]), node["properties"].get("Name", ""))
        owner = nodes.get(node["owner"])
        return joined(name, title(owner, nodes, 3)) if owner else name

    if old and new:
        if not incomplete:
            yield from compare(old["properties"], new["properties"])
    elif (old or new)["properties"].get("Type"):
        yield property_rule(kind, "Type"), tr.shared(PHRASES["Type"]), None
    for uid in [*after, *(key for key in before if key not in after)]:
        a, b = before.get(uid), after.get(uid)
        if a and b:
            place = title(b, after, 2), "changed", b["tag"]
            yield from compare(a["properties"], b["properties"], title(b, after, 3), place,
                               b["tag"], kind, bool(b["owner"]))
            if a["owner"] != b["owner"]:
                yield UNKNOWN, tr.shared("перемещён {value}", {'value': place[0]}), place
            continue
        node, nodes, verb = (b, after, ADDED) if b else (a, before, DELETED)
        owner = nodes.get(node["owner"])
        if owner and (node["owner"] in before) != (node["owner"] in after) and not borrowed(owner):
            continue
        place = title(node, nodes, 2), "added" if b else "deleted", node["tag"]
        if borrowed(node):
            if node["properties"].get("Type"):
                yield property_rule(kind, "Type"), joined(tr.shared(PHRASES["Type"]), title(node, nodes, 3)), place
            continue
        verdict, gender, *_ = element_rule(kind, node["tag"])
        if a and incomplete and extension:
            # Индекс не отличает собственный реквизит расширения от заимствованного.
            verdict = UNKNOWN
        yield verdict, joined(tr.shared(verb[gender]), place[0]), place
    if old and new and not incomplete:
        for tag, phrase in ORDERED.items():
            rows = [[uid for uid, node in side.items() if node["tag"] == tag and uid in other]
                    for side, other in ((before, after), (after, before))]
            if rows[0] != rows[1]:
                yield YES, tr.shared(phrase), None


class StructureCache:
    """Descriptions by SHA-256. A single thread owns the connection. A damaged or outdated file is filled again."""

    def __init__(self, folder):
        self.db = None
        self.known = set()
        self.files = []
        self.path = folder / "structure.sqlite3"
        try:
            prepare_private_dir(folder)
            self.files = [checked(self.path), checked(folder / (self.path.name + "-journal"))]
            self.open(self.path)
        except sqlite3.OperationalError:
            self.open(":memory:")
        except sqlite3.DatabaseError:
            self.rebuild()
        except (OSError, ValueError):
            self.open(":memory:")

    def open(self, path):
        db = sqlite3.connect(path, timeout=0.5)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                db.execute("DROP TABLE IF EXISTS structure")
                db.execute("CREATE TABLE structure(hash BLOB PRIMARY KEY, data BLOB NOT NULL) WITHOUT ROWID")
                db.execute(f"PRAGMA user_version={VERSION}")
            # Обрезанный файл SQLite местами читает без ошибки и возвращает пустые значения.
            if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError(tr.shared("Кеш описаний повреждён"))
            self.known = {row[0].hex() for row in db.execute("SELECT hash FROM structure")}
        except BaseException:
            db.close()
            raise
        self.db = db

    def rebuild(self):
        self.close()
        try:
            for path in self.files:
                if path.exists():
                    path.write_bytes(b"")
            self.open(self.path)
        except (OSError, sqlite3.Error):
            self.open(":memory:")

    def close(self):
        if self.db:
            self.db.close()
            self.db = None

    def execute(self, query, rows, many=False):
        try:
            return self.db.executemany(query, rows) if many else self.db.execute(query, rows)
        except sqlite3.OperationalError:
            # Диск заполнен или файл занят. Кеш не обязателен, расчёт продолжается без него.
            return None
        except sqlite3.DatabaseError:
            self.rebuild()
            return None

    def get(self, digest):
        if digest not in self.known:
            return None
        found = self.execute("SELECT data FROM structure WHERE hash=?", (bytes.fromhex(digest),))
        try:
            return json.loads(zlib.decompress(found.fetchone()[0]))
        except (AttributeError, TypeError, ValueError, zlib.error, sqlite3.Error):
            self.known.discard(digest)
            return None

    def put(self, digest, description):
        data = zlib.compress(json.dumps(description, ensure_ascii=False, separators=(",", ":")).encode(), 1)
        self.execute("INSERT OR REPLACE INTO structure VALUES (?, ?)", (bytes.fromhex(digest), data))
        # Без записи на диск тоже не читать этот файл снова при каждом расчёте.
        self.known.add(digest)

    def commit(self):
        try:
            self.db.commit()
        except sqlite3.OperationalError:
            pass
        except sqlite3.DatabaseError:
            self.rebuild()

    def prune(self, needed):
        """Keep a reasonable history of edits: undoing one of them needs no reading."""
        if len(self.known) > 2 * len(needed) + 1000:
            extra = self.known - needed
            self.execute("DELETE FROM structure WHERE hash=?", [(bytes.fromhex(key),) for key in extra], many=True)
            self.known -= extra
            self.commit()

    def read(self, root, path, digest):
        """Description of the current file, or a ValueError that explains why there is none."""
        found = self.get(digest)
        if found:
            return found
        try:
            with open_shared(root / path) as stream:
                raw = stream.read(MAX_SIZE + 1)
        except OSError:
            raise ValueError(tr.shared("не удалось прочитать файл описания")) from None
        if len(raw) > MAX_SIZE:
            self.known.add(digest)
            raise ValueError(tr.shared("файл описания больше 8 МБ"))
        actual = sha256(raw).hexdigest()
        try:
            description = describe(raw)
        except (ValueError, LookupError, ET.ParseError, RecursionError):
            self.known.add(actual)
            raise ValueError(tr.shared("не удалось разобрать файл описания")) from None
        self.put(actual, description)
        if actual != digest:
            raise ValueError(tr.shared("файл описания изменился во время расчёта"))
        return description


class Forecast:
    def __init__(self, cache, saved, current, root, extension, stopped):
        self.cache, self.saved, self.current = cache, saved, current
        self.root, self.extension, self.stopped = root, extension, stopped
        self.reasons, self.unjudged = [], []
        self.reasons_total = self.unjudged_total = self.read = 0
        self.unlearned = False
        self.objects = set()
        self.marks = {}
        self.compared, self.replacements = set(), set()
        self.names = {}
        self.renames = {}

    @using("ru")  # The change list and its version are shared by all windows.
    def result(self, objects):
        """Judge the changed files grouped by their top-level description."""
        self.saved.recall([path for paths in objects.values() for path in paths if described(path)
                           and path in self.saved.files and self.saved.files[path] not in self.cache.known])
        renamed = self.renames = self.renamed(objects)
        for path, previous in renamed.items():
            folder, _, name = path.removesuffix(".xml").partition("/")
            kind = KIND[folder]
            for prefix in (kind, *(prefix for prefix, owner in GROUPS.items() if owner == kind)):
                self.names[prefix, previous.removesuffix(".xml").partition("/")[2]] = name
        for owner in sorted(objects.keys() - renamed.values()):
            if self.stopped():
                break
            previous = renamed.get(owner, owner)
            self.judge(owner, objects[owner] if previous == owner else self.moved(objects, owner, previous), previous)
        self.cache.commit()
        return dict(reasons=self.reasons, reasonsTotal=self.reasons_total, unjudged=self.unjudged,
                    unjudgedTotal=self.unjudged_total, unlearned=self.unlearned)

    def add(self, owner, title, verdict, text, place=None):
        """The place inside the object is a path of its file or a part from differences()."""
        if verdict == YES:
            self.objects.add(owner)
            self.reasons_total += 1
            rows = self.reasons
        elif verdict == UNKNOWN:
            self.unjudged_total += 1
            rows = self.unjudged
        else:
            return
        self.marks.setdefault(owner, []).append((verdict, text, place))
        if len(rows) < MAX_REASONS:
            rows.append(dict(object=title, text=text))

    def old(self, path):
        return self.cache.get(self.saved.files[path]) or self.saved.outlines.get(path)

    def new(self, path):
        # Описания из кеша в предел не входят: повторный расчёт продвигается дальше.
        if found := self.cache.get(self.current[path]):
            return found
        if self.read >= MAX_OBJECTS:
            raise ValueError(tr.shared("слишком много изменённых описаний"))
        self.read += 1
        if not self.read % 100:
            self.cache.commit()
        return self.cache.read(self.root, path, self.current[path])

    def renamed(self, objects):
        """New path to the previous one. A rename keeps the UUID, so it is not a deletion with an addition."""
        added, deleted = {}, {}
        for path in objects:
            if described(path) and (path in self.saved.files) != (path in self.current):
                (added if path in self.current else deleted).setdefault(path.partition("/")[0], []).append(path)
        pairs = {}
        for folder in added.keys() & deleted.keys():
            known = {old["uuid"]: path for path in deleted[folder] if not self.stopped()
                     and (old := self.old(path)) and old["uuid"]}
            for path in added[folder] if known else ():
                if self.stopped():
                    break
                try:
                    previous = known.pop(self.new(path)["uuid"], None)
                except ValueError:
                    continue
                if previous:
                    pairs[path] = previous
        return pairs

    def moved(self, objects, owner, previous):
        """Files of a renamed object that differ from the same files under the previous name."""
        base, old = owner.removesuffix(".xml"), previous.removesuffix(".xml")
        paths = {*objects[owner], *(base + path[len(old):] for path in objects[previous])}
        return sorted(path for path in paths if path == owner
                      or self.saved.files.get(old + path[len(base):]) != self.current.get(path))

    def judge(self, owner, files, previous):
        folder, _, name = owner.partition("/")
        kind = "Configuration" if not name else KIND.get(folder)
        name = name.removesuffix(".xml")
        title = tr.shared("{kind} {name}", {"kind": tr.shared(TITLES[kind]), "name": name}) if name and kind else owner
        if not name:
            title = tr.shared("Свойства расширения") if self.extension else tr.shared("Свойства конфигурации")
        if kind and object_rule(kind) == NO and not described(owner):
            return
        if owner in files:
            self.description(owner, title, kind, owner, previous)
            # Файлы нового и удалённого объекта меняются вместе с ним.
            if previous == owner and (owner in self.saved.files) != (owner in self.current):
                return
        parts = {}
        for path in files:
            if match := RECALCULATION.fullmatch(path):
                parts.setdefault(match[1] + ".xml", (match, []))[1].append(path)
            elif path != owner:
                self.file(owner, title, path)
        for path, (match, nested) in parts.items():
            if path in nested:
                before = previous.removesuffix(".xml") + path[len(owner.removesuffix(".xml")):]
                self.description(owner, tr.shared("Перерасчёт {value} регистра расчёта {value2}", {'value': format(match[3]), 'value2': format(match[2])}), "Recalculation", path, before)

    def file(self, owner, title, path):
        for pattern, verdict, text in FILE_RULES:
            if pattern.fullmatch(path):
                text = tr.shared(text)
                if verdict == YES and self.names and path in self.current and self.mentions_renamed(path):
                    verdict, text = UNKNOWN, tr.shared("{text}, возможно, только из-за переименования", {'text': text})
                self.add(owner, title, verdict, text, path)
                return
        self.add(owner, title, UNKNOWN, tr.shared("изменён файл {value}", {'value': (path.rpartition("/")[2])}), path)

    def mentions_renamed(self, path):
        """The previous file is not kept, so a new name in the current one may be the whole difference."""
        try:
            with open_shared(self.root / path) as stream:
                raw = stream.read(MAX_SIZE + 1)
        except OSError:
            return True
        renamed = {(prefix, name) for (prefix, _), name in self.names.items()}
        return len(raw) > MAX_SIZE or any(match.groups() in renamed
                                          for match in REFERENCE.finditer(raw.decode("utf8", "replace")))

    def description(self, owner, title, kind, path, previous):
        place = None if path == owner else path
        before, after = previous in self.saved.files, path in self.current
        if before != after and not self.extension:
            self.add(owner, title, object_rule(kind), tr.shared("новый объект") if after else tr.shared("объект удалён"), place)
            return
        try:
            new = self.new(path) if after else None
        except ValueError as error:
            self.add(owner, title, UNKNOWN, error_text(error), place)
            return
        old = self.old(previous) if before else None
        if before and (not old or not new and old.get("outline")):
            self.unknown_before(owner, title, place)
        elif before and after and self.replaced(owner, title, kind, old, new, place):
            self.replacements.add(path)
        elif before and after or borrowed(new or old):
            rows = list(differences(kind, old, new, self.extension, self.names))
            for verdict, text, inner in rows:
                self.add(owner, title, verdict, text, place or inner)
            if not old or not old.get("outline"):
                self.compared.add(path)
            elif not any(row[0] == YES for row in rows):
                self.unknown_before(owner, title, place)
        else:
            self.add(owner, title, object_rule(kind), tr.shared("новый объект") if after else tr.shared("объект удалён"), place)

    def replaced(self, owner, title, kind, old, new, place):
        """Another object took the name. True if its parts need no comparison."""
        # Повторное заимствование меняет UUID, но данных не касается. В индексе признака заимствования нет.
        if old["uuid"] == new["uuid"] != "" or borrowed(new) and (borrowed(old) or old.get("outline")):
            return False
        if not old["uuid"] or not new["uuid"]:
            self.add(owner, title, UNKNOWN, tr.shared("не удалось сравнить UUID объекта"), place)
            return False
        verdict = YES if object_rule(kind) == YES else UNKNOWN
        self.add(owner, title, verdict, tr.shared("объект заменён другим с тем же именем"), place)
        return verdict == YES

    def unknown_before(self, owner, title, place):
        self.unlearned = True
        self.add(owner, title, UNKNOWN, tr.shared("прежнее описание неизвестно"), place)
