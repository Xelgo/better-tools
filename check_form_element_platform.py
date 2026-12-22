"""Exercise the element picker through the managed form draft and 1C import/export."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from check_forms import name, write, descriptor, project
from check_metadata_scenarios import APP, MCP, reader
from app import Conflict, Dump, document, revision, save
from creation import catalog, create
from extension_borrow import borrow
from metadata import xml


KINDS = ("UsualGroup", "InvisibleGroup", "Pages", "CommandBar", "InputField", "Button", "Table",
         "LabelDecoration", "PictureDecoration", "FormItemAddition")
TAGS = {"InvisibleGroup": "UsualGroup", "FormItemAddition": "SearchStringAddition"}
ADDITIONS = {"SearchStringRepresentation": "SearchStringAddition",
             "ViewStatusRepresentation": "ViewStatusAddition", "SearchControl": "SearchControlAddition"}


def inspect(path, expected):
    root = xml(path)
    assert root.find("AutoCommandBar").get("id") == "-1"
    controls = [e for section in root if section.tag in ("ChildItems", "AutoCommandBar")
                for e in section.iter() if e.get("id")]
    assert len(controls) == len({e.get("id") for e in controls})
    nodes = {e.get("name"): e for e in controls}
    assert len({key.casefold() for key in nodes}) == len(controls)
    for key, (tag, parent, mode, source) in expected.items():
        assert key in nodes and nodes[key].tag == tag, (key, tag, list(nodes))
        item = nodes[key]
        assert item in (nodes[parent] if parent else root).findall("ChildItems/*")
        assert item.find("ExtendedTooltip") is not None
        if tag in {"Table", "InputField", "PictureDecoration", "LabelDecoration", *ADDITIONS.values()}:
            assert item.find("ContextMenu") is not None
        if tag == "Table":
            assert item.find("AutoCommandBar") is not None
            for value, addition in ADDITIONS.items():
                assert item.findtext(addition + "/AdditionSource/Type") == value
                assert item.findtext(addition + "/AdditionSource/Item") == key
        if tag == "Button":
            assert item.findtext("Type") == mode and item.findtext("CommandName") == "0"
        if tag == "LabelDecoration":
            assert item.findtext("Title/item/content") == key
        if tag == "UsualGroup" and mode == "InvisibleGroup":
            assert item.findtext("Representation") == "None" and item.findtext("ShowTitle") == "false"
        if source:
            assert item.findtext("AdditionSource/Type") == mode
            assert item.findtext("AdditionSource/Item") == source
        assert item.find("DataPath") is None
    return {key: (item.tag, item.get("id")) for key, item in nodes.items()}


def populate(dump, rel):
    path = dump.path(rel)
    raw = path.read_bytes()
    assert tuple(document(dump, rel, raw)["formElementKinds"]["Form"]) == KINDS
    expected = {}
    auto = xml(raw).find("AutoCommandBar").get("name")
    request = dict(path=rel, revision=revision(raw), changes={}, structure={"formSteps": []})
    steps = request["structure"]["formSteps"]

    def add(kind, parent="", **props):
        step = dict(element=dict(kind=kind, parent=parent, **props))
        steps.append(step)
        preview = save(dump, request, True)
        step["previewRevision"] = preview["previewRevision"]
        key = preview["addedElement"]
        tag = ADDITIONS.get(props.get("additionType"), TAGS.get(kind, kind))
        assert any(n["name"] == key and n["kind"] == tag and n.get("orderGroup") for n in preview["nodes"])
        mode = props.get("additionType", kind)
        if kind == "Button":
            mode = "CommandBarButton" if parent and parent != page else "UsualButton"
        expected[key] = (tag, parent, mode, props.get("source"))
        return key

    items = {kind: add(kind) for kind in KINDS}
    assert items["Pages"].startswith("Группа")
    page = add("Page", items["Pages"])
    add("InputField", page)
    add("Button", page)
    table = items["Table"]
    add("InputField", add("ColumnGroup", table))
    add("Button", add("Popup", add("ButtonGroup", items["CommandBar"])))
    add("Button", auto)
    add("Button", table + "КоманднаяПанель")
    add("Button", table + "КонтекстноеМеню")
    for mode in ADDITIONS:
        add("FormItemAddition", source=table, additionType=mode)
    for element in (dict(kind="Page"), dict(kind="Page", parent=page), dict(kind="Table", parent=table),
                    dict(kind="InputField", parent=auto), dict(kind="Button", parent=items["Pages"]),
                    dict(kind="FormItemAddition", source=page), dict(kind="FormItemAddition", additionType="unknown"),
                    dict(kind="InputField", dataPath=name()), dict(kind="InputField", name=table.lower()),
                    dict(kind="InputField", name=table + "СтрокаПоиска"), dict(kind="Button", before=name())):
        steps.append(dict(element=element))
        try:
            save(dump, request, True)
        except ValueError:
            pass
        else:
            raise AssertionError(element)
        steps.pop()
    assert path.read_bytes() == raw
    save(dump, request)
    inspect(path, expected)
    if b"<BaseForm" in raw:
        assert path.read_bytes().endswith(raw[raw.index(b"<BaseForm"):])
    return expected


def exercise(folder, exe=None):
    def run(*args):
        result = subprocess.run([exe, *args, f"--db-path={folder / 'db'}", f"--data={folder / 'data'}"],
                                capture_output=True, cwd=folder, timeout=100)
        log = (result.stdout + result.stderr).decode("utf8", "replace")
        if result.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(f"{args} {log[-1800:]}")

    root, src, target = (folder / key for key in ("root", "src", "ext"))
    form, extension = name(), name()
    if exe:
        run("infobase", "create")
        run("config", "export", root)
    else:
        write(root, "Configuration.xml", descriptor("Configuration", name()))
    dump = Dump(root)
    spec = dict(kind="CommonForm", name=form, revision=catalog(dump)["revision"])
    descriptor_path = create(dump, spec, Conflict)["item"]["path"]
    rel = descriptor_path[:-4] + "/Ext/Form.xml"
    expected = populate(dump, rel)
    if exe:
        run("config", "import", root)
        run("config", "apply", "--force")
        run("config", "export", src)
        assert inspect(src / rel, expected) == inspect(root / rel, expected)
        run("extension", "create", "--name=" + extension, "--name-prefix=ТСТ_")
        option = "--extension=" + extension
        run("config", "export", option, target)
    else:
        src = root
        write(target, "Configuration.xml", descriptor("Configuration", extension,
              properties="<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    original = (src / rel).read_bytes()
    ext = Dump(target)
    ext.base_configuration = str(src)
    borrow(Dump(src), ext, descriptor_path, dict(name=form, kind="CommonForm"))
    additional = populate(ext, rel)
    assert (src / rel).read_bytes() == original
    if exe:
        run("config", "import", option, target)
        run("config", "apply", option, "--force")
        run("config", "export", option, folder / "out")
        actual = inspect(folder / "out" / rel, expected | additional)
        assert actual == inspect(target / rel, expected | additional)
    print("Form elements OK", len(expected), len(additional), exe or "local", flush=True)


def bridge(root):
    sample = project(root)
    form = f"Document.{sample['doc']}.Form.{sample['form']}"
    with reader(root) as url, subprocess.Popen(["node", APP / "mcp.mjs", url],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8") as proc:
        try:
            client = MCP(proc)
            state = client.call("get_form_layout_snapshot", formPath=form)
            assert tuple(state["formElementKinds"]["Form"]) == KINDS
            table = client.call("add_form_element", formPath=form, revision=state["revision"], kind="Table")
            addition = client.call("add_form_element", formPath=form, revision=table["revision"],
                                   kind="FormItemAddition", source=table["name"], additionType="SearchControl")
            layout = xml(root / (sample["path"] + "/Ext/Form.xml"))
            child = layout.find(f"ChildItems/SearchControlAddition[@name='{addition['name']}']")
            assert child.findtext("AdditionSource/Item") == table["name"]
            client.call("add_form_element", True, formPath=form, revision=addition["revision"], kind="Page")
        finally:
            proc.terminate()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory).resolve())
        bridge(Path(directory).resolve() / "bridge")
    if "--platform" in sys.argv:
        versions = sorted(Path("C:/Program Files/1cv8").glob("*/bin/ibcmd.exe"))
        assert versions
        for exe in versions:
            with TemporaryDirectory() as directory:
                exercise(Path(directory).resolve(), exe)
