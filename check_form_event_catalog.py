"""Catalog of managed form events, including forms borrowed without their main attribute."""
from collections import Counter
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from check_extension_borrow import describe, descriptor
from extension_forms import original
from form_events import CATALOG, available, definitions, describe_events, target
from metadata import Dump, xml


def events(rows):
    return {r["event"]: r for r in rows}


def test_versions():
    counts = Counter(r[1] for group in CATALOG.values() for r in group.values())
    assert counts == {"НаКлиенте": 184, "НаСервере": 20, "НаСервереБезКонтекста": 1}
    for version in (15, 16, 17, 20, 21):
        root = xml(f'<Form version="2.{version}"/>'.encode())
        owner = events(definitions(root, "Form", "Report"))
        fields = events(definitions(root, "InputField", ""))
        sheets = events(definitions(root, "SpreadSheetDocumentField", ""))
        assert ("AddInDetachmentOnError" in owner) == (version >= 16)
        assert ("OnPasteFromClipboard" in owner) == (version >= 17)
        assert ("AfterComposeResult" in owner) == (version >= 21)
        assert len(fields["StartChoice"]["args"].split(", ")) == (4 if version >= 16 else 3)
        assert len(fields["ChoiceProcessing"]["args"].split(", ")) == (5 if version >= 16 else 3)
        assert len(sheets["AdditionalDetailProcessing"]["args"].split(", ")) == (6 if version >= 21 else 4)
        assert owner["OnOpen"]["context"] == "НаКлиенте"
        assert owner["OnCreateAtServer"]["context"] == "НаСервере"
        assert "BeforeWriteAtServer" not in owner
        unbound = xml(b'<Table name="Table" id="1"/>')
        assert set(events(available(root, unbound))) == {"OnChange", "DragCheck", "Drag", "DragStart", "DragEnd"}


def attribute(kind, name="Объект"):
    return (f'<Attribute name="{name}" id="1"><Type><Type>{kind}</Type></Type>'
            '<MainAttribute>true</MainAttribute></Attribute>')


def test_owners():
    for kind, owner, event in (
        ("cfg:DocumentObject.Заказ", "Document", "BeforeWrite"),
        ("cfg:CatalogObject.Клиенты", "Catalog", "BeforeWriteAtServer"),
        ("cfg:ConstantsSet", "Constants", "AfterWrite"),
        ("cfg:InformationRegisterRecordManager.Контакты", "InformationRegisterRecord", "BeforeWrite"),
        ("cfg:InformationRegisterRecordSet.Контакты", "InformationRegisterRecordSet", "OnReadAtServer"),
        ("cfg:ExternalReportObject.Анализ", "Report", "OnComposeResult"),
        ("dcsset:SettingsComposer", "SettingsComposer", "OnUpdateUserSettingSetAtServer"),
        ("cfg:BusinessProcessObject.Поток", "BusinessProcess", "BeforeStart"),
        ("cfg:TaskObject.Заказ", "Task", "BeforeExecute"),
    ):
        root = xml(f'<Form version="2.21"><Attributes>{attribute(kind)}</Attributes></Form>'.encode())
        info = describe_events(root)
        assert info["ownerKind"] == owner and event in events(info["events"])
        assert available(root) == info["events"]


def test_borrowed(folder):
    source, extension = folder / "source", folder / "extension"
    for path in (source, extension):
        describe(path, "Configuration.xml", descriptor("Configuration", "Стенд"))
    owner = "Documents/Заказ/Forms/Карточка"
    name = owner + ".xml"
    body = owner + "/Ext/Form.xml"
    describe(source, name, descriptor("Form", "Карточка"))
    uid = xml(source / name)[0].get("uuid")
    def link(identity):
        describe(extension, name, descriptor("Form", "Карточка", "<ObjectBelonging>Adopted</ObjectBelonging>"
                 f"<ExtendedConfigurationObject>{identity}</ExtendedConfigurationObject>"))

    link(uid)
    base, ext = Dump(source), Dump(extension)
    ext.base_configuration, ext.base_dump = str(source), base
    (source / body).parent.mkdir(parents=True)
    (source / body).write_text('<Form version="2.21"><Events><Event name="OnClose">Основная</Event></Events>'
                               '<ChildItems><Table name="Перечень" id="1"><DataPath>список</DataPath></Table></ChildItems>'
                               f'<Attributes>{attribute("cfg:DocumentObject.Заказ")}'
                               '<Attribute name="Список" id="2"><Type><Type>cfg:DynamicList</Type></Type></Attribute>'
                               '</Attributes></Form>', "utf8")
    current = ('<Form version="2.20"><Events><Event name="OnOpen" callType="Before">До</Event>'
               '<Event name="OnOpen" callType="After">После</Event></Events>'
               '<ChildItems><Table name="Перечень" id="1"><DataPath>список</DataPath><Events>'
               '<Event name="OnGetDataAtServer" callType="Override">Замена</Event>'
               '<Event name="Selection">Выбор</Event></Events></Table></ChildItems>'
               '<BaseForm><Events><Event name="OnClose">Снимок</Event></Events>'
               '<ChildItems><Table name="Перечень" id="1"/></ChildItems></BaseForm></Form>')
    root = xml(current.encode())
    verified = original(ext, body)
    assert verified is not None and not root.findall("Attributes/Attribute")
    info = describe_events(root, verified)
    form = events(info["events"])
    assert info["ownerKind"] == "Document" and "BeforeWriteAtServer" in form
    assert not form["OnClose"]["handler"] and not form["OnClose"]["bindings"]
    assert form["OnOpen"]["handler"] == "До"
    assert form["OnOpen"]["bindings"] == [
        dict(callType="before", handler="До"), dict(callType="after", handler="После")]
    [(ref, table)] = info["eventTargets"].items()
    assert table["type"] == "Table:DynamicList"
    key = "OnGetDataAtServer"
    assert table["handlers"][key] == "Замена"
    assert table["bindings"][key] == [dict(callType="instead", handler="Замена")]
    assert table["bindings"]["Selection"] == [dict(callType="", handler="Выбор")]
    rows = events(available(root, target(root, ref), verified))
    assert rows[key]["bindings"] == table["bindings"][key]
    assert rows[key]["context"] == "НаСервереБезКонтекста"
    assert rows[key]["args"] == "ИмяЭлемента, Настройки, Строки"
    assert "OnHover" not in rows
    assert "BeforeWrite" not in events(available(root))
    assert key not in events(available(root, target(root, ref)))
    omitted = xml(current.replace("<DataPath>список</DataPath>", "").encode())
    assert key in events(available(omitted, target(omitted, ref), verified))
    assert describe_events(omitted, verified)["eventTargets"][ref]["type"] == "Table:DynamicList"
    omitted.find("BaseForm/ChildItems/Table").set("name", "Подмена")
    assert key not in events(available(omitted, target(omitted, ref), verified))
    own = xml(current.replace("<BaseForm>", f'<Attributes>{attribute("cfg:DynamicList", "Список")}</Attributes>'
                              "<BaseForm>").encode())
    assert describe_events(own, verified)["ownerKind"] == "List"
    override = xml(current.replace("<BaseForm>", f'<Attributes>{attribute("xs:string", "Список")}</Attributes>'
                                   "<BaseForm>").encode())
    assert key not in events(available(override, target(override, ref), verified))
    link(uuid4())
    assert original(ext, body) is None
    assert "BeforeWrite" not in events(available(root, source=original(ext, body)))


