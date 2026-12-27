"""Own and borrowed objects of an extension made through stdio MCP, on a disposable 1C file database.

python -B tests/check_mcp_extension.py [VERSION]
"""

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"))
from check_metadata_scenarios import APP, MCP, reader, standalone
from app import save
from metadata import Dump, xml
from platform_paths import installed
from predefined import Predefined
from projects import Workspace

EXTENSION, MODULE, CATALOG = "Дополнение", "CommonModules/Расчёты/Ext/Module.bsl", "Catalogs/Товары.xml"
OWN = "Catalogs/Расш_Склады.xml"
FORM = "Catalogs/Товары/Forms/Карточка"
DOCUMENT_FORM = "Document.Заказ.Form.Карточка"
DOCUMENT_BODY = "Documents/Заказ/Forms/Карточка/Ext/Form.xml"
OWN_FORM = "Catalog.Товары.Form.Расш_Сведения"
FIELDS = ["Код", "Наименование", "Артикул", "Вид", "Статус", "Цены"]
ORIGINAL = "Функция Цена(Сумма) Экспорт\n\tВозврат Сумма;\nКонецФункции\n"
INTERCEPT = ('&Вместо("Цена")\nФункция Расш_Цена(Сумма)\n\tВозврат ПродолжитьВызов(Сумма) * 2;\nКонецФункции')


def create(fqn, kind=None):
    return dict(action="create", fqn=fqn, properties=[dict(name="type", value=kind)] if kind else [])


def predefine(dump):
    """MCP has no tool for predefined items, so the editor of the IDE adds one."""
    path = CATALOG[:-4] + "/Ext/Predefined.xml"
    row = dict(id=str(uuid4()), name="Доставка", code="1", description="Доставка", folder=False, parent="")
    save(dump, dict(path=path, revision=Predefined(dump, path).document()["revision"], changes=dict(rows=[row])))


def attributes(root, path):
    return {item.findtext("Properties/Name"): item for item in xml(root / path)[0].findall("ChildObjects/Attribute")}


def sources(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and path.suffix in (".xml", ".bsl") and path.name != "ConfigDumpInfo.xml"
            and ".metadata" not in path.parts}


def check_form(call, form):
    report = call("check_object", fqn=form)
    assert report["state"] == "checked" and not report["total"], report
    return call("get_form_layout_snapshot", formPath=form)


def edit_form(call, state, tool, **args):
    if tool.startswith("bind_"):
        args.update(moduleRevision=state["moduleRevision"], createHandler=True)
    call(tool, formPath=DOCUMENT_FORM, revision=state["revision"], **args)
    return check_form(call, DOCUMENT_FORM)


def document_form(main):
    main("apply_metadata_changes", operations=[create("Document.Заказ"),
         create("Document.Заказ.Attribute.Примечание", "String(80)")])
    main("create_metadata", fqn=DOCUMENT_FORM, formType="OBJECT", setAsDefault=True)
    state = check_form(main, DOCUMENT_FORM)
    state = edit_form(main, state, "add_form_element", dataPath="Объект.Примечание")
    state = edit_form(main, state, "bind_form_event", event="OnOpen", handler="ПриОткрытии")
    state = edit_form(main, state, "bind_form_event", event="OnChange", handler="ПриИзменении",
                      elementRef=state["children"][0]["ref"])
    return edit_form(main, state, "bind_form_command", command="Печать", handler="Печать")


def extension_forms(call):
    call("create_metadata", fqn=OWN_FORM, formType="OBJECT")
    own = check_form(call, OWN_FORM)
    assert own["origin"] == "own"
    call("add_form_fields", formPath=OWN_FORM, revision=own["revision"], fields=["Артикул"])
    assert check_form(call, OWN_FORM)["children"][0]["origin"] == "own"

    assert call("borrow_metadata", fqn=DOCUMENT_FORM, mainAttribute="Form")["created"]
    state = check_form(call, DOCUMENT_FORM)
    assert state["origin"] == "borrowed" and not state["extensionForm"]["outdated"]
    assert "Объект.Примечание" in state["dataPaths"]
    state = edit_form(call, state, "add_form_element", kind="Attribute", name="Расш_Текст", type="String(40)")
    state = edit_form(call, state, "add_form_element", dataPath="Расш_Текст")
    state = edit_form(call, state, "bind_form_command", command="Расш_Проверить", button="Расш_Кнопка",
                      handler="Расш_Проверить")
    state = edit_form(call, state, "form_element_properties", refs=[state["children"][0]["ref"]],
                      changes=[dict(name="Enabled", value=False)])
    for mode in ("before", "after"):
        state = edit_form(call, state, "bind_form_event", event="OnOpen", callType=mode)
    return edit_form(call, state, "bind_form_event", event="OnChange", callType="instead",
                     elementRef=state["children"][0]["ref"])


