"""Edit only the selected embedded object. Retain unrecognized records and resources."""
from base64 import b64decode
import re

from language import tr
from pictures import LIMIT, SIGNATURES, check_image
from spreadsheet import MAX_COLUMNS, MAX_ROWS, bounded, children, first, put, value, verify_text

KINDS = ("Picture", "Text", "Rectangle", "Ellipse", "Line")
COORDS = ("beginRow", "beginRowOffset", "endRow", "endRowOffset",
          "beginColumn", "beginColumnOffset", "endColumn", "endColumnOffset")


def picture(writer, payload):
    prefix = "data:image/png;base64,"
    if (not isinstance(payload, str) or not payload.startswith(prefix) or len(payload) > LIMIT*4//3+64 or
            not re.fullmatch(r"[A-Za-z0-9+/]+=*", payload[len(prefix):])):
        raise ValueError(tr("Повреждённое изображение {format}", {"format":"PNG"}))
    raw = b64decode(payload[len(prefix):], validate=True)
    if len(raw) > LIMIT or not raw.startswith(SIGNATURES["png"]):
        raise ValueError(tr("Повреждённое изображение {format}", {"format":"PNG"}))
    check_image(raw, "png")
    last = -1
    for item in children(writer.root, "picture"):
        index = int(value(item, "index", "0"))
        if "".join(value(item, "picture").split()) == payload[len(prefix):]:
            return index+1
        last = max(last, index)
    item = writer.doc.createElement("picture")
    put(item, "index", last+1)
    put(item, "picture", payload[len(prefix):]).setAttribute("t", "false")
    writer.add(item)
    return last+2


def write(writer, index, edit):
    drawings = children(writer.root, "drawing")
    new = index.startswith("new")
    if new:
        node = writer.doc.createElement("drawing")
        kind = edit.get("kind")
        if not set(COORDS) <= edit.keys() or (kind == "Picture" and "png" not in edit):
            raise ValueError(tr("Недопустимое изменение макета"))
        put(node,"drawingType",verify_text(kind))
        put(node,"id",max((int(value(d,"id","0")) for d in drawings),default=0)+1)
        put(node,"formatIndex",0)
        writer.add(node)
    else:
        original = [n for n in writer.original if n.localName == "drawing"]
        node = original[bounded(int(index),0,len(original)-1)]
        kind = value(node,"drawingType")
    if kind not in KINDS or first(node,"pictureParameter") or (not new and "kind" in edit):
        raise ValueError(tr("Этот рисунок доступен только для чтения"))
    if edit == {"remove": True}:
        if any(value(n,"drawingID") == value(node,"id","-1") for n in writer.areas):
            raise ValueError(tr("Нельзя удалить именованный рисунок"))
        writer.removed.add(node)
        return
    if edit.keys() - {*COORDS, "text","kind","png","zOrder","size"}:
        raise ValueError(tr("Недопустимое изменение макета"))
    if "text" in edit:
        if kind != "Text":
            raise ValueError(tr("Недопустимое изменение макета"))
        writer.localized_text(node,"text",verify_text(edit["text"]),COORDS)
    for i, tag in enumerate(COORDS):
        if tag in edit:
            high = MAX_ROWS if "Row" in tag else MAX_COLUMNS
            n = bounded(edit[tag], -1000000, 1000000) if tag.endswith("Offset") else bounded(edit[tag],0,high-1)
            put(node,tag,n,(*COORDS[i+1:],"autoSize","pictureSize","zOrder","pictureIndex"))
    if new:
        put(node,"autoSize","false")
    if "size" in edit:
        if edit["size"] not in ("Proportionally","RealSize","Stretch"):
            raise ValueError(tr("Недопустимое изменение макета"))
        put(node,"pictureSize",edit["size"],("zOrder","pictureIndex"))
    if "zOrder" in edit:
        put(node,"zOrder",bounded(edit["zOrder"],0,2147483647),("pictureIndex",))
    if "png" in edit:
        if kind != "Picture":
            raise ValueError(tr("Этот рисунок доступен только для чтения"))
        put(node,"pictureIndex",picture(writer,edit["png"]))
    writer.changed.add(node)
    return int(value(node,"endRow","0"))+1, int(value(node,"endColumn","0"))+1
