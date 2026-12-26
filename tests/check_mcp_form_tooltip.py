"""Exercise the form command palette model through the real MCP stdio adapter."""

import argparse
import os
from contextlib import contextmanager
from pathlib import Path
import re
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from check_forms import descriptor, write
from check_metadata_scenarios import APP, MCP
from metadata import Dump, xml
from project_setup import run
from projects import Workspace
from storage import atomic_write, process_env, temporary_directory, workspace_scope


PROJECT = "Прокат"
DOCUMENT = "Document.ТД_Заказ"
FORM = DOCUMENT + ".Form.ФормаДокумента"
FORM_XML = Path("Documents/ТД_Заказ/Forms/ФормаДокумента/Ext/Form.xml")
MODULE = FORM_XML.parent / "Form/Module.bsl"
COMMAND = "Пересчитать"
BUTTON = "ПересчитатьКнопка"
TITLE = "Пересчёт"
TIP = "Пересчитать все строки"
TOOL = "form_command_tooltip"


@contextmanager
def mcp(root, env):
    with subprocess.Popen(["node", APP / "mcp.mjs", root], env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, encoding="utf8") as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            assert proc.returncode == 0


def snapshot(client):
    return client.call("get_form_layout_snapshot", formPath=FORM)


def tooltip(client, revision, **args):
    return client.call(TOOL, formPath=FORM, command=COMMAND, revision=revision, **args)


def prepare(client):
    guide = client.call("get_tool_guide", toolName=TOOL)
    assert {"formPath", "command", "revision", "toolTip"} <= guide["schema"]["properties"].keys()
    client.call("create_metadata", fqn=DOCUMENT)
    client.call("create_metadata", fqn=FORM, formType="OBJECT", setAsDefault=True)
    state = snapshot(client)
    state = client.call("bind_form_command", formPath=FORM, command=COMMAND, button=BUTTON,
                        handler=COMMAND, title=TITLE, createHandler=True, revision=state["revision"],
                        moduleRevision=state["moduleRevision"])
    assert state["handlers"] == [COMMAND]
    assert state["commands"][0]["handler"] == COMMAND
    assert state["buttons"][0]["command"] == "Form.Command." + COMMAND
    assert tooltip(client, state["revision"])["toolTip"] == ""


def element_properties(client, names, revision, *, error=False, **values):
    refs = [item["ref"] for item in snapshot(client)["children"] if item["name"] in names]
    assert len(refs) == len(names)
    changes = [dict(name=name, value=value) for name, value in values.items()]
    return client.call("form_element_properties", error, formPath=FORM, refs=refs, revision=revision, changes=changes)


def verify_form(root, tip):
    form = xml(root / FORM_XML)
    command = form.find(f"Commands/Command[@name='{COMMAND}']")
    button = form.find(f"ChildItems/Button[@name='{BUTTON}']")
    assert command.findtext("Action") == COMMAND
    assert command.findtext("Picture/Ref") == "StdPicture.Refresh"
    assert {item.findtext("lang"): item.findtext("content") for item in command.findall("Title/item")} == {
        "en": "Recalculate", "ru": TITLE,
    }
    translations = {item.findtext("lang"): item.findtext("content") for item in command.findall("ToolTip/item")}
    assert translations == {"en": "Recalculate all rows"} | ({"ru": tip} if tip else {})
    assert button.findtext("CommandName") == "Form.Command." + COMMAND
    assert button.findtext("Title/item/content") == "Обновить"
    assert button.findtext("Picture/Ref") == "StdPicture.Refresh"
    assert button.find("ToolTip") is None


