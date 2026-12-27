"""Acceptance of Workspace borrow on isolated, synthetic Designer exports."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from metadata import Dump, xml
from app import document, revision
from projects import Workspace, prefix


def describe(folder, path, content):
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" xmlns:v8="http://v8.1c.ru/8.1/data/core" '
        'xmlns:cfg="http://v8.1c.ru/8.1/data/enterprise/current-config" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" version="2.21">'
        + content + "</MetaDataObject>", encoding="utf-8-sig")


def descriptor(kind, name, props="", children=""):
    return (f'<{kind} uuid="{uuid4()}"><Properties><Name>{name}</Name>{props}</Properties>'
            f'<ChildObjects>{children}</ChildObjects></{kind}>')


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and ".build" not in p.parts and ".BetterTools" not in p.parts and ".metadata" not in p.parts and ".better-tools" not in p.parts}


def check(folder):
    root, addon = folder / "base", folder / "addon"
    describe(root, "Configuration.xml", descriptor("Configuration", "Проект", children=
             "<CommonForm>Перечень</CommonForm><Catalog>Узлы</Catalog><Catalog>Виды</Catalog><Enum>Состояния</Enum>"))
    describe(addon, "Configuration.xml", descriptor("Configuration", "Проверка",
             "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    describe(root, "Catalogs/Виды.xml", descriptor("Catalog", "Виды", "<DescriptionLength>64</DescriptionLength>"))
    common = "CommonForms/Перечень.xml"
    describe(root, common, descriptor("CommonForm", "Перечень", "<FormType>Managed</FormType>"))
    main = root / "CommonForms/Перечень/Ext/Form.xml"
    main.parent.mkdir(parents=True)
    main.write_text(
        '<Form xmlns="http://v8.1c.ru/8.3/xcf/logform" xmlns:v8="http://v8.1c.ru/8.1/data/core" version="2.21">'
        '<AutoCommandBar name="Полоса" id="-1"/><Attributes><Attribute name="Позиции" id="1">'
        '<Type><v8:Type>cfg:DynamicList</v8:Type></Type><MainAttribute>true</MainAttribute>'
        '<Settings><MainTable>Catalog.Виды</MainTable></Settings></Attribute></Attributes></Form>', "utf-8-sig")

    describe(root, "Enums/Состояния.xml", descriptor("Enum", "Состояния", children=
             descriptor("EnumValue", "Введено") + descriptor("EnumValue", "Закрыто")))
    path = "Catalogs/Узлы.xml"
    form = "Catalogs/Узлы/Forms/Редактор.xml"
    text = ("<Type><v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>17</v8:Length>"
            "<v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers></Type>")
    describe(root, path, descriptor("Catalog", "Узлы", "<DescriptionLength>45</DescriptionLength>",
             descriptor("Attribute", "Метка", text) + descriptor("Attribute", "Цвет", text)
             + descriptor("TabularSection", "Состав", children=descriptor("Attribute", "Вид",
                "<Type><v8:Type>cfg:CatalogRef.Виды</v8:Type></Type>") + descriptor("Attribute", "Ключ", text))
             + "<Form>Редактор</Form>"))
    describe(root, form, descriptor("Form", "Редактор", "<FormType>Managed</FormType>"))
    source = root / (form[:-4] + "/Ext/Form.xml")
    source.parent.mkdir(parents=True)
    source.write_text(
        '<Form xmlns="http://v8.1c.ru/8.3/xcf/logform" xmlns:v8="http://v8.1c.ru/8.1/data/core" '
        'xmlns:cfg="http://v8.1c.ru/8.1/data/enterprise/current-config" version="2.21">'
        '<AutoCommandBar name="ОсновнаяПанель" id="-1"/>'
        '<Value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:type="xr:DesignTimeRef">Enum.Состояния.EnumValue.Закрыто</Value>'
        '<ChildItems><InputField name="Метка" id="1"><DataPath>Данные.Метка</DataPath></InputField>'
        '<InputField name="Значение" id="2"><DataPath>Данные.Состав.Вид</DataPath></InputField></ChildItems>'
        '<Attributes><Attribute name="Данные" id="1"><Type><v8:Type>cfg:CatalogObject.Узлы</v8:Type></Type>'
        '<MainAttribute>true</MainAttribute></Attribute></Attributes></Form>', encoding="utf-8-sig")
    snapshot = files(root)
    workspace = Workspace(Dump(root), folder / "profile/workspaces/index.json")
    try:
        def request(**args):
            return workspace.change(dict(revision=workspace.state["revision"], **args))

        ext = request(op="project", kind="extension", path=str(addon), owner="")["projects"][-1]["id"]
        command = dict(op="borrow", id=ext, path=path, kind="Attribute", ref="0.0.1.2.1.0", name="Вид")

        def reject(**args):
            before = files(addon)
            try:
                request(**(command | args))
            except ValueError:
                assert files(addon) == before
                return
            raise AssertionError(args)

        reject()
        request(op="project", id=ext, path=str(addon), owner="main")
        reject(id="main")
        reject(name="Ключ")
        reject(ref="0.0.1.0")
        reject(path=prefix(ext) + path)
        reject(path="../base/" + path)
        first = request(**command)
        assert first["created"] and first["path"] == prefix(ext) + path and first["ref"]
        lookup = dict(op="original", path=first["path"], kind="Attribute", name="Вид", ref=first["ref"])
        assert first["ref"] != command["ref"]
        origin = xml(root / path)[0].find("ChildObjects/TabularSection/ChildObjects/Attribute")
        assert request(**lookup) == dict(path=path, ref=command["ref"], kind="Attribute", name="Вид",
                                         project="main", uuid=origin.get("uuid"))
        dependency = addon / "Catalogs/Виды.xml"
        assert xml(dependency)[0].find("Properties/DescriptionLength") is None
        request(op="borrow", id=ext, path=common, kind="CommonForm", name="Перечень", mainAttribute="Form")
        assert xml(dependency)[0].findtext("Properties/DescriptionLength") == "64"
        assert xml(addon / path)[0].findtext("Properties/ExtendedConfigurationObject") == xml(root / path)[0].get("uuid")
        attrs = xml(addon / path)[0].findall("ChildObjects/TabularSection/ChildObjects/Attribute")
        assert len(attrs) == 1 and attrs[0].findtext("Properties/Type/Type") == "cfg:CatalogRef.Виды"
        assert not xml(addon / path)[0].findall("ChildObjects/Attribute")
        assert request(**command)["paths"] == []
        own = descriptor("Attribute", "Собственный", text).encode()
        raw = (addon / path).read_bytes()
        pos = raw.rindex(b"</ChildObjects>")
        (addon / path).write_bytes(raw[:pos] + own + raw[pos:])
        form_request = dict(op="borrow", id=ext, path=form, kind="Form", name="Редактор")
        request(**form_request)
        target = addon / source.relative_to(root)
        assert xml(target).find("BaseForm") is not None
        address = prefix(ext) + source.relative_to(root).as_posix()

        def inspect():
            dump, rel, _ = workspace.resolve(address)
            return document(dump, rel, target.read_bytes())

        untouched = files(addon)
        virtual = inspect()["baseFormAttributes"][0]["objectSource"]
        rows = [n for g in virtual["children"] for n in g["children"]]
        names = {n["label"]: n for n in rows}
        assert len(rows) == len(names)
        assert names["Собственный"]["extensionOrigin"] == "own"
        assert names["Метка"]["extensionOrigin"] == "source" and names["Метка"]["owner"] == path
        assert names["Наименование"]["dataType"].startswith("Строка")
        columns = {c["label"]: c for g in names["Состав"]["children"] for c in g["children"]}
        assert columns["Вид"]["extensionOrigin"] == "borrowed"
        assert columns["Ключ"]["extensionOrigin"] == "source" and files(addon) == untouched
        enum = xml(addon / "Enums/Состояния.xml")[0]
        assert [e.findtext("Properties/Name") for e in enum.findall("ChildObjects/EnumValue")] == ["Закрыто"]
        assert len(xml(addon / path)[0].findall("ChildObjects/Attribute")) == 1
        request(**form_request, mainAttribute="Form")
        owner = xml(addon / path)[0]
        names = {x.findtext("Properties/Name") for x in owner.findall("ChildObjects/Attribute")}
        assert names == {"Метка", "Собственный"}, names
        assert owner.findtext("ChildObjects/Attribute/Properties/Type/StringQualifiers/Length") == "17"
        assert len(owner.findall("ChildObjects/TabularSection/ChildObjects/Attribute")) == 2
        request(**form_request, mainAttribute="All")
        owner = xml(addon / path)[0]
        assert len(owner.findall("ChildObjects/Attribute")) == 3
        assert len(owner.findall("ChildObjects/TabularSection/ChildObjects/Attribute")) == 2
        assert len(owner.findall("ChildObjects/Form")) == 1 and own in (addon / path).read_bytes()
        # Only the working part references extension-owned metadata. Never resolve it against the base.
        local = ('<Attribute name="Свой" id="1000017"><Type><v8:Type>cfg:CatalogRef.Локальный</v8:Type></Type>'
                 '<Value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                 'xsi:type="xr:DesignTimeRef">Enum.Внутренние.EnumValue.Свое</Value></Attribute>')
        target.write_bytes(target.read_bytes().replace(b"</Attributes>", local.encode() + b"</Attributes>", 1))
        before = files(addon)
        assert not request(**form_request, mainAttribute="All")["created"]
        assert files(addon) == before and snapshot == files(root)
        stale = dict(op="refreshForm", path=address, formRevision=revision(target.read_bytes()), stamp=inspect()["stamp"])
        original = source.read_bytes()
        source.write_bytes(original.replace(b"</ChildItems>", b'<InputField name="Additional" id="55"/></ChildItems>'))
        assert inspect()["stamp"] != stale["stamp"]
        try:
            request(**stale)
        except ValueError:
            assert files(addon) == before
        else:
            raise AssertionError("stale form accepted")
        module = target.with_suffix("") / "Module.bsl"
        module.parent.mkdir(exist_ok=True)
        module.write_text("// preserved", "utf8")
        current = inspect()
        assert current["extensionForm"]["outdated"]
        result = request(**(stale | {"stamp": current["stamp"]}))
        assert result["updated"] and address in result["paths"]
        assert xml(target).find("BaseForm/ChildItems/InputField[@name='Additional']") is not None
        assert xml(target).find("Attributes/Attribute[@name='Свой']") is not None
        assert module.read_text("utf8") == "// preserved"
        assert not inspect()["extensionForm"]["outdated"]
        request(op="project", id=ext, path=str(addon), owner="")
        try:
            request(**lookup)
        except ValueError:
            pass
        else:
            raise AssertionError("navigation from detached extension")
        assert not inspect().get("extensionForm", {}).get("available")
        try:
            request(**(stale | {"stamp": inspect()["stamp"], "formRevision": revision(target.read_bytes())}))
        except ValueError:
            pass
        else:
            raise AssertionError("detached extension accepted")
        request(op="project", id=ext, path=str(addon), owner="main")
        source.write_bytes(original)
        # A stale UUID with the right label must never silently reattach to another object.
        other = (addon / path).read_bytes()
        old_uuid = xml(root / path)[0].get("uuid").encode()
        (addon / path).write_bytes(other.replace(old_uuid, str(uuid4()).encode()))
        reject()
        assert snapshot == files(root)
    finally:
        workspace.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(Path(directory).resolve())
    print("Workspace borrow OK")
