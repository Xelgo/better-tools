"""Exercise referenced inline form resources through the actual borrow transaction."""

import base64
import shutil
from contextlib import closing
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import document, revision
from check_extension_borrow import describe, descriptor, files
from extension_borrow import borrow, refresh_form
from form_resources import missing_pictures, picture_paths
from metadata import Dump, xml
from metadata_merge import Comparison
from incoming import selected_files
from incremental import VersionIndex


def check_styles(root):
    src, dst = root / "source", root / "target"
    form, color, font, missing = ("М" + uuid4().hex[:10] for _ in range(4))
    describe(src, "Configuration.xml", descriptor("Configuration", "Основная", children=(
        f"<CommonForm>{form}</CommonForm><StyleItem>{color}</StyleItem><StyleItem>{font}</StyleItem>")))
    describe(dst, "Configuration.xml", descriptor("Configuration", "Расширение",
             "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    for name, kind in ((color, "Color"), (font, "Font")):
        describe(src, f"StyleItems/{name}.xml", descriptor("StyleItem", name, f"<Type>{kind}</Type>"))
    rel = f"CommonForms/{form}.xml"
    body = rel[:-4] + "/Ext/Form.xml"
    describe(src, rel, descriptor("CommonForm", form, "<FormType>Managed</FormType>"))
    raw = (f'<Form version="2.21" xmlns:style="http://v8.1c.ru/8.1/data/ui/style">'
           '<AutoCommandBar name="Панель" id="-1"/><ChildItems><Button name="Кнопка" id="1">'
           '<BorderColor>style:FormBackColor</BorderColor><TextColor>style:FormTextColor</TextColor>'
           f'<BackColor>style:{color}</BackColor><Font ref="style:{font}" kind="StyleItem"/>'
           '</Button><Button name="Другая" id="2"><Font ref="style:NormalTextFont" kind="StyleItem"/>'
           '</Button></ChildItems></Form>')
    (src / body).parent.mkdir(parents=True)
    base, ext = Dump(src), Dump(dst)
    args = dict(kind="CommonForm", name=form)
    before = files(dst)
    for name in (color, font):
        (src / body).write_text(raw.replace(name, missing), encoding="utf8")
        try:
            borrow(base, ext, rel, args)
        except ValueError as error:
            assert f"StyleItem.{missing}" in str(error) and files(dst) == before
        else:
            raise AssertionError("Missing custom style was ignored")
    (src / body).write_text(raw, encoding="utf8")
    original = files(src)
    borrow(base, ext, rel, args)
    assert {p.stem for p in (dst / "StyleItems").glob("*.xml")} == {color, font}
    projected = xml(dst / body)
    for part in (projected, projected.find("BaseForm")):
        assert part.findtext("ChildItems/Button/BorderColor") == "style:FormBackColor"
        assert part.findtext("ChildItems/Button/TextColor") == "style:FormTextColor"
        assert part.find("ChildItems/Button/Font").get("ref") == f"style:{font}"
    assert not borrow(base, ext, rel, args)["created"]
    assert files(src) == original


def exercise(root):
    src, dst = root / "source", root / "target"
    form, button, field = ["М" + uuid4().hex[:10] for _ in range(3)]
    describe(src, "Configuration.xml", descriptor("Configuration", "Основная", children=f"<CommonForm>{form}</CommonForm>"))
    describe(dst, "Configuration.xml", descriptor("Configuration", "Расширение",
             "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    rel = f"CommonForms/{form}.xml"
    body = rel[:-4] + "/Ext/Form.xml"
    image = body[:-4] + f"/Items/{button}/Picture.png"
    describe(src, rel, descriptor("CommonForm", form, "<FormType>Managed</FormType>"))
    raw = (f'<Form xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" xmlns:v8="v8" version="2.21">'
           f'<AutoCommandBar name="Панель" id="-1"/><ChildItems><Button name="{button}" id="5">'
           '<Picture><xr:Abs>Picture.png</xr:Abs></Picture></Button></ChildItems>'
           f'<Attributes><Attribute name="{field}" id="4"><Type><v8:Type>xs:string</v8:Type>'
           '</Type></Attribute></Attributes></Form>').encode()
    (src / body).parent.mkdir(parents=True)
    (src / body).write_bytes(raw)
    base, ext = Dump(src), Dump(dst)
    ext.base_configuration, ext.base_dump = str(src), base
    args = dict(kind="CommonForm", name=form)
    local = root / "local"
    shutil.copytree(dst, local)
    before = files(dst)
    try:
        borrow(base, ext, rel, args)
    except ValueError as error:
        assert button in str(error) and files(dst) == before
    else:
        raise AssertionError("Borrowed without the required resource")
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2z0AAAAASUVORK5CYII=")
    source, target = src / image, dst / image
    source.parent.mkdir(parents=True)
    source.write_bytes(png)
    source.with_name("Other.png").write_bytes(b"unrelated")
    assert image in borrow(base, ext, rel, args)["paths"]
    assert target.read_bytes() == png and not target.with_name("Other.png").exists()
    merge_pictures(local, dst, body, image, png)
    partial_export(root / "partial", (dst / body).read_bytes(), button, png)
    xml_file = dst / body
    assert picture_paths(xml_file.read_bytes(), body) == {image}
    assert missing_pictures(dst, body) == []
    target.unlink()
    assert missing_pictures(dst, body) == [image]
    preview = document(ext, body, xml_file.read_bytes())
    assert "data:image/png;base64," in str(preview["layout"])
    assert borrow(base, ext, rel, args)["paths"] == [image]
    target.write_bytes(png + b"local")
    assert not borrow(base, ext, rel, args)["created"] and target.read_bytes() == png + b"local"
    target.unlink()
    assert image in borrow(base, ext, rel, dict(args, formAttribute=field))["paths"]
    assert target.read_bytes() == png
    target.unlink()
    existing = xml_file.read_bytes()
    stamp = document(ext, body, existing)["stamp"]
    assert image in refresh_form(base, ext, body, dict(stamp=stamp, formRevision=revision(existing)))["paths"]
    assert target.read_bytes() == png
    only_base = existing.replace(b"<xr:Abs>Picture.png</xr:Abs>", b"", 1)
    assert picture_paths(only_base, body) == {image}
    for bad in (b"../../outside", b"outside:stream", b"..", b"C:\\outside.png", b"../Picture.png"):
        try:
            picture_paths(raw.replace(b"Picture.png", bad), body)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)


def rejects(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("Expected the invalid selection or stale comparison to be rejected")


def partial_export(folder, raw, button, png):
    def index(version):
        return VersionIndex('<ConfigDumpInfo><ConfigVersions>'
                            '<Metadata name="Configuration.Расширение" id="cfg" configVersion="1"/>'
                            f'<Metadata name="Catalog.Объект.Form.Выбор.Form" id="form" configVersion="{version}"/>'
                            '</ConfigVersions></ConfigDumpInfo>')
    older, newer = index(1), index(2)
    path = "Catalogs/Объект/Forms/Выбор/Ext/Form.xml"
    module = path[:-4] + "/Module.bsl"
    image = folder / path[:-4] / "Items" / button / "Picture.png"
    image.parent.mkdir(parents=True)
    (folder / path).write_bytes(raw)
    (folder / module).write_bytes(b"")
    # Missing pictures are checked when applying the form, without expanding the export.
    assert selected_files(folder, older, newer) == {path, module}
    image.write_bytes(png)
    assert selected_files(folder, older, newer) == {path, module}
    image.unlink()
    (folder / path).write_bytes(raw.replace(b"BaseForm", b"Other"))
    assert selected_files(folder, older, newer) == {path, module}


def merge_pictures(local, incoming, body, image, png):
    project = dict(id="addon", path=str(local), label="Расширение", kind="extension")
    extra = (incoming / image).with_name("Other.png")
    extra.write_bytes(b"ignore")
    before = files(local)
    with closing(Comparison("", "add")) as comparison:
        comparison.compare(project, incoming)
        picture_row = next(r for r in comparison.rows if r["file"] == image)
        assert picture_row["locked"]
        rejects(lambda: comparison.apply([picture_row["id"]]))
        ids = [r["id"] for r in comparison.rows if not r["locked"]]
        assert comparison.apply([]) == 0 and files(local) == before
        (incoming / image).write_bytes(png + b"changed")
        rejects(lambda: comparison.apply(ids))
        assert files(local) == before
        (incoming / image).write_bytes(png)
        assert comparison.apply(ids) == 5  # Configuration, descriptor, Form.xml, Module.bsl and PNG
    assert (local / image).read_bytes() == png and not (local / image).with_name("Other.png").exists()
    extra.unlink()

    # A standalone edit may export the resource next to Form.xml without its own version ID.
    original = (local / body).read_bytes()
    def apply_body(partial):
        with closing(Comparison("", "edit")) as comparison:
            comparison.compare(project, incoming, database=True, only={body} if partial else None)
            return comparison.apply([r["id"] for r in comparison.rows if r["file"] == body])

    def edit():
        (local / body).write_bytes(original.replace(b'id="5"', b'id="7"'))
        assert (local / body).read_bytes() != original

    edit()
    (local / image).unlink()
    assert apply_body(True) == 2 and (local / image).read_bytes() == png
    edit()
    (local / image).write_bytes(png + b"customized")
    assert apply_body(False) == 1 and (local / image).read_bytes() == png + b"customized"
    edit()
    (local / image).unlink()
    (incoming / image).unlink()
    before = files(local)
    rejects(lambda: apply_body(False))
    assert files(local) == before
    (incoming / image).write_bytes(png)

    # A second changed form can be selected without touching the unselected missing picture.
    second = "Другая" + uuid4().hex[:8]
    other = f"CommonForms/{second}/Ext/Form.xml"
    for folder, content in ((local, "A"), (incoming, "B")):
        (folder / other).parent.mkdir(parents=True)
        (folder / other).write_text(f"<Form><Title>{content}</Title></Form>", "utf8")
        describe(folder, f"CommonForms/{second}.xml", descriptor("CommonForm", second))
    with closing(Comparison("", "select")) as comparison:
        comparison.compare(project, incoming)
        ids = [r["id"] for r in comparison.rows if r["file"] == other]
        assert comparison.apply(ids) == 1
    assert not (local / image).exists() and (local / body).read_bytes() == before[Path(body)]


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check_styles(Path(folder).resolve() / "styles")
        exercise(Path(folder).resolve())
    print("Local pictures in borrowed forms, repeat, attributes, refresh, merge, partial export and safety OK")
