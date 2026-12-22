"""End-to-end adoption on a new disposable 1C file database per ibcmd version."""

import subprocess
import sys
from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from uuid import uuid4
from zipfile import ZipFile

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import Conflict, Dump, revision, save
from creation import catalog, create
from data_types import adopted_types
from incremental import FullPlan, PartialPlan, VersionIndex, zip_steps
from metadata import xml
from projects import Workspace
from sync_hashes import project_hashes


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node.get("children", ()))


def tree(node):
    return node.tag, node.attrib, (node.text or "").strip(), [tree(child) for child in node]


def source_files(root):
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if path.is_file() and not {".build", ".BetterTools", ".metadata", ".better-tools"}.intersection(rel.parts):
            yield rel


def snapshot(root):
    return {rel: (root / rel).read_bytes() for rel in source_files(root)}


def exercise(base, exe):
    def run(*args):
        result = subprocess.run([exe, *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"],
                                capture_output=True, cwd=base, timeout=120)
        log = (result.stdout + result.stderr).decode("utf8", "replace")
        if result.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(f"{exe} {args}\n{log[-2000:]}")

    seed, src, addon, out = (base / name for name in ("seed", "src", "addon", "out"))
    owner, field, table, column, form, local, name, hidden = ("М" + uuid4().hex[:8] for _ in range(8))
    local = "ТСТ_" + local
    run("infobase", "create")
    run("config", "export", seed)
    dump = Dump(seed)
    path = create(dump, dict(kind="Catalog", name=owner, revision=catalog(dump)["revision"]), Conflict)["item"]["path"]
    additions = [dict(kind="Attribute", parent="0.0", name=field, type="string"),
                 dict(kind="Attribute", parent="0.0", name=hidden, type="boolean"),
                 dict(kind="TabularSection", parent="0.0", name=table)]
    draft = dict(path=path, revision=revision(dump.path(path).read_bytes()), structure=dict(add=additions), changes={})
    parent = next(n["id"] for n in save(dump, draft, True)["nodes"] if n["kind"] == "TabularSection")
    additions.append(dict(kind="Attribute", parent=parent, name=column, type="string"))
    card = save(dump, draft)
    spec = dict(path=path, revision=card["revision"], kind="Form", name=form, formType="OBJECT",
                setAsDefault=True, formFields=["Код", "Наименование", field, table])
    descriptor = create(dump, spec, Conflict)["item"]["path"]
    body = descriptor[:-4] + "/Ext/Form.xml"
    picture = body[:-4] + "/Items/Закрыть/Picture.png"
    button = ('<Button name="Закрыть" id="800"><Type>UsualButton</Type>'
              '<Representation>PictureAndText</Representation><CommandName>Form.StandardCommand.Close</CommandName>'
              '<Picture><xr:Abs>Picture.png</xr:Abs><xr:LoadTransparent>false</xr:LoadTransparent></Picture>'
              '<BackColor>style:FormBackColor</BackColor><TextColor>style:FormTextColor</TextColor>'
              '<Font ref="style:NormalTextFont" kind="StyleItem"/>'
              '<ExtendedTooltip name="ЗакрытьРасширеннаяПодсказка" id="801"/></Button>')
    form_xml = (seed / body).read_text("utf-8-sig")
    assert "<ChildItems>" in form_xml
    (seed / body).write_text(form_xml.replace("<ChildItems>", "<ChildItems>" + button, 1), "utf-8-sig")
    (seed / picture).parent.mkdir(parents=True)
    (seed / picture).write_bytes(b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="))
    run("config", "import", seed)
    run("config", "apply", "--force")
    run("config", "export", src)
    png = (src / picture).read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert xml(src / body).findtext(".//Button[@name='Закрыть']/Picture/Abs") == "Picture.png"
    run("extension", "create", "--name=" + name, "--name-prefix=ТСТ_")
    option = "--extension=" + name
    run("config", "export", option, addon)
    before = snapshot(src)
    source = Dump(src)
    workspace = Workspace(source, base / "profile/workspaces/index.json")

    def command(**args):
        return workspace.change(dict(revision=workspace.state["revision"], **args))

    def import_zip(label, previous=None):
        hashes = project_hashes(dict(path=str(addon)), base / "profile", None, refresh=True)
        plan = FullPlan("проверка формы") if previous is None else VersionIndex.read(out).plan(addon, previous, hashes)
        if previous is not None:
            assert isinstance(plan, PartialPlan) and body in plan.files, plan
        archive = base / (label + ".zip")
        steps = zip_steps(addon, name, label, plan, hashes, True, archive, Mock())
        with ZipFile(archive) as zipped:
            assert zipped.read(picture) == png
            assert zipped.read(body) == (addon / body).read_bytes()
        for _, args in steps:
            run(*args)
        return hashes

    def verify_picture(folder):
        assert xml(folder / body).findtext(".//Button[@name='Закрыть']/Picture/Abs") == "Picture.png"
        assert (folder / picture).read_bytes() == png

    def restore_picture():
        verify_picture(addon)
        intact = snapshot(addon)
        (addon / picture).unlink()
        result = command(**request)
        assert result["created"] and result["paths"] == ["@" + target + "/" + picture], result
        assert snapshot(addon) == intact
        assert not command(**request)["created"]

    def verify_modes(owner_xml, exported=False):
        attributes = {a.findtext("Properties/Name"): a for a in owner_xml.iter("Attribute")}
        for key, mode in modes.items():
            item = attributes[key]
            types = adopted_types(item, item.find("Properties/Type"))
            actual = {t["type"]: t["mode"] for t in types}
            if exported and mode == "Notify" and actual.get("string") == "Check":
                print("Platform normalized Notify to Check on export", exe, flush=True)
                mode = "Check"
            assert actual == {"string": mode, "boolean": "Extend"}, types

    modes = {column: "Notify", field: "Check"}
    try:
        target = command(op="project", kind="extension", path=str(addon), owner="main")["projects"][-1]["id"]
        request = dict(op="borrow", id=target, path=descriptor, name=form, kind="Form")
        assert command(**request)["created"]

        def check_empty(folder):
            shell = xml(folder / body)
            for part in (shell, shell.find("BaseForm")):
                button_node = part.find("ChildItems/Button[@name='Закрыть']")
                assert button_node.findtext("BackColor") == "style:FormBackColor"
                assert button_node.findtext("TextColor") == "style:FormTextColor"
                assert button_node.find("Font").get("ref") == "style:NormalTextFont"
            for section in ("Attributes", "BaseForm/Attributes"):
                assert shell.find(section) is not None and not len(shell.find(section)), section
            assert not list(xml(folder / path)[0].iter("Attribute"))
            assert xml(folder / path)[0].find("ChildObjects/TabularSection") is None

        check_empty(addon)
        restore_picture()
        import_zip("shell")
        run("config", "export", option, base / "shell")
        check_empty(base / "shell")
        verify_picture(base / "shell")
        print("Borrowed form only, both attribute sets empty after export", exe, flush=True)
        main = next(a.get("name") for a in xml(src / body).findall("Attributes/Attribute")
                    if a.findtext("MainAttribute") == "true")
        request.update(formAttribute=main, mainAttribute="Form")
        assert command(**request)["created"]
        extension = Dump(addon)
        original = xml(addon / body)
        for section in ("Attributes", "BaseForm/Attributes"):
            attrs = original.findall(section + "/Attribute")
            assert len(attrs) == 1 and attrs[0].get("name") == main and attrs[0].findtext("MainAttribute") == "true"
        owner_xml = xml(addon / path)[0]
        assert [n.findtext("Properties/Name") for n in owner_xml.findall("ChildObjects/Attribute")] == [field]
        assert owner_xml.findtext("ChildObjects/TabularSection/Properties/Name") == table
        assert owner_xml.findtext("ChildObjects/TabularSection/ChildObjects/Attribute/Properties/Name") == column
        # A field absent from the form must require a separate command.
        ref = next(n["ref"] for n in walk(source.children(path)) if n["label"] == hidden)
        assert command(op="borrow", id=target, path=path, name=hidden, kind="Attribute", ref=ref)["created"]
        steps = [dict(attribute=dict(name=local, type="string", length=60)), dict(element=dict(dataPath=local))]
        save(extension, dict(path=body, revision=revision((addon / body).read_bytes()),
                             structure=dict(formSteps=steps), changes={}))
        assert tree(xml(addon / body).find("BaseForm")) == tree(original.find("BaseForm"))
        edits = {n["ref"]: dict(types=[dict(type="string", length=50, mode=modes[n["label"]]),
                                         dict(type="boolean", mode="Extend")])
                 for n in walk(extension.children(path)) if n["kind"] == "Attribute" and n["label"] in modes}
        assert len(edits) == 2
        save(extension, dict(path=path, revision=revision((addon / path).read_bytes()),
                             structure=dict(types=edits), changes={}))
        restore_picture()
        verify_modes(xml(addon / path)[0])
        assert snapshot(src) == before
    finally:
        workspace.close()

    previous = import_zip("edited")
    run("config", "export", option, out)
    verify_picture(out)
    projected = xml(out / body)
    for section in ("Attributes", "BaseForm/Attributes"):
        assert projected.findtext(f"{section}/Attribute[@name='{main}']/MainAttribute") == "true"
    assert projected.find(f"Attributes/Attribute[@name='{local}']") is not None
    assert projected.find(f"BaseForm/Attributes/Attribute[@name='{local}']") is None
    assert local in [e.text for e in projected.findall("ChildItems//DataPath")]
    owner_xml = xml(out / path)[0]
    assert owner_xml.findtext("Properties/ExtendedConfigurationObject") == xml(src / path)[0].get("uuid")
    assert owner_xml.findtext("ChildObjects/TabularSection/ChildObjects/Attribute/Properties/Name") == column
    assert {a.findtext("Properties/Name") for a in owner_xml.findall("ChildObjects/Attribute")} == {field, hidden}
    verify_modes(owner_xml, exported=True)
    extra = local + "Поле"
    save(extension, dict(path=body, revision=revision((addon / body).read_bytes()),
                         structure=dict(formSteps=[dict(attribute=dict(name=extra, type="string"))]), changes={}))
    import_zip("partial", previous)
    run("config", "export", option, base / "partial")
    verify_picture(base / "partial")
    assert xml(base / "partial" / body).find(f"Attributes/Attribute[@name='{extra}']") is not None
    print("Picture.png restored, edited, imported via full and partial ZIP and re-exported", exe, flush=True)
    after = base / "after"
    run("config", "export", after)

    def descriptors(root):
        return {rel: tree(xml(root / rel)) for rel in source_files(root)
                if rel.suffix == ".xml" and rel.name != "ConfigDumpInfo.xml"}

    assert descriptors(src) == descriptors(after)
    verify_picture(after)
    assert snapshot(src) == before
    print("Extension adoption, type controls, independent field, unchanged configuration OK", exe, flush=True)


if __name__ == "__main__":
    for binary in sys.argv[1:] or sorted(Path("C:/Program Files/1cv8").glob("*/bin/ibcmd.exe")):
        with TemporaryDirectory() as tmp:
            exercise(Path(tmp).resolve(), Path(binary).resolve())
