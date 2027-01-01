"""Move Designer XML records without re-creating cells from their display values."""
from xml.dom import minidom

from language import tr
from spreadsheet import (
    MAX_CELLS, MAX_COLUMNS, MAX_ROWS, SheetWriter, bounded, children, first, patch, put, remove, value,
)


def apply(raw, changes, dump):
    """Replay the same ordered draft for preview and save, on the checked revision only."""
    shifts = changes["shifts"]
    if not isinstance(shifts, list) or not shifts or len(shifts) > 32:
        raise ValueError(tr("Сохраните макет перед следующим сдвигом"))
    # Each step also represents a distinct undo snapshot in the editor.
    budget = 4 * MAX_CELLS
    for step in shifts:
        if not isinstance(step, dict) or set(step) != {"axis", "at", "count", "remove", "edits"}:
            raise ValueError(tr("Недопустимое изменение макета"))
        edits = step["edits"]
        if (not isinstance(edits, dict) or "shifts" in edits or step["axis"] not in ("row", "col")
                or type(step["remove"]) is not bool):
            raise ValueError(tr("Недопустимое изменение макета"))
        if edits:
            raw = patch(raw, edits, dump)
        with minidom.parseString(raw) as doc:
            writer = SheetWriter(raw, doc)
            writer.settings = None
            budget -= writer.sheet["height"] * max(1, writer.sheet["grids"][""]["size"])
            if budget < 0:
                raise ValueError(tr("Сохраните макет перед следующим сдвигом"))
            shift(writer, step["axis"] == "row", step["at"], step["count"], step["remove"])
            raw = writer.serialize()
    final = {k: v for k, v in changes.items() if k != "shifts"}
    return patch(raw, final, dump) if final else raw


def shift(writer, rows, at, count, delete):
    root, sheet = writer.root, writer.sheet
    columns = first(root, "columns")
    if any(value(group, key).strip() not in ("", "-1")
           for group in children(root, "vg" if rows else "hg") for key in ("b", "e")):
        raise ValueError(tr("Сдвиг недоступен. В макете есть группы строк или колонок."))
    for name in ("printArea", "repeatRows" if rows else "repeatColumns"):
        if any(value(area, key).strip() not in ("", "-1") for area in children(root, name)
               for key in (("beginRow", "endRow") if rows else ("beginColumn", "endColumn"))):
            if name == "printArea":
                raise ValueError(tr("Сдвиг недоступен. В макете задана область печати."))
            raise ValueError(tr("Сдвиг недоступен. При печати повторяются строки или колонки."))
    unsupported = ("drawing", "verticalUnmerge", "pageBreak", "horizontalPageBreak", "verticalPageBreak")
    if (len(children(root, "columns")) != 1 or len(sheet["grids"]) != 1
            or any(first(root, name) is not None for name in unsupported)
            or any(first(record, "row") is None for record in writer.rows.values())
            or any(first(n, "area") is None for n in writer.areas)
            or any(first(n, "indexTo") is not None for n in children(columns, "columnsItem"))
            or any(el.localName.lower().endswith(("row", "rows", "column", "columns", "area"))
                   for settings in children(root, "printSettings") for el in settings.getElementsByTagName("*"))):
        raise ValueError(tr("Сдвиг недоступен для этого макета. Проверьте сетки, рисунки и настройки печати."))
    width, height = sheet["grids"][""]["size"], sheet["height"]
    length = height if rows else width
    bounded(at, 0, length)
    bounded(count, 1, length)
    if delete and (at+count > length or count == length):
        raise ValueError(tr("Выберите непустой диапазон внутри листа и оставьте хотя бы одну строку и колонку"))
    delta = -count if delete else count
    new_length = length + delta
    bounded(new_length, 1, MAX_ROWS if rows else MAX_COLUMNS)
    if new_length * (max(width, 1) if rows else height) > MAX_CELLS:
        raise ValueError(tr("Размер листа превышает возможности редактора"))

    def move(n):
        if n < at:
            return n
        if delete and n < at+count:
            return None
        return n+delta

    # A shift may move an entire area or merge, but never silently truncate or remove it.
    def bound(start, end):
        if start == end == -1:
            return -1
        if not 0 <= start <= end < length or (start < at <= end) or move(start) is None:
            raise ValueError(tr("Сдвиг пересекает объединение или именованную область. Сначала измените её границы."))
        return move(start)

    axis, size = ("r", "h") if rows else ("c", "w")
    for node, merge in zip(children(root, "merge"), sheet["merges"]):
        start = merge[axis]
        new = bound(start, start + merge[size])
        if new != start:
            put(node, axis, new, ("c", "h", "w") if rows else ("h", "w"))
            writer.changed.add(node)
    begin, end = ("beginRow", "endRow") if rows else ("beginColumn", "endColumn")
    for item in writer.areas:
        area = first(item, "area")
        start, last = int(value(area, begin, "-1")), int(value(area, end, "-1"))
        new = bound(start, last)
        if new != start:
            put(area, begin, new)
            put(area, end, last+delta)
            writer.changed.add(item)

    if rows:
        shift_rows(writer, at, count, delete)
        for tag in ("height", "vgRows"):
            if first(root, tag) is None:
                if tag == "vgRows":
                    continue
                writer.add(writer.doc.createElement(tag))
            writer.changed.add(put(root, tag, new_length))
    else:
        for item in children(columns, "columnsItem"):
            index = bounded(int(value(item, "index", "0")), 0, width-1)
            new = move(index)
            if new is None:
                columns.removeChild(item)
            elif new != index:
                put(item, "index", new, ("column",))
        put(columns, "size", new_length, ("columnsItem",))
        writer.changed.add(columns)
        for item in writer.rows.values():
            if shift_cells(first(item, "row"), move):
                writer.changed.add(item)


def set_run(item, start, end):
    put(item, "index", start, ("indexTo", "row"))
    if start == end:
        remove(item, "indexTo")
    else:
        put(item, "indexTo", end, ("row",))


def shift_rows(writer, at, count, delete):
    for start, item in writer.rows.items():
        end = int(value(item, "indexTo", str(start)))
        if end < at:
            continue
        if delete:
            if at <= start and end < at+count:
                writer.removed.add(item)
                continue
            set_run(item, start if start < at else max(at, start-count), max(at-1, end-count))
        elif start >= at:
            set_run(item, start+count, end+count)
        else:
            # Split the repeated record around an inserted gap without expanding every row.
            tail = item.cloneNode(True)
            set_run(item, start, at-1)
            set_run(tail, at+count, end+count)
            writer.root.insertBefore(tail, item.nextSibling)
            writer.changed.add(tail)
        writer.changed.add(item)


def shift_cells(row, move):
    # Missing <i> means one after the preceding cell, even after a sparse entry.
    previous = written = -1
    changed = False
    for cell in children(row, "c"):
        previous = bounded(int(value(cell, "i", str(previous+1))), previous+1, MAX_COLUMNS-1)
        new = move(previous)
        if new is None:
            row.removeChild(cell)
            changed = True
            continue
        if new != previous and (first(cell, "i") is not None or new != written+1):
            put(cell, "i", new, ("c",))
            changed = True
        written = new
    if changed and not children(row):
        put(row, "empty", "true")
    return changed
