"""Exercise typed field creation and conversion through disposable 1C main and extension bases."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"))
from app import Conflict, Dump, revision, save
from creation import create, catalog
from extension_borrow import borrow
from form_controls import FIELDS
from form_elements import command_options
from metadata import xml
from properties import inspect_xml, literal_choices
import storage


def exercise(folder, exe):
    choices = [dict(type="xs:string", value="A & B", title="Выбор")]
    settings = {
        ("InputField", "TypeLink"): "LocalEntry",
        ("InputField", "ChoiceButtonPicture"): "StdPicture.Print",
        ("LabelField", "Border"): "Double",
        ("PictureField", "ValuesPicture"): "StdPicture.Print",
        ("PictureField", "Border"): "WithoutBorder",
    }

    def string_properties(raw):
        return {(node["kind"], prop["key"]): prop for node in inspect_xml(raw)["nodes"]
                if any(p["key"] == "DataPath" and p["value"] == "Datastring" for p in node["props"])
                for prop in node["props"] if (node["kind"], prop["key"]) in settings}

    def run(*args):
        env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
        result = subprocess.run([exe, *args, f"--db-path={folder / 'db'}", f"--data={folder / 'data'}"],
                                capture_output=True, cwd=folder, timeout=180, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log = (result.stdout + result.stderr).decode("utf8", "replace")
        if result.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(f"{args} {log[-2000:]}")

    def write(dump, steps):
        return save(dump, dict(path=rel, revision=revision(dump.path(rel).read_bytes()), changes={},
                               structure=dict(formSteps=steps)))

    def verify(root, out):
        def items(path):
            return {n.get("name"): (n.tag, n.get("id"), n.findtext("DataPath"))
                    for n in xml(path / rel).findall("ChildItems/*")}

        expected, actual = items(root), items(out)
        assert expected == actual, set(expected.items()) ^ set(actual.items())
        assert set(FIELDS) <= {values[0] for values in actual.values()}
        def columns(path):
            return [(n.tag, n.findtext("DataPath")) for n in xml(path / rel).findall("ChildItems/Table/ChildItems/*")]

        assert columns(root) == columns(out), (columns(root), columns(out))
        def exclusions(path):
            return {item.get("name"): sorted(c.text for c in item.findall("CommandSet/ExcludedCommand"))
                    for item in xml(path / rel).findall("ChildItems/*") if item.find("CommandSet") is not None}

        assert exclusions(root) == exclusions(out), (exclusions(root), exclusions(out))
        if out.name == "main":
            actual_settings = {k: p["value"] for k, p in string_properties((out / rel).read_bytes()).items()}
            assert actual_settings == settings, actual_settings
            assert len(exclusions(out)) >= 5
            assert columns(out) == [
                ("CheckBoxField", "DataValueListType.Check"), ("InputField", "DataValueListType.Value"),
                ("InputField", "DataValueListType.Presentation"), ("PictureField", "DataValueListType.Picture")]
        target = "LocalUnbound" if out.name == "main" else "Test_Unbound"
        visible = xml(out / rel).find(f"ChildItems/RadioButtonField[@name='{target}']/UserVisible")
        assert literal_choices(xml(out / rel).find(f"ChildItems/RadioButtonField[@name='{target}']/ChoiceList")) == choices
        assert visible is not None and visible.findtext("Common") == "false"
        if out.name == "main":
            assert visible.findtext("Value[@name='Role.Reader']") == "true"
        print(exe, len(actual), "form items after export", out.name, flush=True)

    root, src, ext, out = (folder / name for name in ("input", "main", "extension", "output"))
    run("infobase", "create")
    run("config", "export", root)
    dump = Dump(root)
    create(dump, dict(kind="Role", name="Reader", revision=catalog(dump)["revision"]), Conflict)
    spec = dict(kind="CommonForm", name="Probe", revision=catalog(dump)["revision"])
    descriptor = create(dump, spec, Conflict)["item"]["path"]
    rel = descriptor[:-4] + "/Ext/Form.xml"
    types = ("string", "boolean", "decimal", "dateTime", "Picture", "SpreadsheetDocument", "FormattedDocument",
             "TextDocument", "PDFDocument", "Chart", "GanttChart", "FlowchartContextType", "GeographicalSchema",
             "Dendrogram", "Planner", "StandardPeriod", "ValueListType", "ValueTable", "FormattedString", "UUID")
    qualifiers = {"decimal": dict(type="decimal", digits=10, fraction=0), "dateTime": dict(type="Date")}
    doc = write(dump, [dict(attribute=dict(name="Data" + key, **qualifiers.get(key, dict(type=key)))) for key in types])
    steps = [dict(element=dict(dataPath=path, kind=kind, name=f"Test{i}{kind}"))
             for i, (path, info) in enumerate(doc["formPaths"].items()) if not info["table"] for kind in info["kinds"]]

    for step in steps.copy():
        element = step["element"]
        commands = command_options(element["kind"], element["dataPath"], doc["formPaths"])
        if commands:
            steps.append(dict(changeCommandSet=dict(name=element["name"], excluded=list(commands))))

    def conversions(prefix):
        return [
            dict(attribute=dict(name=prefix + "Entry", type="string")),
            dict(element=dict(kind="PDFDocumentField", name=prefix + "PDF")),
            dict(changeCommandSet=dict(name=prefix + "PDF", excluded=["Print"])),
            dict(element=dict(kind="LabelDecoration", name=prefix + "Decor")),
            dict(changeKind=dict(name=prefix + "Decor", kind="PictureDecoration")),
            dict(element=dict(kind="InputField", name=prefix + "Unbound")),
            dict(changeDataPath=dict(name=prefix + "Unbound", dataPath=prefix + "Entry")),
            dict(changeKind=dict(name=prefix + "Unbound", kind="RadioButtonField")),
            dict(changeChoices=dict(name=prefix + "Unbound", items=choices)),
            dict(changeVisibility=dict(name=prefix + "Unbound", common=False,
                                       roles={"Reader": True} if prefix == "Local" else {})),
        ]

    write(dump, steps + conversions("Local"))
    raw = dump.path(rel).read_bytes()
    props = string_properties(raw)
    save(dump, dict(path=rel, revision=revision(raw), changes={props[k]["id"]: v for k, v in settings.items()}))
    run("config", "import", root)
    run("config", "apply", "--force")
    run("config", "export", src)
    verify(root, src)
    run("extension", "create", "--name=ProbeExt", "--name-prefix=Test_")
    option = "--extension=ProbeExt"
    run("config", "export", option, ext)
    extension = Dump(ext)
    extension.base_configuration = str(src)
    original = (src / rel).read_bytes()
    borrow(Dump(src), extension, descriptor, dict(name="Probe", kind="CommonForm"))
    write(extension, conversions("Test_"))
    assert (src / rel).read_bytes() == original
    run("config", "import", option, ext)
    run("config", "apply", option, "--force")
    run("config", "export", option, out)
    verify(ext, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("ibcmd", nargs="+", type=Path)
    args = parser.parse_args()
    tmp = storage.checked(storage.runtime(args.workspace.resolve(strict=True)) / "tmp" / "381-model")
    tmp.mkdir(parents=True, exist_ok=True)
    for executable in args.ibcmd:
        with TemporaryDirectory(dir=tmp) as directory:
            exercise(Path(directory), executable.resolve(strict=True))
