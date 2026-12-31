"""Create catalog list columns over MCP stdio, optionally round-trip through Designer."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_forms import descriptor, write
from check_metadata_scenarios import APP, MCP, reader, xml
from app import Dump, Workspace
from project_setup import run as run_platform
from storage import runtime, temporary_directory, workspace_scope


@contextmanager
def mcp(target):
    with subprocess.Popen(
        ["node", APP / "mcp.mjs", target],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8",
    ) as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def form_xml(root, catalog, form):
    return xml(root / "Catalogs" / catalog / "Forms" / form / "Ext/Form.xml")


def verify_xml(root, catalog, form, column_keys):
    owner = xml(root / "Catalogs" / (catalog + ".xml"))[0]
    assert owner.findtext("Properties/DefaultListForm") == f"Catalog.{catalog}.Form.{form}"
    assert form in [n.text for n in owner.findall("ChildObjects/Form")]
    layout = form_xml(root, catalog, form)
    main, = [n for n in layout.findall("Attributes/Attribute") if n.findtext("MainAttribute") == "true"]
    assert main.findtext("Type/Type") == "cfg:DynamicList"
    assert main.findtext("Settings/MainTable") == f"Catalog.{catalog}"
    assert main.findtext("Settings/ManualQuery") == "false"
    table, = layout.findall("ChildItems/Table")
    assert table.findtext("DataPath") == main.get("name") == "Список"
    assert [col.findtext("DataPath") for col in table.findall("ChildItems/*")] == [
        "Список." + key for key in column_keys
    ]


def verify_choice(root, catalog, attribute):
    version = xml(root / "Configuration.xml").get("version")
    mode = {"2.20": "LockOwnerWindow", "2.21": "LockOwner"}[version]
    for name in ("Выбор", "Подбор"):
        layout = form_xml(root, catalog, name)
        assert layout.get("version") == version
        assert layout.findtext("WindowOpeningMode") == mode
    table = form_xml(root, catalog, "Подбор").find("ChildItems/Table")
    assert table.findtext("ChoiceMode") == "true"
    assert [col.findtext("DataPath") for col in table.find("ChildItems")] == [
        "Список.Description", "Список.Code", "Список." + attribute,
    ]


def replace_choice(client, root, catalog, attribute):
    address = f"Catalog.{catalog}.Form.Подбор"
    layout = client.call("get_form_layout_snapshot", formPath=address)
    table, = [n for n in layout["children"] if n["kind"] == "Table"]
    removed = client.call("remove_form_elements", formPath=address, refs=[table["ref"]], revision=layout["revision"])
    added = client.call("add_form_element", formPath=address, dataPath="Список", revision=removed["revision"])
    assert client.call("get_form_layout_snapshot", formPath=address)["revision"] == added["revision"]
    verify_choice(root, catalog, attribute)


def exercise(client, root, catalog, attribute, form):
    catalog_fqn = "Catalog." + catalog
    forms = catalog_fqn + ".Form."
    list_form = forms + form
    document = "Document.Событие"
    client.call("create_metadata", fqn=catalog_fqn)
    client.call(
        "create_metadata", fqn=catalog_fqn + ".Attribute." + attribute,
        properties=[dict(name="type", value="String(20)")],
    )
    client.call("create_metadata", fqn=catalog_fqn + ".TabularSection.Детали")
    client.call("create_metadata", fqn=document)

    def snapshot(address):
        return client.call("get_form_layout_snapshot", formPath=address)

    def create(address, purpose, **options):
        return client.call("create_metadata", fqn=address, formType=purpose, **options)

    def reject(address, fields, purpose="LIST", **opts):
        result = client.request("tools/call", dict(name="create_metadata", arguments=dict(
            projectName=client.project, fqn=address, formType=purpose, setAsDefault=True, formFields=fields, **opts,
        )))
        assert result.get("isError"), result
        return result["content"][0]["text"]

    def snapshot_columns(address, keys):
        layout = snapshot(address)
        assert layout["listSources"]["Список"]["settings"]["table"] == catalog_fqn
        table, = layout["children"]
        assert (table["kind"], table["data"]) == ("Table", "Список")
        assert [(n["kind"], n["data"]) for n in table["children"]] == [
            ("LabelField", "Список." + key) for key in keys
        ]
        return layout

    catalog_path = root / "Catalogs" / (catalog + ".xml")
    document_path = root / "Documents/Событие.xml"
    before = catalog_path.read_bytes(), document_path.read_bytes()
    assert "Нет такой колонки" in reject(list_form, ["Код", "НеизвестноеПоле"])
    assert "Нет такой колонки" in reject(list_form, ["Код", "Детали"])
    assert "Поле уже размещено" in reject(list_form, ["Код", "Код"])
    assert "Поле уже размещено" in reject(list_form, ["Код", "Code"])
    reject(list_form, [])
    reject(list_form, ["Код"], revision="stale")
    assert "Нет такой колонки" in reject(list_form, ["Детали"], purpose="CHOICE")
    reject(document + ".Form.Запрещенная", ["Дата"])
    assert (catalog_path.read_bytes(), document_path.read_bytes()) == before
    assert not (catalog_path.with_suffix("") / "Forms").exists()
    assert not (document_path.with_suffix("") / "Forms").exists()

    fields = ["Код", "Наименование", attribute]
    keys = ["Code", "Description", attribute]
    create(list_form, "LIST", formFields=fields, setAsDefault=True)
    saved = snapshot_columns(list_form, keys)
    verify_xml(root, catalog, form, keys)
    client.call("add_form_fields", True, formPath=list_form, fields=["Наименование"], revision=saved["revision"])
    assert snapshot(list_form) == saved

    reordered = forms + "ДругойПорядок"
    client.call("apply_metadata_changes", operations=[
        dict(action="create", fqn=reordered, formType="LIST", formFields=fields[::-1]),
    ])
    alternate = snapshot_columns(reordered, keys[::-1])
    client.call("add_form_element", formPath=reordered, revision=alternate["revision"],
                parent=alternate["children"][0]["name"], dataPath="Список.Ref")
    snapshot_columns(reordered, [*keys[::-1], "Ref"])

    empty = forms + "ПустойСписок"
    create(empty, "LIST")
    layout = snapshot(empty)
    assert layout["children"] == []
    assert layout["listSources"]["Список"]["settings"]["table"] == catalog_fqn

    obj = forms + "Карточка"
    create(obj, "OBJECT", formFields=["Код", attribute], setAsDefault=True)
    client.call("add_form_fields", formPath=obj, fields=["Наименование"], revision=snapshot(obj)["revision"])
    assert [(n["kind"], n["data"]) for n in snapshot(obj)["children"]] == [
        ("InputField", "Объект." + key) for key in ("Code", attribute, "Description")
    ]
    assert xml(catalog_path)[0].findtext("Properties/DefaultObjectForm") == obj
    choice = forms + "Выбор"
    create(choice, "CHOICE")
    assert snapshot(choice)["children"] == []
    assert snapshot(choice)["listSources"]["Список"]["settings"]["table"] == catalog_fqn
    create(forms + "Подбор", "CHOICE", formFields=fields, setAsDefault=True)
    table = form_xml(root, catalog, "Подбор").find("ChildItems/Table")
    assert table.findtext("ChoiceMode") == "true"
    assert [col.findtext("DataPath") for col in table.findall("ChildItems/*")] == ["Список." + key for key in keys]
    replace_choice(client, root, catalog, attribute)
    document_list = document + ".Form.Журнал"
    create(document_list, "LIST")
    table, = snapshot(document_list)["children"]
    assert [n["data"] for n in table["children"]] == ["Список.Date", "Список.Number"]

    create_guide = client.call("get_tool_guide", toolName="create_metadata")
    assert "колонки новой формы списка (LIST)" in create_guide["schema"]["properties"]["formFields"]["description"]
    assert "Без formFields" in create_guide["schema"]["properties"]["formFields"]["description"]
    add_guide = client.call("get_tool_guide", toolName="add_form_fields")
    assert "сохранённую форму элемента" in add_guide["description"] and "add_form_element" in add_guide["description"]


class Designer:
    def __init__(self, executable, directory):
        self.exe = executable
        self.directory = directory
        self.database = directory / "db"

    def run(self, mode, *args):
        log = self.directory / (mode.lower() + ".log")
        log.unlink(missing_ok=True)
        run_platform(
            [self.exe, mode, *args, "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", log],
            self.directory, log, timeout=120,
        )

    def command(self, *args):
        return self.run("DESIGNER", "/F", self.database, *args)

    def export(self, target):
        target.mkdir()
        self.command("/DumpConfigToFiles", target)
        assert (target / "Configuration.xml").is_file()


def check(base, designer, catalog, attribute, form):
    area, source = base / "Workspace", base / "Конфигурация"
    area.mkdir()
    with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1"):
        workspace = Workspace(Dump(area))
        try:
            with workspace_scope(workspace), temporary_directory(prefix="list-columns-") as scratch:
                assert Path(scratch).parent == runtime(area) / "tmp"
                if designer:
                    platform = Designer(designer, Path(scratch))
                    platform.run("CREATEINFOBASE", "File=db;")
                    assert (platform.database / "1Cv8.1CD").is_file()
                    seed = Path(scratch) / "seed"
                    platform.export(seed)
                    shutil.copytree(seed, source)
                else:
                    write(source, "Configuration.xml", descriptor("Configuration", "ПроверкаСписка"))
                workspace.change(dict(op="project", revision=workspace.state["revision"], kind="configuration",
                                      path=str(source)))
                with reader(area) as url, mcp(url) as client:
                    assert client.project == source.name
                    exercise(client, source, catalog, attribute, form)
                assert not (source / ".metadata").exists() and not (source / ".build").exists()
                print("MCP stdio in Workspace with external sources and source XML OK", flush=True)
                if designer:
                    platform.command("/LoadConfigFromFiles", source)
                    platform.command("/UpdateDBCfg")
                    exported = Path(scratch) / "roundtrip"
                    platform.export(exported)
                    verify_xml(exported, catalog, form, ["Code", "Description", attribute])
                    verify_choice(exported, catalog, attribute)
                    print("Designer LOAD / UpdateDBCfg / DUMP preserved list and choice forms", flush=True)
        finally:
            workspace.close()

        with mcp(source) as client:
            replace_choice(client, source, catalog, attribute)
            address = "Catalog." + catalog + ".Form.ПрямоеОткрытие"
            client.call("create_metadata", fqn=address, formType="LIST", formFields=[attribute, "Код"])
            layout = client.call("get_form_layout_snapshot", formPath=address)
            assert [n["data"] for n in layout["children"][0]["children"]] == [
                "Список." + attribute, "Список.Code",
            ]
        assert runtime(source).is_dir() and not (source / ".build").exists()
        print("MCP stdio direct opening OK", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--designer", type=lambda path: Path(path).resolve(strict=True))
    parser.add_argument("--catalog", default="Товары")
    parser.add_argument("--attribute", default="Артикул")
    parser.add_argument("--form", default="ОсновнойСписок")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="bt-list-columns-") as tmp:
        check(Path(tmp).resolve(), args.designer, args.catalog, args.attribute, args.form)
