"""Change tree for one project in one base. Built once per calculation and never changed after that."""

from language import render, tr
from hashlib import sha256

from metadata import EXTRAS, MODULES
from object_kinds import LABELS
from restructure import KIND, RECALCULATION, described
from restructure_rules import UNKNOWN, YES
from storage import TEXT_SOURCES

PAGE = 200
MAX_PAGE = 500
# В строке объекта хватает первых причин: остальные видны у его частей. У нового и удалённого объекта частей нет.
SHORT_MARKS = 3
MAX_MARKS = 50
ROOT = "Configuration.xml"
ORDER = {kind: index for index, kind in enumerate(LABELS)}
# Каталоги, в которых у части объекта есть свои файлы.
PARTS = {"Forms": tr.mark("Форма"), "Templates": tr.mark("Макет"), "Commands": tr.mark("Модуль команды"), "Subsystems": tr.mark("Подсистема"),
         "Recalculations": tr.mark("Перерасчёт"), "Tables": tr.mark("Таблица"), "Cubes": tr.mark("Куб"), "DimensionTables": tr.mark("Таблица измерений")}


def part(owner, path):
    """Path, title and metadata kind of the form, template or another part that owns the file."""
    prefix = "" if owner == ROOT else owner.removesuffix(".xml") + "/"
    names = path[len(prefix):].split("/")
    label, title = "", []
    while len(names) > 1 and names[0] in PARTS:
        folder = names[0]
        label = tr(PARTS[folder])
        title.append(names[1].removesuffix(".xml"))
        prefix += names[0] + "/" + title[-1] + "/"
        names = names[2:]
    if title:
        return prefix[:-1], label + " " + ".".join(title), folder.removesuffix("s")
    name = "/".join(names)
    stem, _, suffix = names[-1].rpartition(".")
    known = {"bsl": MODULES, "xml": EXTRAS}.get(suffix, {}) if names[:-1] == ["Ext"] else {}
    return path, tr(known[stem]) if stem in known else tr("Файл {name}", {'name': name}), "bsl" if suffix == "bsl" else "xml"


def folder_of(owner):
    return owner.partition("/")[0] if owner != ROOT else ""


def named(mark):
    """In the row of the whole object a reason of a recalculation needs its name."""
    verdict, text, place = mark
    match = RECALCULATION.fullmatch(place) if isinstance(place, str) else None
    return (verdict, f"{tr(PARTS['Recalculations'])} {match[3]}: {render(text)}", place) if match else mark


def marked(marks, limit=MAX_MARKS):
    """Reasons of a restructuring go first."""
    rows = sorted(marks, key=lambda mark: mark[0] != YES)
    return dict(marks=[dict(restructure=verdict == YES, text=render(text)) for verdict, text, _ in rows[:limit]],
                marksTotal=len(rows))


