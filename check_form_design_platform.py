"""Round trip a generated catalog with bound controls through isolated 1C file databases."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import Conflict, Dump, revision, save
from creation import catalog, create
from metadata import xml
from check_form_design import ui, sync_playwright


def exercise(base, exe):
    def run(*args):
        result = subprocess.run([exe, "infobase", *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"],
                                capture_output=True, cwd=base, timeout=120)
        log = (result.stdout + result.stderr).decode("utf8", "replace")
        if result.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(log[-1800:])

    root, out = base / "src", base / "out"
    run("create")
    run("config", "export", root)
    dump = Dump(root)
    owner, form, product, amount, table, column, attr, group = ("М"+uuid4().hex[:8] for _ in range(8))
    path = create(dump, dict(kind="Catalog", name=owner, revision=catalog(dump)["revision"]), Conflict)["item"]["path"]
    additions = [dict(kind="Attribute", parent="0.0", name=product, type="string"),
                 dict(kind="Attribute", parent="0.0", name=amount, type="decimal"),
                 dict(kind="TabularSection", parent="0.0", name=table)]
    draft = dict(path=path, revision=revision(dump.path(path).read_bytes()), structure=dict(add=additions), changes={})
    parent = next(n["id"] for n in save(dump, draft, True)["nodes"] if n["kind"] == "TabularSection")
    additions.append(dict(kind="Attribute", parent=parent, name=column, type="string"))
    card = save(dump, draft)
    assert table in card["catalogFields"]
    spec = dict(path=path, revision=card["revision"], kind="Form", name=form, formType="OBJECT",
                setAsDefault=True, formFields=["Код", "Наименование", product, amount, table])
    rel = create(dump, spec, Conflict)["item"]["path"][:-4] + "/Ext/Form.xml"
    other, second, rows, cell = ("М" + uuid4().hex[:8] for _ in range(4))
    create(dump, dict(kind="Catalog", name=other, revision=catalog(dump)["revision"]), Conflict)
    second_spec = dict(path=path, revision=revision(dump.path(path).read_bytes()), kind="Form",
                       name=second, formType="OBJECT")
    second_rel = create(dump, second_spec, Conflict)["item"]["path"][:-4] + "/Ext/Form.xml"
    secondary = dump.path(second_rel).read_bytes()
    main = xml(secondary).find("Attributes/Attribute").get("name")
    changes = [dict(attributeType=dict(name=main, type="CatalogObject", reference=other)),
               dict(attribute=dict(name=rows, type="ValueTable")),
               dict(attribute=dict(name=cell, table=rows, type="string"))]
    save(dump, dict(path=second_rel, revision=revision(secondary), structure=dict(formSteps=changes), changes={}))
    original = dump.path(rel).read_bytes()
    extra_type = "М" + uuid4().hex[:8]
    types = ["Color", "Font", "StandardBeginningDate", "AccountType", "HorizontalAlign", "AnalysisDataType"]
    steps = [dict(attribute=dict(name=extra_type, type="boolean")),
             dict(attributeType=dict(name=extra_type, types=[dict(type=k) for k in types])),
             dict(attribute=dict(name=attr, type="string", length=200)),
             dict(element=dict(kind="UsualGroup", name=group, before=table)),
             dict(move=dict(names=[product, amount], parent=group)),
             dict(element=dict(dataPath=attr, parent=group, before=product))]
    body = dict(path=rel, revision=revision(original), structure=dict(formSteps=steps), changes={})
    preview = save(dump, body, True)
    item = next(n for n in preview["nodes"] if n["kind"] == "InputField" and n["name"] == attr)
    body["changes"][next(p["id"] for p in item["props"] if p["key"] == "MultiLine")] = "true"
    result = save(dump, body)
    handler = attr + "ПриИзменении"
    binding = dict(handler=handler, createHandler=True, event="OnChange", elementRef=item["id"],
                   moduleRevision=result["bindingInfo"]["moduleRevision"])
    save(dump, dict(path=rel, revision=result["revision"], bindCommand=binding))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        ui_group, ui_attr, ui_handler = ui(browser, root, dict(
            form=form, path=rel.removesuffix("/Ext/Form.xml"), main="Объект"))
        browser.close()

    def verify(folder):
        from data_types import read_types
        attrs = xml(folder / second_rel).find("Attributes")
        assert attrs.findtext(f"Attribute[@name='{main}']/Type/Type") == "cfg:CatalogObject." + other
        assert attrs.findtext(f"Attribute[@name='{rows}']/Columns/Column[@name='{cell}']/Type/Type") == "xs:string"
        data = xml(folder / rel)
        field = data.find(f"Attributes/Attribute[@name='{extra_type}']/Type")
        assert {entry["type"] for entry in read_types(field, form=True)} == set(types)
        items = data.find(f"ChildItems/UsualGroup[@name='{group}']/ChildItems")
        assert [e.get("name") for e in items] == [attr, product, amount]
        assert items[0].findtext("DataPath") == attr and items[0].findtext("MultiLine") == "true"
        assert items[0].findtext("Events/Event[@name='OnChange']") == handler
        assert data.findtext(f"Attributes/Attribute[@name='{attr}']/Type/StringQualifiers/Length") == "200"
        assert data.findtext("ChildItems/Table/ChildItems/InputField/DataPath") == f"Объект.{table}.{column}"
        assert data.findtext("ChildItems/Table/ChildItems/LabelField/DataPath") == f"Объект.{table}.LineNumber"
        extra = data.find(f"ChildItems/UsualGroup[@name='{ui_group}']/ChildItems/InputField[@name='{ui_attr}']")
        assert extra.findtext("DataPath") == ui_attr and extra.findtext("MultiLine") == "true"
        assert extra.findtext("Events/Event[@name='OnChange']") == ui_handler
        assert data.findtext(f"Attributes/Attribute[@name='{ui_attr}']/Type/StringQualifiers/Length") == "240"
        source = (folder / rel).with_suffix("").joinpath("Module.bsl").read_text("utf-8-sig")
        for method in (handler, ui_handler):
            assert source.count(f"&НаКлиенте\nПроцедура {method}(Элемент)") == 1

    verify(root)
    run("config", "import", root)
    run("config", "export", out)
    verify(out)
    print("Catalog, table, group, independent field and client event OK", exe, flush=True)


if __name__ == "__main__":
    for binary in sys.argv[1:] or sorted(Path("C:/Program Files/1cv8").glob("*/bin/ibcmd.exe")):
        with TemporaryDirectory() as tmp:
            exercise(Path(tmp), binary)
