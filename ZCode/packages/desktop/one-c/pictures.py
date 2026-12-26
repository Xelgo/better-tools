"""Designer common pictures. Binary paths are derived from a registered owner only."""
from language import tr
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
import zlib

import creation
from metadata import PICTURE_TYPES, xml
from storage import checked

LIMIT = 16 * 1024 * 1024
DENSITIES = ("bldpi", "ldpi", "aldpi", "mdpi", "amdpi", "hdpi", "xdpi", "udpi")
THUMBNAIL_LIMIT = 1024 * 1024
# Normal density first: the navigator shows the picture at 16 px.
THUMBNAIL_DENSITIES = ("ldpi", "aldpi", "mdpi", "hdpi", "bldpi", "amdpi", "xdpi", "udpi")
SIGNATURES = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff", "gif": b"GIF8",
              "bmp": b"BM", "ico": b"\0\0\1\0"}


def matches(rel):
    return re.fullmatch(r"CommonPictures/\w+\.xml", rel)


def image_type(data):
    for ext, signature in SIGNATURES.items():
        if data.startswith(signature):
            return ext
    if b"<svg" in data[:8192] and xml(data).tag == "svg":
        return "svg"
    raise ValueError(tr("Поддерживаются PNG, JPG, GIF, BMP, ICO и SVG"))


def valid_png(data):
    chunks = memoryview(data)
    offset = len(SIGNATURES["png"])
    if data[offset:offset + 8] != b"\0\0\0\rIHDR" or not all(
            int.from_bytes(data[start:start + 4], "big") for start in (16, 20)):
        return False
    has_pixels = False
    while offset + 12 <= len(data):
        size = int.from_bytes(chunks[offset:offset + 4], "big")
        end = offset + 8 + size
        if end + 4 > len(data) or zlib.crc32(chunks[offset + 4:end]) != int.from_bytes(chunks[end:end + 4], "big"):
            return False
        kind = data[offset + 4:offset + 8]
        if kind == b"IEND":
            return has_pixels and size == 0 and end + 4 == len(data)
        has_pixels |= kind == b"IDAT" and size > 0
        offset = end + 4
    return False


def valid_ico(data):
    count = int.from_bytes(data[4:6], "little")
    end = 6 + count * 16
    if not count or end > len(data):
        return False
    for idx in range(6, end, 16):
        size = int.from_bytes(data[idx + 8:idx + 12], "little")
        start = int.from_bytes(data[idx + 12:idx + 16], "little")
        if not size or start < end or start + size > len(data):
            return False
    return True


def check_image(data, ext):
    # 浏览器从文件选取时会解码图片；经 MCP 提交的字节也必须在写入前检查。
    if ext == "png":
        valid = valid_png(data)
    elif ext == "jpg":
        valid = b"\xff\xda" in data and data.endswith(b"\xff\xd9")
    elif ext == "gif":
        valid = len(data) >= 14 and data[:6] in (b"GIF87a", b"GIF89a") and data.endswith(b";")
    elif ext == "bmp":
        valid = (len(data) >= 26 and int.from_bytes(data[2:6], "little") <= len(data)
                 and 14 <= int.from_bytes(data[10:14], "little") < len(data))
    elif ext == "ico":
        valid = valid_ico(data)
    else:
        valid = True  # SVG was parsed by image_type.
    if not valid:
        raise ValueError(tr("Повреждённое изображение {format}", {"format": ext.upper()}))


def resource(dump, rel):
    owner = checked(dump.root / rel)
    folder = owner.with_suffix("") / "Ext"
    link = checked(folder / "Picture.xml")
    sources = [checked(folder / "Picture" / ("Picture." + ext)) for ext in (*PICTURE_TYPES, "zip")]
    found = [p for p in sources if p.exists()]
    if len(found) > 1:
        raise ValueError(tr("Найдено несколько файлов Picture. Проверьте каталог картинки."))
    path = found[0] if found else None
    if (path and path.stat().st_size > LIMIT) or (link.exists() and link.stat().st_size > 256 * 1024):
        raise ValueError(tr("Размер картинки превышает 16 МБ"))
    meta = link.read_bytes() if link.exists() else None
    data = path.read_bytes() if path else None
    return link, meta, path, data, version(meta, path, data)


def version(meta, path, data):
    digest = sha256(b"-" if meta is None else b"+" + meta)
    if path:
        digest.update(b"\0" + path.name.encode() + b"\0" + data)
    return digest.hexdigest()