class ChangeList:
    """Every count comes from the same list of objects, so the kinds always add up to the total of the project."""

    def __init__(self, objects, saved, current, forecast, extension):
        self.objects, self.extension = objects, extension
        self.marks, self.compared, self.replaced = forecast.marks, forecast.compared, forecast.replacements
        self.renamed = {**forecast.renames, **{old: new for new, old in forecast.renames.items()}}
        self.added, self.deleted = set(), set()
        self.texts = {}
        folders = {}
        # Номер зависит только от содержимого: повторный расчёт с тем же итогом не сбрасывает открытый список.
        version = sha256()
        for owner in sorted(objects, key=lambda path: (path.casefold(), path)):
            folders.setdefault(folder_of(owner), []).append(owner)
            for path in sorted(objects[owner]):
                before, after = saved.get(path), current.get(path)
                if path.lower().endswith(TEXT_SOURCES):
                    self.texts[path] = before, after
                if before is None:
                    self.added.add(path)
                elif after is None:
                    self.deleted.add(path)
                version.update(f"{path}\0{before}\0{after}\0".encode())
            version.update(repr((self.marks.get(owner), self.attributes(owner))).encode())
        self.version = version.hexdigest()
        self.folders = {folder: folders[folder] for folder in sorted(
            folders, key=lambda name: ORDER.get(KIND.get(name), len(ORDER)) if name else -1)}
        self.kinds = [self.kind(folder, owners, forecast.objects) for folder, owners in self.folders.items()]

    def kind(self, folder, owners, restructured):
        counts = dict(added=0, changed=0, deleted=0)
        for owner in owners:
            counts[self.change(owner)] += 1
        root = tr.mark("Расширение") if self.extension else tr.mark("Конфигурация")
        return dict(counts, kind=folder, type=KIND.get(folder, "Extension" if self.extension else "Configuration"),
                    title=LABELS.get(KIND.get(folder), folder or root),
                    restructure=sum(owner in restructured for owner in owners),
                    unjudged=sum(any(mark[0] == UNKNOWN for mark in self.marks.get(owner, ())) for owner in owners))

    def change(self, path):
        return "added" if path in self.added else "deleted" if path in self.deleted else "changed"

    def attributes(self, owner):
        """How completely the parts of the description are known."""
        if owner in self.replaced:
            return "replaced"
        return "compared" if owner in self.compared else "unknown" if described(owner) else "skipped"

    def page(self, kind, owner, offset, limit):
        """Objects of a kind, or parts of an object."""
        offset, limit = max(offset, 0), min(max(limit, 1), MAX_PAGE)
        if kind not in self.folders or owner and (owner not in self.objects or folder_of(owner) != kind):
            raise ValueError(tr("Нет такой строки в списке изменений"))
        result = dict(version=self.version, offset=offset)
        if owner:
            rows = self.parts(owner)
            if owner in self.objects[owner]:
                result["attributes"] = self.attributes(owner)
            return dict(result, total=len(rows), rows=[
                dict(title=title, change=change, type=tag, files=[p for p in paths if p in self.texts], **marked(marks))
                for title, change, marks, tag, paths in rows[offset:offset + limit]])
        owners = self.folders[kind]
        return dict(result, total=len(owners), rows=[self.row(path) for path in owners[offset:offset + limit]])

    def row(self, owner):
        change = self.change(owner)
        title = owner.partition("/")[2].removesuffix(".xml")
        if not title:
            title = tr("Свойства расширения") if self.extension else tr("Свойства конфигурации")
        row = dict(id=owner, title=title, change=change,
                   **marked(map(named, self.marks.get(owner, ())), SHORT_MARKS if change == "changed" else MAX_MARKS))
        if change != "changed":
            row["files"] = sorted(p for p in self.objects[owner] if p in self.texts)
        if other := self.renamed.get(owner):
            row["renamed"] = other.partition("/")[2].removesuffix(".xml")
        return row

    def parts(self, owner):
        """Title, change and reasons of every part."""
        # Новый и удалённый объект показан одной строкой.
        if self.change(owner) != "changed":
            return []
        files, elements, common = {}, {}, []
        for path in sorted(set(self.objects[owner]) - {owner}):
            key, title, tag = part(owner, path)
            files.setdefault(key, (title, [], [], tag))[1].append(path)
        for mark in self.marks.get(owner, ()):
            place = mark[2]
            if place is None:
                common.append(mark)
            elif isinstance(place, str):
                files[part(owner, place)[0]][2].append(mark)
            else:
                elements.setdefault(place, []).append(mark)
        rows = []
        if common or owner in self.objects[owner] and not elements:
            title = (tr("Описание объекта") if owner != ROOT else
                     tr("Описание расширения") if self.extension else tr("Описание конфигурации"))
            rows.append((title, "changed", common, "xml", [owner]))
        for (label, change, tag), marks in elements.items():
            title = render(label)
            rows.append((title[:1].upper() + title[1:], change, marks, tag, [owner]))
        for key, (title, paths, marks, tag) in files.items():
            # У формы и макета есть файл описания: без его появления или удаления изменилось только содержимое.
            changes = {self.change(path) for path in paths}
            own = key in paths or "/Commands/" in key
            change = changes.pop() if own and len(changes) == 1 else self.change(key + ".xml")
            rows.append((title, change, marks, tag, paths))
        return rows
