"""Move Designer XML records without re-creating cells from their display values."""
from xml.dom import minidom

from language import tr
from spreadsheet import (
    MAX_CELLS, MAX_COLUMNS, MAX_ROWS, SheetWriter, bounded, children, ensure, first, patch, put, remove, value,
)


def apply(raw, changes, dump, *, editor=False):
    """Replay the same ordered draft for preview and save, on the checked revision only."""
    shifts = changes["shifts"]
    if not isinstance(shifts, list) or not shifts or len(shifts) > 32:
        raise ValueError(tr("Сохраните макет перед следующим сдвигом"))
    # Each step also represents a distinct undo snapshot in the editor.
    budget = 4 * MAX_CELLS
    for step in shifts:
        if not isinstance(step, dict) or set(step) not in (
                {"axis", "at", "count", "remove", "edits"}, {"axis", "action", "rect", "edits"}):
            raise ValueError(tr("Недопустимое изменение макета"))
        edits = step["edits"]
        if (not isinstance(edits, dict) or "shifts" in edits or step["axis"] not in ("row", "col")
                or type(step.get("remove", False)) is not bool):
            raise ValueError(tr("Недопустимое изменение макета"))
        if edits:
            raw = patch(raw, edits, dump, editor=editor)
        with minidom.parseString(raw) as doc:
            writer = SheetWriter(raw, doc)
            writer.settings = None
            budget -= sum(1 + len(row["cells"]) for row in writer.sheet["rows"].values())
            if budget < 0:
                raise ValueError(tr("Сохраните макет перед следующим сдвигом"))
            rows = step["axis"] == "row"
            if "rect" in step:
                cells(writer, rows, step["action"], step["rect"])
            else:
                shift(writer, rows, step["at"], step["count"], step["remove"])
            raw = writer.serialize()
    final = {k: v for k, v in changes.items() if k != "shifts"}
    return patch(raw, final, dump, editor=editor) if final else raw


def shift(writer, rows, at, count, delete, *, splitting=False):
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
        if splitting and start < at <= start + merge[size]+1:
            put(node, size, merge[size]+1, ("w",) if rows else ())
            writer.changed.add(node)
            continue
        new = bound(start, start + merge[size])
        if new != start:
            put(node, axis, new, ("c", "h", "w") if rows else ("h", "w"))
            writer.changed.add(node)
    begin, end = ("beginRow", "endRow") if rows else ("beginColumn", "endColumn")
    for item in writer.areas:
        area = first(item, "area")
        start, last = int(value(area, begin, "-1")), int(value(area, end, "-1"))
        if splitting and start < at <= last+1:
            put(area, end, last+1)
            writer.changed.add(item)
            continue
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
            for cell in children(first(tail, "row"), "c"):
                move_note(cell, count, 0)
        if start >= at:
            for cell in children(first(item, "row"), "c"):
                move_note(cell, -count if delete else count, 0)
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
        if new != previous:
            move_note(cell, 0, new-previous)
        if new != previous and (first(cell, "i") is not None or new != written+1):
            put(cell, "i", new, ("c",))
            changed = True
        written = new
    if changed and not children(row):
        put(row, "empty", "true")
    return changed


def move_note(item, dr, dc):
    cell = first(item, "c")
    note = first(cell, "note") if cell else None
    if note:
        for key, delta in (("Row", dr), ("Column", dc)):
            for prefix in ("begin", "end"):
                tag = prefix + key
                if delta and first(note, tag):
                    put(note, tag, int(value(note, tag))+delta)


def cells(writer, rows, action, rect):
    if not isinstance(rect, dict) or rect.keys() != {"r", "c", "end", "right"}:
        raise ValueError(tr("Недопустимое изменение макета"))
    r = bounded(rect["r"], 0, MAX_ROWS-1)
    c = bounded(rect["c"], 0, MAX_COLUMNS-1)
    bottom = bounded(rect["end"], r, MAX_ROWS-1)
    right = bounded(rect["right"], c, MAX_COLUMNS-1)
    if action == "split" and r == bottom and c == right:
        split_cell(writer, rows, r, c)
        return
    if action not in ("insert", "delete"):
        raise ValueError(tr("Недопустимое изменение макета"))
    # Shift cell records, never the row/column formats or the coordinates of
    # named ranges. Reject partial merges before moving a single node.
    sheet = writer.sheet
    if (len(sheet["grids"]) != 1 or writer.column_merges or sheet["unmerges"]):
        raise ValueError(tr("Сдвиг недоступен для этого макета. Проверьте сетки, рисунки и настройки печати."))
    start, stop, lo, hi = (r, bottom, c, right) if rows else (c, right, r, bottom)
    limit = MAX_ROWS if rows else MAX_COLUMNS
    delta = (stop - start + 1) * (-1 if action == "delete" else 1)
    last = -1

    def move(n):
        nonlocal last
        if n < start:
            return n
        if delta < 0 and n <= stop:
            return None
        dest = bounded(n+delta, 0, limit-1)
        last = max(last, dest)
        return dest

    for node, m in zip(children(writer.root, "merge"), sheet["merges"]):
        a, b, h, w = (m["r"], m["c"], m["h"], m["w"]) if rows else (m["c"], m["r"], m["w"], m["h"])
        if a+h < start or b > hi or b+w < lo:
            continue
        if a < start or b < lo or b+w > hi or (delta < 0 and a <= stop < a+h):
            raise ValueError(tr("Выделите объединённую ячейку целиком"))
        dest = move(a)
        if dest is None:
            writer.removed.add(node)
        else:
            move(a+h)
            put(node, "r" if rows else "c", dest)
            writer.changed.add(node)

    # Resolve implicit indices before detaching any records. Split repeated
    # rows lazily, so the cost is proportional to populated rows in the strip.
    moving = {}
    touched = set()
    for y, rec in sheet["rows"].items():
        if y < r or (not rows and y > bottom):
            continue
        if not any(c <= x and (not rows or x <= right) for x in rec["cells"]):
            continue
        row = writer.row(y)
        touched.add(y)
        if not rows:
            shift_cells(row, move)
            continue
        dest = move(y)
        x = -1
        for item in children(row, "c"):
            x = int(value(item, "i", str(x+1)))
            if c <= x <= right:
                row.removeChild(item)
                if dest is not None:
                    move_note(item, dest-y, 0)
                    moving.setdefault(dest, {})[x] = item
            elif x > right:
                put(item, "i", x, ("c",))
                break
    for y in touched | moving.keys():
        row = writer.row(y)
        if y in moving:
            by_col = moving[y]
            x = -1
            for item in children(row, "c"):
                x = int(value(item, "i", str(x+1)))
                by_col[x] = item
            prev = -1
            for x, item in sorted(by_col.items()):
                if x == prev+1:
                    remove(item, "i")
                else:
                    put(item, "i", x, ("c",))
                row.appendChild(item)
                prev = x
        if not children(row) and not row.hasAttributes():
            writer.removed.add(row.parentNode)
    if last >= 0:
        writer.grow(last+1 if rows else 0, {} if rows else {"": last+1})


