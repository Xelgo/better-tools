"""Exercise external object attributes, managed forms and commands over MCP stdio."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import Request, urlopen

from check_forms import descriptor, name, write
from check_metadata_scenarios import APP, MCP, reader, xml
from app import Dump, Workspace
from project_setup import run
from storage import runtime, temporary_directory, workspace_scope


@contextmanager
def mcp(target):
    with subprocess.Popen(["node", APP / "mcp.mjs", target], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, encoding="utf8") as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def workspace(url, **body):
    data = json.dumps(body).encode() if body else None
    request = Request(url + "/api/workspace", data, {
        "Origin": url, "X-1C-Editor": "1", "Content-Type": "application/json",
    })
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def saved_files(source):
    return {file: file.read_bytes() for file in (source, *source.with_suffix("").rglob("*")) if file.is_file()}


def verify_xml(source, address, form, attribute, button, command, handler, synonym):
    owner = xml(source)[0]
    assert owner.findtext("Properties/DefaultForm") == f"{address}.Form.{form}"
    assert owner.findtext("Properties/Synonym/item/content") == synonym
    attributes = owner.findall("ChildObjects/Attribute/Properties")
    assert [(a.findtext("Name"), a.findtext("Type/Type")) for a in attributes] == [(attribute, "xs:string")]
    assert attributes[0].findtext("Type/StringQualifiers/Length") == "80"
    layout = xml(source.with_suffix("") / "Forms" / form / "Ext/Form.xml")
    main, = [a for a in layout.findall("Attributes/Attribute") if a.findtext("MainAttribute") == "true"]
    kind, owner_name = address.split(".")
    assert main.findtext("Type/Type") == f"cfg:{kind}Object.{owner_name}"
    assert layout.findtext("ChildItems/InputField/DataPath") == main.get("name") + "." + attribute
    assert layout.findtext(f".//Button[@name='{button}']/CommandName") == "Form.Command." + command
    assert layout.findtext(f"Commands/Command[@name='{command}']/Action") == handler


def verify_snapshot(client, address, form, attribute, button, command, handler):
    snapshot = client.call("get_form_layout_snapshot", formPath=address + ".Form." + form)
    path = "Объект." + attribute
    assert snapshot["dataPaths"][path]["member"] is True
    assert [(node["kind"], node["data"]) for node in snapshot["children"] if node["kind"] != "Button"] == [
        ("InputField", path)
    ]
    assert snapshot["commands"] == [dict(name=command, handler=handler)]
    assert snapshot["buttons"] == [dict(name=button, command="Form.Command." + command)]
    assert handler in snapshot["handlers"]


def exercise(client, source, address, other, keys):
    form, attribute, button, command, handler, synonym = keys
    current_form = address + ".Form." + form
    other_form = other + ".Form." + form
    old_default = address + ".Form." + name()
    object_module = source.with_suffix("") / "Ext/ObjectModule.bsl"
    original_module = object_module.read_bytes()
    assert client.call("get_metadata_objects")["objects"] == [dict(fqn=address, path=source.name)]
    field_address = address + ".Attribute." + attribute
    client.call("create_metadata", fqn=field_address,
                properties=[dict(name="type", value="String(40)")])
    client.call("modify_metadata", fqn=field_address, properties=[dict(name="Type", value="String(80)")])
    client.call("create_metadata", fqn=old_default, setAsDefault=True)
    client.call("create_metadata", fqn=current_form, formType="OBJECT", setAsDefault=True)
    assert xml(source)[0].findtext("Properties/DefaultForm") == current_form
    client.call("modify_metadata", fqn=address, properties=[dict(name="DefaultForm", value=old_default)])
    assert xml(source)[0].findtext("Properties/DefaultForm") == old_default
    client.call("modify_metadata", fqn=address, properties=[
        dict(name="Synonym", value=synonym), dict(name="DefaultForm", value=current_form),
    ])
    obj, field = client.call("get_metadata_details", objectFqns=[address, field_address])["objects"]
    assert obj["properties"]["Synonym"] == synonym
    assert any(n["kind"] == "Attribute" and n["name"] == attribute for n in obj["children"])
    assert field["fqn"] == field_address
    layout = client.call("get_form_layout_snapshot", formPath=current_form)
    added = client.call("add_form_element", formPath=current_form, revision=layout["revision"],
                        dataPath="Объект." + attribute)
    client.call("bind_form_command", formPath=current_form, revision=added["revision"],
                moduleRevision=layout["moduleRevision"], button=button, command=command, handler=handler,
                createHandler=True)
    verify_snapshot(client, address, form, attribute, button, command, handler)
    verify_xml(source, address, *keys)
    assert object_module.read_bytes() == original_module
    before = saved_files(source)
    client.call("create_metadata", True, fqn=field_address)
    client.call("create_metadata", True, fqn=address + ".Form." + name(), revision=obj["revision"] + "-stale")
    client.call("create_metadata", True, fqn=address + ".Form." + name(), formType="LIST")
    client.call("create_metadata", True, fqn=other + ".Attribute." + name())
    client.call("create_metadata", True, fqn=address + ".Template." + name(),
                properties=[dict(name="TemplateType", value="DataCompositionSchema")])
    client.call("modify_metadata", True, fqn=address, properties=[dict(name="DefaultForm", value=other_form)])
    client.call("modify_metadata", True, fqn=address, properties=[dict(name="Name", value=name())])
    client.call("add_form_element", True, formPath=current_form, revision=layout["revision"],
                dataPath="Объект." + attribute)
    assert saved_files(source) == before


def roundtrip(designer, folder, members, keys):
    def designer_call(mode, *args):
        log = folder / "designer.log"
        log.unlink(missing_ok=True)
        run([designer, mode, *args, "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", log],
            folder, log, timeout=120)

    designer_call("CREATEINFOBASE", "File=db;")
    for desc, address, suffix in members:
        artifact = folder / (desc.stem + suffix)
        designer_call("DESIGNER", "/F", folder / "db", "/LoadExternalDataProcessorOrReportFromFiles", desc, artifact)
        assert artifact.stat().st_size > 0
        output = folder / "dump" / desc.name
        output.parent.mkdir(exist_ok=True)
        designer_call("DESIGNER", "/F", folder / "db", "/DumpExternalDataProcessorOrReportToFiles", output, artifact)
        verify_xml(output, address, *keys)
    print("Designer built and exported both external objects, form bindings preserved", flush=True)


def check(base, designer):
    area, shared = base / "Workspace", base / "Shared"
    write(area, "Configuration.xml", descriptor("Configuration", name()))
    config_before = (area / "Configuration.xml").read_bytes()
    keys = (*(name() for _ in range(5)), "Новый заголовок")
    members = []
    with patch.dict(os.environ, ONEC_NO_LSP="1", ZCODE_DATA_BASE_DIR=str(base / "profile")):
        with reader(area) as url:
            state = workspace(url)
            assert state["versions"], "Для newExternalMember требуется установленная 1С"
            state = workspace(url, op="newProject", revision=state["revision"], kind="externalFolder",
                              label=shared.name, path=str(base), version=state["versions"][0], owner="main")
            group = next(p for p in state["projects"] if p["kind"] == "externalFolder")
            for kind, tag, suffix in (("report", "ExternalReport", ".erf"),
                                      ("processor", "ExternalDataProcessor", ".epf")):
                member = name()
                state = workspace(url, op="newExternalMember", revision=state["revision"],
                                  id=group["id"], kind=kind, name=member)
                members.append((shared / member / (member + ".xml"), tag + "." + member, suffix))
            with mcp(url) as client:
                for i, (source, address, _) in enumerate(members):
                    other, other_address, _ = members[1 - i]
                    before = saved_files(other)
                    client.project = source.stem
                    exercise(client, source, address, other_address, keys)
                    assert saved_files(other) == before
        assert (area / "Configuration.xml").read_bytes() == config_before
        print("MCP stdio edited both members independently through the shared Workspace", flush=True)
        with reader(area) as url, mcp(url) as client:
            for source, address, _ in members:
                client.project = source.stem
                verify_snapshot(client, address, *keys[:-1])
        for source, _, _ in members:
            assert not (source.parent / ".metadata").exists() and not (source.parent / ".build").exists()
        with mcp(shared) as client:
            for source, address, _ in members:
                client.project = source.stem
                verify_snapshot(client, address, *keys[:-1])
        print("MCP stdio verified bindings after reopen and direct opening", flush=True)
        if designer:
            area_workspace = Workspace(Dump(area))
            try:
                with workspace_scope(area_workspace), temporary_directory(prefix="external-forms-") as tmp:
                    assert Path(tmp).parent == runtime(area) / "tmp"
                    roundtrip(designer, Path(tmp), members, keys)
            finally:
                area_workspace.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--designer", type=lambda path: Path(path).resolve(strict=True))
    args = parser.parse_args()
    with TemporaryDirectory(prefix="bt-external-forms-") as tmp:
        check(Path(tmp).resolve(), args.designer)