def exercise(client, root):
    path = root / FORM_XML
    source = (root / MODULE).read_bytes()
    revision = snapshot(client)["revision"]
    for name in ("ПервоеПоле", "ВтороеПоле"):
        revision = client.call("add_form_element", formPath=FORM, revision=revision, kind="InputField",
                               name=name)["revision"]
    names = ("ПервоеПоле", "ВтороеПоле")
    revision = element_properties(client, names, revision, ToolTip="Подсказка поля")["revision"]
    fields = element_properties(client, names, revision)["properties"]
    assert any(p["key"] == "ToolTip" and p["value"] == "Подсказка поля" and not p["mixed"] for p in fields)
    revision = element_properties(client, [BUTTON], revision, Title="Обновить", Picture="StdPicture.Refresh",
                                  ToolTipRepresentation="Balloon")["revision"]
    props = {p["key"]: p["value"] for p in element_properties(client, [BUTTON], revision)["properties"]}
    assert props["ToolTipRepresentation"] == "Balloon" and "ToolTip" not in props
    element_properties(client, [BUTTON], revision, error=True, ToolTip=TIP)

    def rejected(revision, command, value, message):
        previous = path.read_bytes()
        result = client.request("tools/call", dict(name=TOOL, arguments=dict(
            projectName=client.project, formPath=FORM, revision=revision, command=command, toolTip=value)))
        assert result.get("isError") and message in result["content"][0]["text"], result
        assert path.read_bytes() == previous

    rejected(revision, BUTTON, TIP, "имя команды")
    current = tooltip(client, revision, toolTip=TIP)
    assert tooltip(client, current["revision"]) == current
    rejected(revision, COMMAND, "Устаревший текст", "Версия формы изменилась")
    element_properties(client, names, revision, error=True, ToolTip="Устаревший текст")
    assert element_properties(client, names, current["revision"])["properties"] == fields
    current = tooltip(client, current["revision"], toolTip="")
    assert xml(path).find("Commands/Command/ToolTip") is None
    assert tooltip(client, current["revision"], toolTip="") == current

    # Simulate a Designer form that already has an English translation and a command picture.
    before = path.read_bytes()
    old = b"</v8:content></v8:item></Title><Action>" + COMMAND.encode()
    translation = b"<v8:item><v8:lang>en</v8:lang><v8:content>Recalculate</v8:content></v8:item>"
    additions = (translation + b"</Title><ToolTip><v8:item><v8:lang>en</v8:lang>"
                 b"<v8:content>Recalculate all rows</v8:content></v8:item></ToolTip>"
                 b"<Picture><xr:Ref>StdPicture.Refresh</xr:Ref><xr:LoadTransparent>true</xr:LoadTransparent>"
                 b"</Picture><Action>" + COMMAND.encode())
    assert before.count(old) == 1
    atomic_write(path, before.replace(old, b"</v8:content></v8:item>" + additions))
    base = snapshot(client)
    verify_form(root, "")
    original = tooltip(client, base["revision"])
    assert original["toolTip"] == "" and original["translations"] == {"en": "Recalculate all rows"}
    current = tooltip(client, base["revision"], toolTip=TIP)
    verify_form(root, TIP)
    changed = TIP + " & <выбранные>"
    current = tooltip(client, current["revision"], toolTip=changed)
    assert tooltip(client, current["revision"]) == current
    verify_form(root, changed)
    current = tooltip(client, current["revision"], toolTip="")
    assert tooltip(client, current["revision"]) == original | {"revision": current["revision"]}
    verify_form(root, "")
    final = tooltip(client, current["revision"], toolTip=TIP)
    verify_form(root, TIP)
    assert (root / MODULE).read_bytes() == source
    assert snapshot(client)["moduleRevision"] == base["moduleRevision"]
    return final


def check_support(client, root, state):
    uid = xml(root / "Configuration.xml")[0].get("uuid")
    rules = root / "Ext/ParentConfigurations.bin"
    write(root, rules.relative_to(root), f'{{6,1,1,{uid},1,{uid},"1.0","Vendor","Прокат",1,1,0,{uid},{uid},'
          '0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}')
    try:
        result = client.request("tools/call", dict(name=TOOL, arguments=dict(
            projectName=client.project, formPath=FORM, command=COMMAND, revision=state["revision"], toolTip="")))
        assert result.get("isError") and "правилам поддержки" in result["content"][0]["text"], result
        assert tooltip(client, state["revision"]) == state
    finally:
        rules.unlink()


