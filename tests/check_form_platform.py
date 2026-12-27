"""Round-trip sparse form edits through Designer in a new disposable file database."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import Conflict, Dump, revision, save
from creation import catalog, create
from metadata import xml
from properties import inspect_xml, patch_xml


def exercise(base, exe):
    def run(*args):
        result = subprocess.run(
            [exe, "infobase", *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"],
            capture_output=True,
            check=False,
        )
        log = result.stdout + result.stderr
        if result.returncode or b"[ERROR]" in log or b"[WARN]" in log:
            raise RuntimeError(log.decode("utf8", "replace"))

    root, out = base / "input", base / "output"
    run("create")
    run("config", "export", root)
    dump = Dump(root)
    version = xml(root / "Configuration.xml").get("version")
    spec = {"kind": "CommonForm", "name": "Проверка", "revision": catalog(dump)["revision"]}
    descriptor = create(dump, spec, Conflict)["item"]["path"]
    rel = descriptor[:-4] + "/Ext/Form.xml"
    form = root / rel
    form.parent.mkdir(parents=True, exist_ok=True)
    form.write_text(
        f"""<Form xmlns="http://v8.1c.ru/8.3/xcf/logform"
 xmlns:v8="http://v8.1c.ru/8.1/data/core" version="{version}">
    <AutoCommandBar name="ФормаКоманднаяПанель" id="-1"/>
    <ChildItems>
        <UsualGroup name="Группа" id="1">
            <ChildItems>
                <InputField name="Поле" id="2"/>
                <Button name="Кнопка" id="3"><Type>UsualButton</Type></Button>
            </ChildItems>
        </UsualGroup>
    </ChildItems>
</Form>""",
        encoding="utf-8-sig",
    )

    def props(raw):
        return {n["kind"]: {p["key"]: p for p in n["props"]} for n in inspect_xml(raw)["nodes"]}

    raw = form.read_bytes()
    before = props(raw)
    assert before["UsualGroup"]["Group"]["value"] == (
        "Auto" if version == "2.21" else "HorizontalIfPossible"
    )
    assert before["UsualGroup"]["ShowTitle"]["value"] == ("auto" if version == "2.21" else "true")
    assert before["Button"]["HorizontalStretch"]["value"] == "false"
    assert "Wrap" not in before["Button"]
    values = {
        "Form": {"Width": "80"},
        "UsualGroup": {"ShowTitle": "false", "Group": "Vertical"},
        "InputField": {"Width": "21", "Visible": "false", "MultiLine": "true", "Title": "Тест & <1>",
                       "TextColor": "web:Red", "BackColor": "#123456", "BorderColor": "style:FormTextColor",
                       "Shortcut": "Ctrl+Shift+Q",
                       "Font": '{"kind":"Absolute","faceName":"Arial","height":"13","bold":"true"}',
                       "TitleFont": '{"kind":"StyleItem","ref":"style:NormalTextFont"}'},
        "Button": {"HorizontalStretch": "true", "DefaultButton": "true"},
    }

    def edit(data, reset=False):
        fields = props(data)
        changes = {
            fields[k][key]["id"]: before[k][key]["value"] if reset else value
            for k, entries in values.items()
            for key, value in entries.items()
        }
        a, b = [n["id"] for n in inspect_xml(data)["nodes"] if n["kind"] in ("InputField", "Button")]
        save(dump, {"path": rel, "revision": revision(data), "changes": changes, "orders": {a: b, b: a}})

    assert patch_xml(raw, {}) == raw
    for key, val in (("Width", "-5"), ("Visible", "auto"), ("MultiLine", "Auto"),
                     ("Shortcut", "Ctrl+Ctrl+Q"), ("BackColor", "#123"), ("TextColor", "web:Red<"), ("BorderColor", "style:")):
        try:
            patch_xml(raw, {before["InputField"][key]["id"]: val})
        except ValueError:
            continue
        raise AssertionError((key, val))
    edit(raw)
    assert xml(form).find("ChildItems/UsualGroup/ChildItems")[0].tag == "Button"
    run("config", "import", root)
    run("config", "export", out)
    after = props((out / rel).read_bytes())
    for kind, entries in values.items():
        for key, value in entries.items():
            if key.endswith("Font"):
                # Designer supplies the omitted flags and scale for an absolute font.
                actual = after[kind][key]
                assert actual["kind"] == "text" and json.loads(value).items() <= json.loads(actual["value"]).items(), actual
                continue
            assert after[kind][key]["value"] == value, (kind, key, after[kind][key])
    edit(form.read_bytes(), True)
    restored = props(form.read_bytes())
    assert all(restored[k][key]["implicit"] for k in values for key in values[k])
    assert xml(form).find("ChildItems/UsualGroup/ChildItems")[0].tag == "InputField"
    run("config", "import", root)
    print("Form import, export and reset OK", version, exe)


if __name__ == "__main__":
    for exe in sys.argv[1:] or [
        f"C:/Program Files/1cv8/{v}/bin/ibcmd.exe" for v in ("8.3.27.2214", "8.5.1.1529")
    ]:
        with tempfile.TemporaryDirectory() as temp:
            exercise(Path(temp), exe)
