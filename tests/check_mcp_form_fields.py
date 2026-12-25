"""Build and validate a bound enum field exclusively through Better Tools MCP."""
from pathlib import Path
import os
import subprocess
import tempfile
from check_metadata_scenarios import APP, MCP, standalone

CATALOG = "Catalog.ММ_Курочка2"
ENUM = "Enum.ММ_СтепеньПрожарки"
ATTR = "СтепеньПрожарки"
FORM = CATALOG + ".Form.ФормаЭлемента"
VALUES = [("Легкая", "Лёгкая"), ("Средняя", "Средняя"), ("Сильная", "Сильная")]
FIELDS = ["Код", "Наименование", ATTR]


def creation(fqn, synonym, **more):
    return dict(action="create", fqn=fqn, properties=[dict(name="Synonym", value=synonym)], **more)


def populate(client):
    changes = [creation(ENUM, "Степень прожарки")]
    changes.extend(creation(ENUM + ".EnumValue." + key, label) for key, label in VALUES)
    field = creation(CATALOG + ".Attribute." + ATTR, "Степень прожарки")
    field["properties"].append(dict(name="type", value="EnumRef.ММ_СтепеньПрожарки"))
    changes.append(field)
    changes.append(creation(FORM,"Форма элемента",formType="OBJECT", setAsDefault=True, formFields=FIELDS))
    return client.call("apply_metadata_changes",operations=changes)


def exercise(client):
    client.call("create_metadata", fqn=CATALOG)
    client.call("create_metadata", True, fqn=FORM, formFields=["НетТакогоПоля"])
    populate(client)
    details=client.call("get_metadata_details",objectFqns=[CATALOG,ENUM])["objects"]
    assert details[0]["properties"]["DefaultObjectForm"] == FORM
    assert [c["name"] for c in details[1]["children"] if c["kind"]=="EnumValue"] == [v[0] for v in VALUES]
    snap=client.call("get_form_layout_snapshot",formPath=FORM)
    assert [(n["kind"], n["name"], n["data"]) for n in snap["children"]] == [
        ("InputField", name, "Объект." + {"Код": "Code", "Наименование": "Description"}.get(name, name)) for name in FIELDS
    ]
    assert snap["children"][-1]["DropListButton"] == "true"
    assert snap["children"][-1]["title"] == "Степень прожарки"
    other = FORM + "Доп"
    client.call("create_metadata",fqn=other,formType="OBJECT")
    client.call("add_form_fields",True,formPath=other,fields=FIELDS,revision="stale")
    revision=client.call("get_form_layout_snapshot",formPath=other)["revision"]
    client.call("add_form_fields",formPath=other,fields=["Наименование"],revision=revision)
    client.call("add_form_fields",True,formPath=other,fields=[ATTR],revision=revision)
    client.call("add_form_fields",formPath=other,fields=[ATTR])
    client.call("add_form_fields",True,formPath=other,fields=[ATTR])
    controls=client.call("get_form_layout_snapshot",formPath=other)["children"]
    assert [n["data"] for n in controls] == ["Объект.Description","Объект."+ATTR]
    common_properties(client, FORM)
    commands(client, other)
    common_properties(client, other, mixed_kinds=True)
    print(client.call("validate_configuration",version="8.3.27.2214"),flush=True)


def common_properties(client, form, mixed_kinds=False):
    snap=client.call("get_form_layout_snapshot",formPath=form)
    items=snap["children"]
    refs=[items[0]["ref"],items[-1]["ref"]]
    def props(ids, fail=False, **changes):
        return client.call("form_element_properties",fail,formPath=form,revision=snap["revision"],refs=ids,
                           changes=[dict(name=name,value=value) for name,value in changes.items()])
    def common():
        return {p["key"]:p for p in props(refs)["properties"]}
    assert "Enabled" in common() and "Name" not in common()
    props(refs,True,Name="Нельзя")
    if mixed_kinds:
        assert "MultiLine" not in common()
    saved=props(refs[:1],Enabled=False)
    props(refs,True,Enabled=False)
    snap["revision"]=saved["revision"]
    assert common()["Enabled"]["mixed"]
    snap["revision"]=props(refs,Enabled=False)["revision"]
    assert common()["Enabled"]["value"]=="false" and not common()["Enabled"]["mixed"]
    snap["revision"]=props(refs,Enabled=True)["revision"]
    assert common()["Enabled"]["value"]=="true"