def unpack(data, *, keep_extras=False):
    with ZipFile(BytesIO(data)) as archive:
        files = archive.infolist()
        if len(files) > 65 or sum(i.file_size for i in files) > LIMIT + 256 * 1024:
            raise ValueError(tr("Набор вариантов слишком велик"))
        actual = {i.filename.casefold(): i.filename for i in files}
        if len(actual) != len(files):
            raise ValueError(tr("В архиве повторяются имена файлов"))
        if any(re.search(r"(?:^[\\/])|[\\:]|(?:^|/)\.\.?(?:/|$)", n) for n in actual):
            raise ValueError(tr("Недопустимое имя файла в наборе вариантов"))
        if "manifest.xml" in archive.namelist():
            manifest = xml(archive.read("manifest.xml"))
            entries = [dict(v.attrib) for v in manifest.findall("PictureVariant")]
        else:
            scales = dict(zip(("85", "100", "125", "150", "175", "200", "300", "400"), DENSITIES))
            scales.update(zip(("b", "l", "a", "m", "a1", "h", "x", "u"), DENSITIES))
            entries = [dict(name=i.filename, screenDensity=scales[Path(i.filename).stem]) for i in files]
        for variant in entries:
            variant["name"] = actual[variant["name"].casefold()]
        names = {v["name"] for v in entries}
        # Several interface variants can share one file. Bound the expanded response too.
        if (not entries or len(entries) > 64
                or "manifest.xml" in names
                or sum(archive.getinfo(v["name"]).file_size for v in entries) > LIMIT
                or any(re.search(r"[/\\:]", n) or n in (".", "..") for n in names)):
            raise ValueError(tr("Неизвестная структура набора вариантов"))
        extras = {}
        if keep_extras:
            extras = {n: archive.read(n) for n in archive.namelist() if n not in names and n != "manifest.xml"}
        return [(a, archive.read(a["name"])) for a in entries], extras


def project(meta, path, data, revision):
    pixel = None
    if meta is not None:
        root = xml(meta)
        picture = root.find("Picture")
        if root.tag != "ExtPicture" or picture is None or (picture.findtext("Abs") or "") != (path.name if path else ""):
            raise ValueError(tr("Файл картинки не соответствует Picture.xml"))
        if picture.findtext("LoadTransparent") == "true":
            point = picture.find("TransparentPixel")
            if point is not None:
                pixel = [int(point.attrib[k]) for k in ("x", "y")]
    archive = bool(path and path.suffix == ".zip")
    items = unpack(data)[0] if archive else [({}, data)] if path else []
    variants = []
    for index, (attrs, content) in enumerate(items):
        mime = PICTURE_TYPES[image_type(content)]
        variants.append(dict(index=index, density=attrs.get("screenDensity", "ldpi"),
                             interface=attrs.get("interfaceVariant", ""), theme=attrs.get("theme", ""),
                             data="data:image/" + mime + ";base64," + b64encode(content).decode()))
    return dict(revision=revision, variants=variants, pixel=pixel, archive=archive)


READ_ERRORS = (OSError, ValueError, ET.ParseError, KeyError, LookupError, RuntimeError, BadZipFile, EOFError, zlib.error)


def read(dump, rel):
    try:
        _, meta, path, data, revision = resource(dump, rel)
        return project(meta, path, data, revision)
    except READ_ERRORS as error:
        return dict(error=tr("Не удалось открыть картинку. {str}", {'str': (str(error))}))


def stamp(dump, rel):
    """Cheap change mark of the picture files. It never reads their content."""
    folder = (dump.root / rel).with_suffix("") / "Ext"
    parts = []
    for file in (folder / "Picture.xml", *(folder / "Picture" / ("Picture." + e) for e in (*PICTURE_TYPES, "zip"))):
        try:
            info = file.stat()
        except OSError:
            continue
        parts.append(f"{file.name}:{info.st_ino}:{info.st_mtime_ns}:{info.st_size}")
    return ";".join(parts)


def thumbnail(dump, rel):
    """Bytes and MIME type of the variant shown in the navigator, or None to keep the icon."""
    def preference(v):
        density = v["density"]
        rank = THUMBNAIL_DENSITIES.index(density) if density in THUMBNAIL_DENSITIES else len(THUMBNAIL_DENSITIES)
        return bool(v["interface"]), bool(v["theme"]), rank

    try:
        _, meta, path, data, revision = resource(dump, rel)
        # The same validation as in the editor.
        head, content = min(project(meta, path, data, revision)["variants"], key=preference)["data"].split(",", 1)
        content = b64decode(content)
    except READ_ERRORS:
        return None
    if len(content) <= THUMBNAIL_LIMIT:
        return content, head.removeprefix("data:").partition(";")[0]