def refresh(call):
    state = call("get_form_layout_snapshot", formPath=DOCUMENT_FORM)
    assert state["extensionForm"]["outdated"]
    result = call("refresh_form", formPath=DOCUMENT_FORM, revision=state["revision"], stamp=state["stamp"])
    assert result["updated"] and DOCUMENT_BODY in result["files"], result
    state = check_form(call, DOCUMENT_FORM)
    assert not state["extensionForm"]["outdated"]
    assert {item["name"]: item["origin"] for item in state["children"]} == {
        "Примечание": "borrowed", "Условия": "borrowed", "Расш_Текст": "own", "Расш_Кнопка": "own"}
    assert {item["name"]: item["origin"] for item in state["attributes"]} == {
        "Объект": "borrowed", "Расш_Текст": "own"}
    assert {item["name"]: item["origin"] for item in state["commands"]} == {
        "Печать": "source", "Расш_Проверить": "own"}
    return state


def verify_forms(root):
    own = xml(root / "Catalogs/Товары/Forms/Расш_Сведения/Ext/Form.xml")
    assert own.find("BaseForm") is None and own.findtext("ChildItems/InputField/DataPath") == "Объект.Артикул"
    form = xml(root / DOCUMENT_BODY)
    assert form.find("BaseForm/ChildItems/LabelDecoration[@name='Условия']") is not None
    assert form.findtext("ChildItems/InputField[@name='Примечание']/Enabled") == "false"
    assert form.findtext("Attributes/Attribute[@name='Расш_Текст']/Type/Type") == "xs:string"
    assert form.findtext("ChildItems/InputField[@name='Расш_Текст']/DataPath") == "Расш_Текст"
    assert form.findtext("Commands/Command[@name='Расш_Проверить']/Action") == "Расш_Проверить"
    events = form.findall("Events/Event") + form.findall("ChildItems/InputField/Events/Event")
    assert {(e.get("name"), e.get("callType", "Before"), e.text) for e in events} == {
        ("OnOpen", "Before", "Расш_ПриОткрытииПеред"), ("OnOpen", "After", "Расш_ПриОткрытииПосле"),
        ("OnChange", "Override", "Расш_ПримечаниеПриИзмененииВместо")}
    module = (root / (DOCUMENT_BODY[:-4] + "/Module.bsl")).read_text("utf-8-sig")
    for event in events:
        args = "Элемент" if event.get("name") == "OnChange" else "Отказ"
        assert f"&НаКлиенте\nПроцедура {event.text}({args})" in module, module