def split_cell(writer, rows, r, c):
    """Insert a seam, keeping the footprint of every other cell intact."""
    sheet = writer.sheet
    grid = sheet["grids"][""]
    if writer.column_merges or any(m["r"] <= r <= m["r"]+m["h"] and m["c"] <= c <= m["c"]+m["w"]
                                   for m in sheet["merges"]):
        raise ValueError(tr("Сначала разделите пересекающиеся объединения"))
    height, width = max(sheet["height"], r+1), max(grid["size"], c+1)
    if (height if not rows else width) > 10000:
        raise ValueError(tr("Разбиение создаст больше 10 000 объединений"))
    if rows:
        for start,item in writer.rows.items():
            if start < r <= int(value(item, "indexTo", str(start))):
                # Isolate the target from a repeated row before inserting the new seam.
                head = item.cloneNode(True)
                set_run(head, start, r-1)
                writer.root.insertBefore(head,item)
                writer.changed.add(head)
                set_run(item,r,int(value(item, "indexTo")))
                del writer.rows[start]
                writer.rows[r] = item
                break
    # The existing document has no cells in the spare part of the grid.
    writer.grow(height, {"": width})
    sheet["height"], grid["size"] = height, width
    index = r if rows else c
    shift(writer, rows, index+1, 1, False, splitting=True)
    fmt = sheet["rows"].get(r, {}).get("f", 0) if rows else grid["cols"].get(c, 0)
    dim = "height" if rows else "width"
    units = 0
    for i in (sheet["default"], grid.get("f", 0), fmt):
        units = int(sheet["formats"][i].get(dim, units))
    units = units if units > 0 else (51 if rows else 72)
    if units < 2:
        raise ValueError(tr("Сначала увеличьте размер ячейки"))
    columns = writer.grids[""]
    for i, size in ((index, units//2), (index+1, units-units//2)):
        if rows:
            item = next((el for el in children(writer.root, "rowsItem")
                         if int(value(el,"index","0")) == i), None)
            if item is None:
                item = writer.doc.createElement("rowsItem")
                put(item, "index", i)
                anchor = next((el for el in children(writer.root, "rowsItem")
                               if int(value(el,"index","0")) > i), None)
                writer.add(item, anchor)
            writer.changed.add(item)
            target = ensure(item, "row")
            remove(target, "empty")
        else:
            item = next((el for el in children(columns, "columnsItem") if int(value(el, "index","0")) == i), None)
            if item is None:
                item = writer.doc.createElement("columnsItem")
                put(item, "index", i)
                columns.insertBefore(item, next((el for el in children(columns, "columnsItem")
                                                 if int(value(el,"index","0")) > i), None))
            target = ensure(item, "column")
        writer.style(target, "formatIndex", {dim: size}, fmt)
    occupied = {c if rows else r}
    for m in sheet["merges"]:
        if rows and m["r"] <= r <= m["r"]+m["h"]:
            occupied.update(range(m["c"], m["c"]+m["w"]+1))
        if not rows and m["c"] <= c <= m["c"]+m["w"]:
            occupied.update(range(m["r"], m["r"]+m["h"]+1))
    anchor = next((node for node in children(writer.root) if node.localName in
                   ("verticalUnmerge","namedItem","printSettings","line","font","format","picture")), None)
    for i in range(width if rows else height):
        if i not in occupied:
            node = writer.doc.createElement("merge")
            put(node, "r", r if rows else i)
            put(node, "c", i if rows else c)
            put(node, "h" if rows else "w", 1)
            writer.root.insertBefore(node, anchor)
            writer.changed.add(node)