def designer_base(exe, scratch, root):
    db, base_dump, seed, extension_dump, log = (scratch / name for name in (
        "db", "empty", "seed", "extension", "designer.log"))

    def launch(*args):
        run([exe, *args, "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", log],
            scratch, log, timeout=45)

    def designer(*args):
        launch("DESIGNER", "/F", db, *args)

    launch("CREATEINFOBASE", f"File={db};")
    designer("/DumpConfigToFiles", base_dump)
    raw = (base_dump / "Configuration.xml").read_text("utf-8-sig")
    header = raw.split("\n\t<Configuration", 1)[0]
    internal = re.search(r"<InternalInfo>.*?</InternalInfo>", raw, re.S)[0]
    internal = re.sub(r"<xr:ObjectId>[^<]+</xr:ObjectId>", lambda _: f"<xr:ObjectId>{uuid4()}</xr:ObjectId>", internal)
    write(seed, "Configuration.xml", header + f'\n<Configuration uuid="{uuid4()}">{internal}<Properties>'
          f"<ObjectBelonging>Adopted</ObjectBelonging><Name>{PROJECT}</Name>"
          "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
          "<NamePrefix>ТД_</NamePrefix><ConfigurationExtensionCompatibilityMode>Version8_3_27"
          "</ConfigurationExtensionCompatibilityMode><ScriptVariant>Russian</ScriptVariant>"
          "</Properties><ChildObjects/></Configuration></MetaDataObject>")
    designer("/LoadConfigFromFiles", seed, "-Extension", PROJECT)
    designer("/DumpConfigToFiles", extension_dump, "-Extension", PROJECT)
    copytree(extension_dump, root)
    return designer


def check(parent, exe):
    workspace_path = parent / "Workspace"
    workspace_path.mkdir()
    root = parent / PROJECT
    os.environ["ZCODE_DATA_BASE_DIR"] = str(parent / "profile")
    workspace = Workspace(Dump(workspace_path))
    try:
        with workspace_scope(workspace), temporary_directory(prefix="bt-tooltip-") as tmp:
            scratch = Path(tmp)
            if exe:
                designer = designer_base(exe, scratch, root)
            else:
                write(root, "Configuration.xml", descriptor("Configuration", PROJECT, properties=(
                    "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
                    "<NamePrefix>ТД_</NamePrefix><ConfigurationExtensionCompatibilityMode>Version8_3_27"
                    "</ConfigurationExtensionCompatibilityMode>")))
            workspace.change(dict(op="project", revision=workspace.state["revision"], kind="extension", path=str(root)))
            env = process_env(dict(os.environ, ONEC_PYTHON=sys.executable))
            with mcp(workspace_path, env) as client:
                assert client.project == PROJECT
                prepare(client)
                final = exercise(client, root)
                check_support(client, root, final)
            assert not (root / ".metadata").exists() and not (root / ".build").exists()
            if exe:
                exported = scratch / "roundtrip"
                designer("/LoadConfigFromFiles", root, "-Extension", PROJECT)
                designer("/DumpConfigToFiles", exported, "-Extension", PROJECT)
                verify_form(exported, TIP)
                assert f"Процедура {COMMAND}(Команда)" in (exported / MODULE).read_text("utf-8-sig")
                print("1С: загрузка и обратная выгрузка расширения — OK")
            with mcp(root, env) as client:
                assert tooltip(client, final["revision"]) == final
    finally:
        workspace.close()
    print("MCP stdio: внешний проект рабочей области, прямое открытие, изменения и конфликт ревизии — OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--designer", type=Path, help="Optional path to 1cv8 for the disposable database round trip")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="bt-form-tooltip-") as tmp:
        check(Path(tmp).resolve(), args.designer)