def exercise(root, version, folder):
    src, addon = root / "main", root / "addon"
    base = dict(name="Проверка", kind="file", folder=str(root / "db"), version=version, useStandalone=True)
    standalone.run(folder, base, "infobase", "create")
    standalone.run(folder, base, "extension", "create", "--name=" + EXTENSION, "--name-prefix=Расш_")
    standalone.export(folder, base, src)
    # ibcmd of 1C 8.3.27 and 8.5.1 ignores --name-prefix, so the base gets it from the files.
    seed = root / "seed"
    standalone.export(folder, base, seed, extension=EXTENSION)
    text, count = re.subn(r"<NamePrefix(?:/>|>[^<]*</NamePrefix>)", "<NamePrefix>Расш_</NamePrefix>",
                          (seed / "Configuration.xml").read_bytes().decode("utf-8-sig"))
    assert count == 1
    (seed / "Configuration.xml").write_bytes(text.encode("utf-8-sig"))
    for _, args in standalone.load_steps(seed, EXTENSION):
        standalone.run(folder, base, *args)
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

            def update(unchanged=False):
                result = client.call("update_database", confirm=True)
                deadline = time.monotonic() + 300
                while result["state"] == "running":
                    assert time.monotonic() < deadline, result
                    result = client.call("get_database_update", operationId=result["operationId"])
                assert result["state"] == "done", result
                if unchanged:
                    assert "Нет изменений" in result["message"], result
                commands = [step.get("command", "") for step in result["steps"]]
                print(result["message"][:300], flush=True)
                return [command for command in commands if "import" in command or "apply" in command]

            client.call("apply_metadata_changes", operations=[
                create("Catalog.Виды"), create("Catalog.Товары"), create("Catalog.Товары.Attribute.Артикул", "String(20)"),
                create("Catalog.Товары.Attribute.Вид", "CatalogRef.Виды"), create("Enum.Статусы"),
                create("Enum.Статусы.EnumValue.Новый"), create("Catalog.Товары.Attribute.Статус", "EnumRef.Статусы"),
                create("Catalog.Товары.TabularSection.Цены"),
                create("Catalog.Товары.TabularSection.Цены.Attribute.Цена", "Number(15,2)"), create("CommonModule.Расчёты")])
            client.call("create_metadata", fqn="Catalog.Товары.Form.Карточка", formFields=FIELDS, setAsDefault=True)
            initial = document_form(client.call)
            predefine(Dump(src))
            revision = client.call("read_module_source", modulePath=MODULE)["revision"]
            client.call("write_module_source", modulePath=MODULE, revision=revision, source=ORIGINAL)
            assert update()
            before = sources(src)

            call("apply_metadata_changes", operations=[
                create("Catalog.Склады"), create("Catalog.Склады.Attribute.Адрес", "String(100)"),
                create("Catalog.Склады.Attribute.Площадь", "Number(10,2)"),
                create("Catalog.Склады.Attribute.Основной", "CatalogRef.Склады")])
            for member in ("", ".Attribute.Артикул", ".Attribute.Вид", ".Attribute.Статус", ".TabularSection.Цены",
                           ".TabularSection.Цены.Attribute.Цена", ".Form.Карточка"):
                assert call("borrow_metadata", fqn="Catalog.Товары" + member)["created"], member
            call("create_metadata", fqn="Catalog.Товары.Attribute.Расш_Склад",
                 properties=[dict(name="type", value="CatalogRef.Расш_Склады")])
            assert call("borrow_metadata", modulePath=MODULE)["created"]
            revision = call("read_module_source", modulePath=MODULE)["revision"]
            call("edit_module_method", modulePath=MODULE, revision=revision, action="add", name="Расш_Цена",
                 source=INTERCEPT)
            for fqn in ("Catalog.Расш_Склады", "Catalog.Товары", "Catalog.Виды", "Enum.Статусы",
                        "CommonModule.Расчёты"):
                report = call("check_object", fqn=fqn)
                assert not report["total"], report
            assert not call("borrow_metadata", fqn="Catalog.Товары")["created"]
            assert sources(src) == before

            extension_forms(call)
            assert sources(src) == before
            edit_form(client.call, initial, "add_form_element", kind="LabelDecoration", name="Условия")
            before = sources(src)
            refresh(call)
            verify_forms(addon)
            assert sources(src) == before

            loaded = update()
            assert any("apply" in command for command in loaded), loaded
            again = update(unchanged=True)
            assert not again, again
        finally:
            proc.stdin.close()

    out, main = root / "out", root / "main-out"
    standalone.export(folder, base, out, extension=EXTENSION)
    standalone.export(folder, base, main)
    verify_forms(out)
    own = attributes(out, OWN)
    assert set(own) == {"Адрес", "Площадь", "Основной"}
    assert own["Основной"].findtext("Properties/Type/Type") == "cfg:CatalogRef.Расш_Склады"
    assert xml(out / OWN)[0].findtext("Properties/ObjectBelonging") != "Adopted"
    fields = attributes(out, CATALOG)
    assert set(fields) == {"Артикул", "Вид", "Статус", "Расш_Склад"}, set(fields)
    for own, original in ((xml(out / CATALOG)[0], xml(src / CATALOG)[0]),
                          (fields["Вид"], attributes(src, CATALOG)["Вид"])):
        assert own.findtext("Properties/ObjectBelonging") == "Adopted"
        assert own.findtext("Properties/ExtendedConfigurationObject") == original.get("uuid")
    table = xml(out / CATALOG)[0].find("ChildObjects/TabularSection")
    assert table.findtext("ChildObjects/Attribute/Properties/Name") == "Цена"
    assert xml(out / (FORM + "/Ext/Form.xml")).find("BaseForm") is not None
    assert INTERCEPT.replace("\r\n", "\n") in (out / MODULE).read_text("utf-8-sig")
    assert set(attributes(main, CATALOG)) == {"Артикул", "Вид", "Статус"}
    assert sources(src) == before


if __name__ == "__main__":
    wanted = sys.argv[1] if len(sys.argv) > 1 else ""
    number, programs = next((v, p) for v, p in installed().items() if not wanted or v == wanted or v.startswith(wanted + "."))
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        exercise(Path(tmp).resolve(), number, programs)
    print("MCP extension OK", number)
