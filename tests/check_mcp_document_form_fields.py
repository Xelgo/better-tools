"""Create selected document fields over MCP stdio and optionally round-trip through Designer."""

import argparse
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_forms import descriptor, name, write
from check_mcp_list_columns import Designer, mcp
from check_metadata_scenarios import reader, xml
from app import Dump, Workspace
from storage import runtime, temporary_directory, workspace_scope


def owner_file(root, document):
    return root / "Documents" / (document + ".xml")


def verify_xml(root, document, form, fields, columns):
    owner = xml(owner_file(root, document))[0]
    assert owner.findtext("Properties/DefaultObjectForm") == f"Document.{document}.Form.{form}"
    assert form in [node.text for node in owner.findall("ChildObjects/Form")]
    folder = owner_file(root, document).with_suffix("") / "Forms"
    assert xml(folder / (form + ".xml"))[0].findtext("Properties/FormType") == "Managed"
    layout = xml(folder / form / "Ext/Form.xml")
    main, = [a for a in layout.findall("Attributes/Attribute") if a.findtext("MainAttribute") == "true"]
    assert main.findtext("Type/Type") == f"cfg:DocumentObject.{document}"
    assert main.findtext("SavedData") == "true"
    prefix = main.get("name") + "."
    controls = layout.findall("ChildItems/*")
    assert [(n.tag, n.findtext("DataPath")) for n in controls] == [
        (kind, prefix + field) for kind, field in zip(("InputField",) * 3 + ("Table",), fields)
    ]
    assert controls[0].findtext("QuickChoice") == "true"
    table = controls[-1]
    assert table.find("AutoCommandBar") is not None
    assert [(n.tag, n.findtext("DataPath")) for n in table.findall("ChildItems/*")] == [
        (kind, prefix + fields[-1] + "." + column)
        for kind, column in zip(("LabelField", "InputField", "CheckBoxField"), ("LineNumber", *columns))
    ]


def exercise(client, root, document, form, fields, prefix=""):
    def create(kind, key, **options):
        return client.call("create_metadata", fqn=f"{kind}.{key}", **options)

    def typed(address, field, datatype):
        return create(address + ".Attribute", field, properties=[dict(name="type", value=datatype)])

    def snapshot(address):
        return client.call("get_form_layout_snapshot", formPath=address)

    def reject(address, selection, purpose="OBJECT", **options):
        args = dict(projectName=client.project, fqn=address, formType=purpose,
                    setAsDefault=True, formFields=selection, **options)
        response = client.request("tools/call", dict(name="create_metadata", arguments=args))
        assert response.get("isError"), response
        return response["content"][0]["text"]

    enumeration = create("Enum", name())["fqn"]
    create(enumeration + ".EnumValue", name())
    catalog = create("Catalog", name())["fqn"]
    address = create("Document", document)["fqn"]
    assert address == f"Document.{prefix}{document}"
    for key, datatype in zip(fields[:3], [enumeration.replace("Enum.", "EnumRef."),
                                         catalog.replace("Catalog.", "CatalogRef."), "String(100)"]):
        typed(address, key, datatype)
    section = create(address + ".TabularSection", fields[-1])["fqn"]
    columns = [fields[0], name()]
    typed(section, columns[0], "Number(10,2)")
    typed(section, columns[1], "Boolean")
    create(address + ".TabularSection", name())

    forms = address + ".Form."
    owner = owner_file(root, prefix + document)
    form_folder = owner.with_suffix("") / "Forms"
    selected = forms + form
    before = owner.read_bytes()
    assert "Нет такого реквизита" in reject(selected, [fields[0], name()])
    assert "Нет такого реквизита" in reject(selected, [fields[-1] + "." + columns[0]])
    assert "Поле уже размещено" in reject(selected, [fields[-1], fields[-1]])
    assert "Поле уже размещено" in reject(selected, ["Дата", "Date"])
    for purpose in ("LIST", "CHOICE", "CUSTOM"):
        reject(selected, fields, purpose)
    reject(selected, [])
    reject(selected, fields, revision="stale")
    assert owner.read_bytes() == before and not form_folder.exists()

    create(address + ".Form", form, formType="OBJECT", formFields=fields, setAsDefault=True)
    layout = snapshot(selected)
    assert [(node["kind"], node["data"]) for node in layout["children"]] == [
        (kind, "Объект." + field) for kind, field in zip(("InputField",) * 3 + ("Table",), fields)
    ]
    assert [(node["kind"], node["data"]) for node in layout["children"][-1]["children"]] == [
        (kind, "Объект." + fields[-1] + "." + column)
        for kind, column in zip(("LabelField", "InputField", "CheckBoxField"), ("LineNumber", *columns))
    ]
    verify_xml(root, prefix + document, form, fields, columns)

    before = owner.read_bytes()
    files = {file: file.read_bytes() for file in form_folder.rglob("*") if file.is_file()}
    reject(forms + name(), [fields[0], fields[0]])
    assert owner.read_bytes() == before
    assert {file: file.read_bytes() for file in form_folder.rglob("*") if file.is_file()} == files

    empty, implicit, listed = name(), name(), name()
    create(address + ".Form", empty, formType="OBJECT")
    create(address + ".Form", implicit)
    create(address + ".Form", listed, formType="LIST")
    assert snapshot(forms + empty)["children"] == snapshot(forms + implicit)["children"] == []
    table, = snapshot(forms + listed)["children"]
    assert [node["data"] for node in table["children"]] == ["Список.Date", "Список.Number"]
    assert xml(owner)[0].findtext("Properties/DefaultObjectForm") == selected
    assert "табличных частей" in client.call("get_tool_guide", toolName="create_metadata")[
        "schema"]["properties"]["formFields"]["description"]
    return columns


