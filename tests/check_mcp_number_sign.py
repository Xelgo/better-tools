"""Check numeric qualifiers through MCP stdio on disposable source projects."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_metadata_scenarios import APP, MCP, reader
from check_forms import descriptor, write
from metadata import Dump, xml
from projects import Workspace
from storage import runtime


def seed(root, extension=False):
    props = ("<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
             "<NamePrefix>ТД_</NamePrefix>") if extension else ""
    write(root, "Configuration.xml", descriptor("Configuration", root.name, properties=props))


@contextmanager
def mcp(target):
    with subprocess.Popen(["node", APP / "mcp.mjs", target], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, encoding="utf8",
                          env=dict(os.environ, ONEC_PYTHON=sys.executable)) as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
        assert proc.returncode == 0, proc.returncode


def details(client, root, fqn, sign):
    target = dict(projectName=root.name, objectFqns=[fqn], full=True)
    row, = client.call("get_metadata_details", **target)["objects"]
    props = {prop["key"]: prop for prop in row["properties"]}
    expected = dict(Digits="15", FractionDigits="2", AllowedSign=sign)
    assert {key: props[key]["value"] for key in expected} == expected, props
    assert props["AllowedSign"]["kind"] == "readonly", props["AllowedSign"]
    catalog, attribute = fqn.split(".")[1::2]
    fields = xml(root / "Catalogs" / (catalog + ".xml"))[0].findall("ChildObjects/Attribute/Properties")
    field, = [p.find("Type") for p in fields if p.findtext("Name") == attribute]
    assert field.findtext("Type") == "xs:decimal"
    assert {key: field.findtext("NumberQualifiers/" + key) for key in expected} == expected
    return row["revision"]


def scenario(client, root, catalog, attribute):
    project = dict(projectName=root.name)
    catalog = client.call("create_metadata", **project, fqn="Catalog." + catalog)["fqn"]
    price = dict(project, fqn=catalog + ".Attribute." + attribute)
    legacy = dict(project, fqn=price["fqn"] + "ПоУмолчанию")

    def write_type(tool, target, value, **args):
        return client.call(tool, **target, properties=[dict(name="type", value=value)], **args)

    write_type("create_metadata", price, "Number(15,2,Nonnegative)")
    details(client, root, price["fqn"], "Nonnegative")
    write_type("create_metadata", legacy, "Number(15,2)")
    details(client, root, legacy["fqn"], "Any")
    write_type("modify_metadata", price, "Number(15,2)")
    old_revision = details(client, root, price["fqn"], "Any")
    write_type("modify_metadata", price, "Число(15, 2, Неотрицательный)", revision=old_revision)
    revision = details(client, root, price["fqn"], "Nonnegative")
    assert revision != old_revision
    path = root / "Catalogs" / (catalog.split(".")[1] + ".xml")
    before = path.read_bytes()

    def reject(tool, target, properties, revision, message):
        result = client.request("tools/call", dict(name=tool, arguments=dict(
            target, revision=revision, properties=[dict(name="Comment", value="Без записи"), *properties])))
        assert result.get("isError") and message in result["content"][0]["text"], result
        assert path.read_bytes() == before

    for value, message in (("Number(15,2,Negative)", "Any или Nonnegative"),
                           ("String(15,2,Nonnegative)", "только для числового типа"),
                           ("Number(15,16,Nonnegative)", "точность")):
        prop = [dict(name="type", value=value)]
        reject("create_metadata", dict(project, fqn=price["fqn"] + "Ошибка"), prop, revision, message)
        reject("modify_metadata", price, prop, revision, message)
    reject("modify_metadata", price, [dict(name="AllowedSign", value="Any")], revision,
           "Свойство недоступно для изменения")
    reject("modify_metadata", price, [dict(name="type", value="Number(15,2,Any)")], old_revision,
           "Файл изменён на диске")
    return price["fqn"], legacy["fqn"]


def form_attribute(client, root, catalog):
    address = dict(projectName=root.name, formPath=catalog + ".Form.Карточка")
    client.call("create_metadata", projectName=root.name, fqn=address["formPath"], formType="CUSTOM")
    revision = client.call("get_form_layout_snapshot", **address)["revision"]
    client.call("add_form_element", **address, revision=revision, kind="Attribute", name="Сумма",
                type="Число(15,2,Неотрицательное)")
    path = root / "Catalogs" / catalog.split(".")[1] / "Forms/Карточка/Ext/Form.xml"
    assert xml(path).findtext("Attributes/Attribute[@name='Сумма']/Type/NumberQualifiers/AllowedSign") == "Nonnegative"


def exercise(base):
    area, main, extension = (base / name for name in ("Область", "Конфигурация", "Прокат"))
    area.mkdir()
    seed(main)
    seed(extension, extension=True)
    workspace = Workspace(Dump(area))
    try:
        for kind, root, owner in (("configuration", main, ""), ("extension", extension, "main")):
            workspace.change(dict(op="project", revision=workspace.state["revision"], kind=kind,
                                  path=str(root), owner=owner))
    finally:
        workspace.close()

    with reader(area) as url, mcp(url) as client:
        for tool in ("create_metadata", "modify_metadata"):
            guide = client.call("get_tool_guide", toolName=tool)["description"]
            assert '{"name":"type","value":"Number(15,2,Nonnegative)"}' in guide and "Number(15,2,Any)" in guide
        main_fields = scenario(client, main, "Запасы", "Сумма")
        extension_fields = scenario(client, extension, "Инструменты", "Цена")
        form_attribute(client, main, "Catalog.Запасы")

    projects = ((main, main_fields), (extension, extension_fields))
    with reader(area) as url, mcp(url) as client:
        for root, (price, legacy) in projects:
            details(client, root, legacy, "Any")
            revision = details(client, root, price, "Nonnegative")
            client.call("modify_metadata", projectName=root.name, fqn=price, revision=revision,
                        properties=[dict(name="type", value="Number(15,2,Any)")])

    with reader(area) as url, mcp(url) as client:
        for root, fields in projects:
            for fqn in fields:
                details(client, root, fqn, "Any")
            assert not runtime(root).exists()
            assert not (root / ".build/BetterTools").exists()
        assert runtime(area).is_dir()

    with mcp(main) as client:
        fqn = main_fields[0]
        details(client, main, fqn, "Any")
        client.call("modify_metadata", fqn=fqn, properties=[dict(name="type", value="Number(15,2,Nonnegative)")])
        details(client, main, fqn, "Nonnegative")
    assert runtime(main).is_dir()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="better-tools-number-sign-") as directory:
        base = Path(directory).resolve()
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1"):
            exercise(base)
    print("MCP number sign OK")