def platform(base, exe):
    from app import Conflict
    from creation import catalog, create

    def run(*args):
        result = subprocess.run([exe, "infobase", *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"],
                                capture_output=True, cwd=base, timeout=90)
        log = (result.stdout + result.stderr).decode("utf8", "replace")
        if result.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(log[-1800:])

    root, out = base / "seed", base / "export"
    run("create")
    run("config", "export", root)
    dump = Dump(root)
    version = xml(root / "Configuration.xml").get("version")
    spec = dict(kind="CommonForm", name="М" + uuid4().hex[:10], revision=catalog(dump)["revision"])
    rel = create(dump, spec, Conflict)["item"]["path"][:-4] + "/Ext/Form.xml"
    layout = root / rel
    layout.parent.mkdir(parents=True, exist_ok=True)
    doc = xml(f'<Form version="{version}"/>'.encode())
    expected = {}

    def handlers(tag, number, owner=""):
        pairs = [(r["event"], f'Тест{number}{r["event"]}') for r in definitions(doc, tag, owner)]
        expected[tag, str(number)] = pairs
        return "<Events>" + "".join(f'<Event name="{k}">{v}</Event>' for k, v in pairs) + "</Events>"

    controls = []
    for i, kind in enumerate((k for k in CATALOG if k not in ("ExtendedTooltip", "Form")), 1):
        contents = "<DataPath>Таблица</DataPath>" if kind == "Table" else ""
        if kind == "InputField":
            contents += ('<ExtendedTooltip name="Подсказка" id="174">'
                         + handlers("ExtendedTooltip", 174) + '</ExtendedTooltip>')
        controls.append(f'<{kind} name="Поле{i}" id="{i}">{contents}{handlers(kind, i)}</{kind}>')
    controls.append('<Table name="БезПривязки" id="175">' + handlers("Table", 175, "Unbound") + '</Table>')
    layout.write_text(f'<Form xmlns="http://v8.1c.ru/8.3/xcf/logform" xmlns:v8="http://v8.1c.ru/8.1/data/core" '
                      f'version="{version}"><AutoCommandBar name="ФормаКоманднаяПанель" id="-1"/>'
                      f'{handlers("Form", 0)}<ChildItems>{"".join(controls)}</ChildItems><Attributes>'
                      '<Attribute name="Таблица" id="1"><Type><v8:Type>v8:ValueTable</v8:Type></Type>'
                      '</Attribute></Attributes></Form>', encoding="utf-8-sig")
    run("config", "import", root)
    run("config", "export", out)
    count = 0
    for item in xml(out / rel).iter():
        key = item.tag, item.get("id", "0")
        if key not in expected:
            continue
        actual = [(e.get("name"), e.text) for e in item.findall("Events/Event")]
        assert actual == expected.pop(key), (key, actual)
        count += len(actual)
    assert not expected, list(expected)
    print("Form XML round trip", version, count, "bindings", exe, flush=True)


if __name__ == "__main__":
    test_versions()
    test_owners()
    with TemporaryDirectory() as tmp:
        test_borrowed(Path(tmp).resolve())
    print("Form event signatures, versions, contexts, original resolution and multiple bindings OK")
    if "--platform" in sys.argv:
        executables = sorted(Path("C:/Program Files/1cv8").glob("*/bin/ibcmd.exe"))
        assert executables, "ibcmd is required"
        for binary in executables:
            with TemporaryDirectory() as folder:
                platform(Path(folder).resolve(), binary.resolve())
