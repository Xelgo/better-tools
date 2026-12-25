"""Own and borrowed objects of an extension made through stdio MCP, on a disposable 1C file database.

python -B tests/check_mcp_extension.py [VERSION]
"""

import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"))
from check_metadata_scenarios import APP, MCP, reader, standalone
from metadata import Dump, xml
from platform_paths import installed
from projects import Workspace

EXTENSION, MODULE, CATALOG = "Дополнение", "CommonModules/Расчёты/Ext/Module.bsl", "Catalogs/Товары.xml"
OWN = "Catalogs/Расш_Склады.xml"
ORIGINAL = "Функция Цена(Сумма) Экспорт\n\tВозврат Сумма;\nКонецФункции\n"
INTERCEPT = ('&Вместо("Цена")\nФункция Расш_Цена(Сумма)\n\tВозврат ПродолжитьВызов(Сумма) * 2;\nКонецФункции')


def create(fqn, kind=None):
    return dict(action="create", fqn=fqn, properties=[dict(name="type", value=kind)] if kind else [])


def attributes(root, path):
    return {item.findtext("Properties/Name"): item for item in xml(root / path)[0].findall("ChildObjects/Attribute")}


def sources(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and path.suffix in (".xml", ".bsl") and path.name != "ConfigDumpInfo.xml"}


def exercise(root, version, folder):
    src, addon = root / "main", root / "addon"
    base = dict(name="Проверка", kind="file", folder=str(root / "db"), version=version, useStandalone=True)
    standalone.run(folder, base, "infobase", "create")
    standalone.run(folder, base, "extension", "create", "--name=" + EXTENSION, "--name-prefix=Расш_")
    standalone.export(folder, base, src)
    standalone.export(folder, base, addon, extension=EXTENSION)
    os.environ["ZCODE_DATA_BASE_DIR"] = str(root / "profile")
    ws = Workspace(Dump(src))
    try:
        ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", path=str(addon), owner="main"))
        ws.change(dict(op="bind", revision=ws.state["revision"], owner="main", base=base))
    finally:
        ws.close()

    with reader(src) as url, subprocess.Popen(
            ["node", APP / "mcp.mjs", url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8") as proc:
        try:
            client = MCP(proc)
            projects = client.call("list_projects")["projects"]
            name = next(p["name"] for p in projects if p["kind"] == "extension")

            def call(tool, **args):
                return client.call(tool, projectName=name, **args)

            def update():
                result = client.call("update_database", confirm=True)
                deadline = time.monotonic() + 300
                while result["state"] == "running":
                    assert time.monotonic() < deadline, result
                    result = client.call("get_database_update", operationId=result["operationId"])
                assert result["state"] == "done", result
                commands = [step.get("command", "") for step in result["steps"]]
                print(result["message"][:300], flush=True)
                return [command for command in commands if "import" in command or "apply" in command]

            client.call("apply_metadata_changes", operations=[
                create("Catalog.Виды"), create("Catalog.Товары"), create("Catalog.Товары.Attribute.Артикул", "String(20)"),
                create("Catalog.Товары.Attribute.Вид", "CatalogRef.Виды"), create("CommonModule.Расчёты")])
            revision = client.call("read_module_source", modulePath=MODULE)["revision"]
            client.call("write_module_source", modulePath=MODULE, revision=revision, source=ORIGINAL)
            assert update()
            before = sources(src)

            call("apply_metadata_changes", operations=[
                create("Catalog.Склады"), create("Catalog.Склады.Attribute.Адрес", "String(100)"),
                create("Catalog.Склады.Attribute.Площадь", "Number(10,2)")])
            for fqn in ("Catalog.Товары", "Catalog.Товары.Attribute.Вид"):
                assert call("borrow_metadata", fqn=fqn)["created"]
            call("create_metadata", fqn="Catalog.Товары.Attribute.Расш_Склад",
                 properties=[dict(name="type", value="CatalogRef.Расш_Склады")])
            assert call("borrow_metadata", modulePath=MODULE)["created"]
            revision = call("read_module_source", modulePath=MODULE)["revision"]
            call("edit_module_method", modulePath=MODULE, revision=revision, action="add", name="Расш_Цена",
                 source=INTERCEPT)
            for fqn in ("Catalog.Расш_Склады", "Catalog.Товары", "Catalog.Виды", "CommonModule.Расчёты"):
                report = call("check_object", fqn=fqn)
                assert not report["total"], report
            assert not call("borrow_metadata", fqn="Catalog.Товары")["created"]
            assert sources(src) == before

            loaded = update()
            assert any("apply" in command for command in loaded), loaded
            again = update()
            assert not again, again
        finally:
            proc.stdin.close()

    out, main = root / "out", root / "main-out"
    standalone.export(folder, base, out, extension=EXTENSION)
    standalone.export(folder, base, main)
    assert set(attributes(out, OWN)) == {"Адрес", "Площадь"}
    assert xml(out / OWN)[0].findtext("Properties/ObjectBelonging") != "Adopted"
    fields = attributes(out, CATALOG)
    assert set(fields) == {"Вид", "Расш_Склад"}, set(fields)
    for own, original in ((xml(out / CATALOG)[0], xml(src / CATALOG)[0]),
                          (fields["Вид"], attributes(src, CATALOG)["Вид"])):
        assert own.findtext("Properties/ObjectBelonging") == "Adopted"
        assert own.findtext("Properties/ExtendedConfigurationObject") == original.get("uuid")
    assert INTERCEPT in (out / MODULE).read_text("utf-8-sig")
    assert set(attributes(main, CATALOG)) == {"Артикул", "Вид"}
    assert sources(src) == before


if __name__ == "__main__":
    wanted = sys.argv[1] if len(sys.argv) > 1 else ""
    number, programs = next((v, p) for v, p in installed().items() if not wanted or v == wanted or v.startswith(wanted + "."))
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        exercise(Path(tmp).resolve(), number, programs)
    print("MCP extension OK", number)
