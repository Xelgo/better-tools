"""Page ranges, manual breaks and text headers stored in Designer XML."""
from language import tr
from spreadsheet import (
    MAX_COLUMNS, MAX_ROWS, bounded, children, first, integer, put, sheet_text, value, verify_text,
)

FIELDS = tuple(side + edge for edge in ("Header", "Footer") for side in ("left", "center", "right"))
BREAKS = {"horizontalPageBreak": MAX_ROWS, "verticalPageBreak": MAX_COLUMNS}


def read(root, language):
    result = {}
    for key in FIELDS:
        node = root.find(key)
        if node is not None:
            tag = "tfl" if node.find("tfl") is not None else "tl"
            result[key] = sheet_text(node, tag, language)
    for tag in ("printArea", "repeatRows", "repeatColumns"):
        area = root.find(tag)
        if area is not None:
            result[tag] = dict(r=integer(area, "beginRow", -1), end=integer(area, "endRow", -1),
                               c=integer(area, "beginColumn", -1), right=integer(area, "endColumn", -1))
    for tag in BREAKS:
        result[tag] = [integer(b, "position") for b in root.findall(tag)]
    result["firstPageNumber"] = integer(root, "printSettings/firstPageNumber", 1)
    return result


def write(writer, updates):
    def record(tag):
        node = first(writer.root, tag)
        if node is None:
            node = writer.doc.createElement(tag)
            writer.add(node)
        writer.changed.add(node)
        return node

    for key, edit in updates.items():
        if key in FIELDS:
            text = verify_text(edit)
            if not text and first(writer.root, key) is None:
                continue
            node = record(key)
            if not first(node, "f"):
                # Header/footer formats encode visibility and the first page.
                fmt = writer.doc.createElement("format")
                put(fmt, "height", 1)
                put(fmt, "width", 1)
                put(fmt, "verticalAlignment", "Bottom" if key.endswith("Header") else "Top")
                writer.formats.append(fmt)
                writer.add(fmt)
                put(node, "f", len(writer.formats), ("tl","tfl"))
            writer.localized_text(node, "tfl" if first(node, "tfl") else "tl", text)
        elif key == "firstPageNumber":
            put(record("printSettings"), key, bounded(edit, 1, 999999))
        elif key in BREAKS:
            if not isinstance(edit, list) or len(edit) > BREAKS[key]:
                raise ValueError(tr("Недопустимое изменение макета"))
            positions = {bounded(i, 1, BREAKS[key]-1) for i in edit}
            for old in children(writer.root, key):
                position = int(value(old, "position", "0"))
                if position in positions:
                    positions.remove(position)
                else:
                    writer.removed.add(old)
            for position in sorted(positions):
                node = writer.doc.createElement(key)
                put(node, "position", position)
                writer.add(node)
        elif key in ("printArea", "repeatRows", "repeatColumns"):
            if edit is None:
                old = first(writer.root, key)
                if old:
                    writer.removed.add(old)
                continue
            if not isinstance(edit, dict) or set(edit) != {"r", "end", "c", "right"}:
                raise ValueError(tr("Недопустимое изменение макета"))
            r = bounded(edit["r"], 0, MAX_ROWS-1)
            c = bounded(edit["c"], 0, MAX_COLUMNS-1)
            end = bounded(edit["end"], r, MAX_ROWS-1)
            right = bounded(edit["right"], c, MAX_COLUMNS-1)
            area = record(key)
            put(area, "type", {"printArea": "Rectangle", "repeatRows": "Rows", "repeatColumns": "Columns"}[key])
            for tag, n in (("beginRow", r), ("endRow", end), ("beginColumn", c), ("endColumn", right)):
                put(area, tag, n)
        else:
            raise ValueError(tr("Недопустимое изменение макета"))