def commands(client, form):
    def snapshot():
        return client.call("get_form_layout_snapshot", formPath=form)
    def bind(snap, fail=False, **options):
        return client.call("bind_form_command", fail, formPath=form, revision=snap["revision"],
                           moduleRevision=snap["moduleRevision"], **options)
    before=snapshot()
    params=dict(button="КнопкаПроверки", command="Проверить", handler="ПроверитьНажатие", title="Проверить")
    bind(before, True, **params)
    bind(before, createHandler=True, **params)
    bind(before, True, createHandler=True, **params)
    current=snapshot()
    assert current["buttons"] == [{"name":params["button"],"command":"Form.Command.Проверить"}]
    assert current["commands"] == [{"name":params["command"],"handler":params["handler"]}]
    assert current["handlers"] == [params["handler"]]
    bind(dict(current,moduleRevision=before["moduleRevision"]),True,**params)
    bind(current,button="Повторить",command="Проверить",handler="ПроверитьНажатие")
    bind(snapshot(),button="Повторить",command="Уточнить",handler="УточнитьНажатие",createHandler=True)
    state=bind(snapshot(),button="Повторить",command="Уточнить",handler="ПроверитьНажатие")
    assert state["handlers"]==["ПроверитьНажатие","УточнитьНажатие"]
    assert state["commands"][-1]["handler"]=="ПроверитьНажатие"
    assert state["buttons"][-1]["command"]=="Form.Command.Уточнить"
    assert snapshot()["children"][-1]["kind"]=="Button"
    unplaced=bind(snapshot(), command="НоваяКоманда",handler="НоваяКоманда",createHandler=True)
    assert len(unplaced["buttons"])==2
    placed=bind(unplaced,command="НоваяКоманда",handler="НоваяКоманда",button="КнопкаНовая",before=ATTR)
    assert snapshot()["children"][1]["name"]=="КнопкаНовая"
    moved=client.call("move_form_element",formPath=form,revision=placed["revision"],
                      element="КнопкаНовая",target=ATTR,position="after")
    assert moved["order"][:3]==["Наименование",ATTR,"КнопкаНовая"]
    for event,handler in [("OnOpen","ПриОткрытии"),("OnCreateAtServer","ПриСозданииНаСервере")]:
        current=snapshot()
        client.call("bind_form_event",formPath=form,revision=current["revision"],moduleRevision=current["moduleRevision"],
                    event=event,handler=handler,createHandler=True)
        assert any(e["event"]==event and e["handler"]==handler for e in snapshot()["events"])
    current=snapshot()
    client.call("bind_form_event",True,formPath=form,revision=current["revision"],moduleRevision=current["moduleRevision"],
                event="OnCreateAtServer",handler="ПриОткрытии")
    assert snapshot()["revision"] == current["revision"]


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="bt-form-fields-") as tmp:
        base=Path(tmp)
        folder=Path("C:/Program Files/1cv8/8.3.27.2214/bin")
        db=dict(kind="file",folder=str(base/"db"))
        standalone.run(folder,db,"infobase","create")
        standalone.export(folder,db,base/"src")
        with subprocess.Popen(["node",APP/"mcp.mjs",base/"src"],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,encoding="utf8",
                              env=dict(os.environ,ZCODE_DATA_BASE_DIR=str(base/"profile"))) as proc:
            try:
                exercise(MCP(proc))
            finally:
                proc.stdin.close()
                proc.wait(timeout=10)