def encode(draft, previous, extras):
    variants = draft.get("variants")
    if not isinstance(variants, list) or len(variants) > 64:
        raise ValueError(tr("Допустимо до 64 вариантов"))
    if not variants:
        raise ValueError(tr("Выберите картинку"))
    items = []
    seen = set()
    total = 0
    for v in variants:
        index = v.get("index")
        attrs = {}
        if index is not None:
            if type(index) is not int or not 0 <= index < len(previous):
                raise ValueError(tr("Неизвестный вариант картинки"))
            attrs = previous[index][0].copy()
        density = v["density"]
        key = (density, attrs.get("interfaceVariant"), attrs.get("theme"))
        if density not in DENSITIES or key in seen:
            raise ValueError(tr("Проверьте масштаб и уникальность вариантов"))
        seen.add(key)
        content = b64decode(v["data"].split(",", 1)[1], validate=True)
        total += len(content)
        if total > LIMIT:
            raise ValueError(tr("Размер картинок превышает 16 МБ"))
        ext = image_type(content)
        if index is None or content != previous[index][1]:
            check_image(content, ext)
        attrs.update(screenDensity=density)
        items.append((attrs, content, ext))
    if len(items) == 1 and not draft.get("archive") and items[0][0]["screenDensity"] == "ldpi":
        return items[0][2], items[0][1]
    manifest = ET.Element("Picture")
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
        written = dict(extras)
        for name, value in extras.items():
            archive.writestr(name, value)
        for i, (attrs, content, ext) in enumerate(items):
            name = attrs.get("name", "")
            if not name.lower().endswith("." + ext) or (name in written and written[name] != content):
                name = f"v{i + 1}.{ext}"
                while name.casefold() in {n.casefold() for n in written}:
                    name = "_" + name
            attrs["name"] = name
            ET.SubElement(manifest, "PictureVariant", attrs)
            if name not in written:
                archive.writestr(name, content)
                written[name] = content
        archive.writestr("manifest.xml", ET.tostring(manifest, encoding="utf-8", xml_declaration=True))
    if buf.tell() > LIMIT:
        raise ValueError(tr("Размер архива превышает 16 МБ"))
    return "zip", buf.getvalue()


def description(raw, path, pixel):
    if not path:
        return None
    version = xml(raw).get("version", "2.20")
    if not re.fullmatch(r"\d+\.\d+", version):
        raise ValueError(tr("Неизвестная версия XML"))
    point = ""
    if pixel is not None:
        if not isinstance(pixel, list) or len(pixel) != 2 or any(type(p) is not int or not 0 <= p < 65536 for p in pixel):
            raise ValueError(tr("Укажите пиксель прозрачного фона"))
        point = f'\n\t\t<xr:TransparentPixel x="{pixel[0]}" y="{pixel[1]}"/>'
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<ExtPicture xmlns="http://v8.1c.ru/8.3/xcf/extrnprops" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" version="{version}">\n'
            f'\t<Picture>\n\t\t<xr:Abs>{path.name}</xr:Abs>\n'
            f'\t\t<xr:LoadTransparent>{str(bool(point)).lower()}</xr:LoadTransparent>{point}\n'
            f'\t</Picture>\n</ExtPicture>').replace("\n", "\r\n").encode("utf-8-sig")


def publication(dump, rel, raw, draft, conflict_type, message):
    name, = creation.owner_chain(dump, rel)
    obj = xml(raw)[0]
    if obj.tag != "CommonPicture" or obj.findtext("Properties/Name") != name:
        raise ValueError(tr("Ожидалась общая картинка"))
    link, meta, old, data, revision = resource(dump, rel)
    if draft.get("revision") != revision:
        raise conflict_type(message)
    try:
        current = project(meta, old, data, revision)
        if draft.get("variants") == []:
            ext, content = None, None
        elif current["variants"] == draft.get("variants") and old:
            ext, content = old.suffix[1:], data
        else:
            previous, extras = unpack(data, keep_extras=True) if current["archive"] else ([({}, data)] if old else [], {})
            ext, content = encode(draft, previous, extras)
    except READ_ERRORS as error:
        raise ValueError(tr("Проверьте набор картинок. {str}", {'str': (str(error))})) from error
    path = checked(link.parent / "Picture" / ("Picture." + ext)) if ext else None
    description_xml = description(raw, path, draft.get("pixel"))
    result = project(description_xml, path, content, version(description_xml, path, content))
    steps = []
    if path:
        steps.append((path, data if path == old else None, content))
    steps.append((link, meta, description_xml))
    if old and old != path:
        steps.append((old, data, None))
    return result, steps


def publish(dump, rel, raw, updated, draft, support, commit, conflict_type, message):
    result, steps = publication(dump, rel, raw, draft, conflict_type, message)
    owner = dump.path(rel)

    def replace(target, before, after):
        if target == owner:
            commit(dump, rel, owner, before, after, support, message)
        elif after is None:
            if dump.support is not support or checked(target).read_bytes() != before:
                raise conflict_type(message)
            target.unlink()
        else:
            commit(dump, target, checked(target), before, after, support, message, resolve=checked)

    steps.append((owner, raw, updated))
    done = []
    try:
        for target, before, after in steps:
            if before == after:
                continue
            if checked(owner).read_bytes() != raw or dump.support is not support:
                raise conflict_type(message)
            replace(target, before, after)
            done.append((target, before, after))
        if result["revision"] != resource(dump, rel)[-1]:
            raise conflict_type(message)
        return result
    except Exception:
        for target, before, after in reversed(done):
            replace(target, after, before)
        raise