def check(base, args):
    area, source, addon = (base / folder for folder in ("Workspace", "Configuration", args.extension))
    area.mkdir()
    with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1"):
        workspace = Workspace(Dump(area))
        try:
            with workspace_scope(workspace), temporary_directory(prefix="document-fields-") as scratch:
                scratch = Path(scratch)
                assert scratch.parent == runtime(area) / "tmp"
                if args.designer:
                    platform = Designer(args.designer, scratch)
                    platform.run("CREATEINFOBASE", "File=db;")
                    assert (platform.database / "1Cv8.1CD").is_file()
                    platform.export(scratch / "seed")
                    shutil.copytree(scratch / "seed", source)
                else:
                    write(source, "Configuration.xml", descriptor("Configuration", name()))
                write(addon, "Configuration.xml", descriptor(
                    "Configuration", args.extension,
                    properties=("<ConfigurationExtensionPurpose>AddOn</ConfigurationExtensionPurpose>"
                                f"<NamePrefix>{args.prefix}</NamePrefix>"),
                ))
                for kind, path, options in (("configuration", source, {}), ("extension", addon, {"owner": "main"})):
                    workspace.change(dict(op="project", revision=workspace.state["revision"],
                                          kind=kind, path=str(path), **options))
                with reader(area) as url, mcp(url) as client:
                    projects = {project["kind"]: project["name"] for project in client.call("list_projects")["projects"]}
                    client.project = projects["configuration"]
                    columns = exercise(client, source, args.document, args.form, args.fields)
                    before = (source / "Configuration.xml").read_bytes()
                    client.project = projects["extension"]
                    exercise(client, addon, args.document, args.form, args.fields, args.prefix)
                    assert (source / "Configuration.xml").read_bytes() == before
                for root in (source, addon):
                    assert not (root / ".metadata").exists() and not (root / ".build").exists()
                print("MCP stdio, external configuration and extension, snapshots and XML OK", flush=True)
                if args.designer:
                    platform.command("/LoadConfigFromFiles", source)
                    platform.command("/UpdateDBCfg")
                    exported = scratch / "roundtrip"
                    platform.export(exported)
                    verify_xml(exported, args.document, args.form, args.fields, columns)
                    print("Designer LOAD / UpdateDBCfg / DUMP preserved document form and bindings", flush=True)
        finally:
            workspace.close()

        with mcp(source) as client:
            address = f"Document.{args.document}.Form.{name()}"
            client.call("create_metadata", fqn=address, formFields=[args.fields[-1], args.fields[0]])
            layout = client.call("get_form_layout_snapshot", formPath=address)
            assert [n["data"] for n in layout["children"]] == [
                "Объект." + key for key in (args.fields[-1], args.fields[0])
            ]
        assert runtime(source).is_dir() and not (source / ".build").exists()
        print("MCP stdio, direct opening and implicit OBJECT with field selection OK", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--designer", type=lambda path: Path(path).resolve(strict=True))
    parser.add_argument("--document", default=name())
    parser.add_argument("--form", default=name())
    parser.add_argument("--fields", nargs=4, default=[name() for _ in range(4)])
    parser.add_argument("--extension", default=name())
    parser.add_argument("--prefix", default="ТСТ_")
    with TemporaryDirectory(prefix="bt-document-form-fields-") as tmp:
        check(Path(tmp).resolve(), parser.parse_args())
