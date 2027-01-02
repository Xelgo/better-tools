"""MCP creates objects in an extension and adds objects of the main configuration to it by the command of the IDE."""

from functools import partial
import unittest
from unittest.mock import patch

from test_mcp_modules import McpArea, PURPOSE, method
from check_forms import descriptor, write
from check_mcp_extension import (DOCUMENT_FORM, FIELDS, OWN_FORM, check_form, document_form,
                                 edit_form, extension_forms, predefine, refresh, verify_forms)
from designer_xml import namespaces
from metadata import Dump, xml
import projects

EXTENSION = "Дополнение"
CATALOG = "Catalogs/Товары.xml"
MODULE = "CommonModules/Расчёты/Ext/Module.bsl"
COMMAND = "Catalogs/Товары/Commands/Печать/Ext/CommandModule.bsl"
OBJECTS = (
    ("Catalog.Виды", None), ("Catalog.Товары", None), ("Catalog.Товары.Attribute.Артикул", "String(20)"),
    ("Catalog.Товары.Attribute.Вид", "CatalogRef.Виды"), ("Catalog.Товары.TabularSection.Цены", None),
    ("Catalog.Товары.TabularSection.Цены.Attribute.Цена", "Number(15,2)"), ("Catalog.Товары.Command.Печать", None),
    ("Enum.Статусы", None), ("Enum.Статусы.EnumValue.Новый", None), ("Catalog.Товары.Attribute.Статус", "EnumRef.Статусы"),
    ("CommonModule.Расчёты", None))


def created(fqn, kind=None):
    return dict(action="create", fqn=fqn, **({"properties": [dict(name="type", value=kind)]} if kind else {}))


def configuration(root, name, properties=""):
    spaces = namespaces("app cfg cmi ent lf style sys v8 v8ui web win xr xs xsi", "2.20")
    body = descriptor("Configuration", name, "", properties).partition("><")[2]
    write(root, "Configuration.xml",
          f'<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"{spaces} version="2.20"><{body}')


def support(root, path, mode):
    """The configuration may be changed, the object at the path follows its own rule."""
    uids = [xml(root / name)[0].get("uuid") for name in ("Configuration.xml", path)]
    rows = "".join(f"{rule},0,{uid},{uid}," for rule, uid in zip((1, mode), uids))
    write(root, "Ext/ParentConfigurations.bin",
          f'{{6,0,1,{uids[0]},0,{uids[0]},"1.0","Vendor","Пример",2,{rows}0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}')


def snapshot(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


class McpExtension(McpArea):
    def setUp(self):
        super().setUp()
        self.main, self.extension = self.folder / "Учёт", self.folder / EXTENSION
        configuration(self.main, "Учёт")
        self.attach("configuration", self.main)
        done = self.ask("apply_metadata_changes", "Учёт", operations=[created(*row) for row in OBJECTS])
        self.assertNotIn("error", done)
        # The answers about a configuration have no new fields.
        self.assertEqual(set(done["completed"][0]), {"fqn", "path", "ownerRevision", "uuid"})
        self.assertEqual(set(done["completed"][2]), {"fqn", "path", "revision"})
        form = self.ask("create_metadata", "Учёт", fqn="Catalog.Товары.Form.Карточка", formFields=FIELDS, setAsDefault=True)
        self.assertNotIn("error", form)
        predefine(Dump(self.main))
        write(self.main, MODULE, method("Пересчитать"))
        configuration(self.extension, EXTENSION, PURPOSE + "<NamePrefix>Расш_</NamePrefix>")
        self.target = self.attach("extension", self.extension, owner="main")
        self.before = snapshot(self.main)

    def ok(self, tool, **args):
        reply = self.ask(tool, **args)
        self.assertFalse({"error", "refused"} & set(reply), reply)
        return reply

    def refused(self, text, tool, project=EXTENSION, **args):
        before = snapshot(self.extension)
        self.assertIn(text, self.ask(tool, project, **args).get("error", "no error"))
        self.assertEqual(snapshot(self.extension), before)

    def bind(self, owner):
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], id=self.target, path=str(self.extension),
                            owner=owner))

    def silent(self, *fqns):
        """The files are correct, and the main configuration has not changed."""
        for fqn, reply in zip(fqns, self.call(*(("check_object", dict(projectName=EXTENSION, fqn=f)) for f in fqns))):
            self.assertEqual((reply.get("state"), reply.get("findings")), ("checked", []), (fqn, reply))
        self.assertEqual(snapshot(self.main), self.before)

    def borrow(self, **args):
        reply = self.ok("borrow_metadata", **args)
        self.assertEqual((reply["created"], reply["origin"]), (True, "borrowed"))
        self.assertFalse([path for path in reply["files"] if path.startswith("@")])
        before = snapshot(self.extension)
        again = self.ok("borrow_metadata", **args)
        self.assertEqual((again["created"], again["files"]), (False, []))
        self.assertIn("Уже есть", again["message"])
        self.assertEqual(snapshot(self.extension), before)
        return reply

    def original(self, path, member="."):
        """The borrowed element names its original by UUID."""
        own, source = (xml(root / path)[0].find(member) for root in (self.extension, self.main))
        self.assertEqual(own.findtext("Properties/ObjectBelonging"), "Adopted")
        self.assertEqual(own.findtext("Properties/ExtendedConfigurationObject"), source.get("uuid"))
        self.assertNotEqual(own.get("uuid"), source.get("uuid"))
        return own

    def test_own_object(self):
        # A later operation may use the name without the prefix.
        done = self.ok("apply_metadata_changes", operations=[
            created("Catalog.Склады"), created("Catalog.Склады.Attribute.Адрес", "String(100)"),
            created("Catalog.Склады.TabularSection.Зоны"), created("Catalog.Склады.Form.Карточка"),
            dict(action="modify", fqn="Catalog.Склады", properties=[dict(name="Comment", value="Свой")])])["completed"]
        self.assertEqual([row["fqn"] for row in done], ["Catalog.Расш_Склады" + rest for rest in (
            "", ".Attribute.Адрес", ".TabularSection.Зоны", ".Form.Карточка", "")])
        self.assertEqual({row["origin"] for row in done}, {"own"})
        self.assertEqual(done[0]["path"], "Catalogs/Расш_Склады.xml")
        own = xml(self.extension / done[0]["path"])[0]
        self.assertIsNone(own.find("Properties/ObjectBelonging"))
        self.assertEqual(own.findtext("Properties/Comment"), "Свой")
        # The prefix is not repeated.
        self.assertEqual(self.ok("create_metadata", fqn="Enum.Расш_Статусы")["fqn"], "Enum.Расш_Статусы")
        self.refused("уже", "create_metadata", fqn="Catalog.Склады")
        listed = self.ok("get_metadata_objects", metadataType="Catalog")["objects"]
        self.assertEqual(listed, [dict(fqn="Catalog.Расш_Склады", path="Catalogs/Расш_Склады.xml", origin="own")])
        self.silent("Catalog.Расш_Склады", "Enum.Расш_Статусы")

    def test_borrow_object_and_its_parts(self):
        reply = self.borrow(fqn="Catalog.Товары")
        self.assertEqual(sorted(reply["files"]), [CATALOG, "Configuration.xml"])
        self.assertEqual(len(self.original(CATALOG).find("ChildObjects")), 0)
        self.borrow(fqn="Catalog.Товары.Attribute.Артикул")
        self.borrow(fqn="Catalog.Товары.TabularSection.Цены")
        self.borrow(fqn="Catalog.Товары.TabularSection.Цены.Attribute.Цена")
        self.borrow(fqn="Catalog.Товары.Attribute.Вид")
        self.original(CATALOG, "ChildObjects/Attribute")
        self.original(CATALOG, "ChildObjects/TabularSection/ChildObjects/Attribute")
        # The type needs its catalog.
        self.original("Catalogs/Виды.xml")
        own = self.ok("create_metadata", fqn="Catalog.Товары.Attribute.Расш_Вес",
                      properties=[dict(name="type", value="Number(10,3)")])
        self.assertEqual(own["origin"], "own")
        details = self.ok("get_metadata_details", objectFqns=["Catalog.Товары", "Catalog.Товары.TabularSection.Цены"])
        catalog, table = details["objects"]
        self.assertEqual((catalog["origin"], table["origin"]), ("borrowed", "borrowed"))
        self.assertEqual({row["name"]: row.get("origin") for row in catalog["children"] if row["kind"] == "Attribute"},
                         {"Артикул": "borrowed", "Вид": "borrowed", "Расш_Вес": "own"})
        # A standard attribute is neither own nor borrowed. The answer about the configuration lists it too.
        standard = dict(kind="StandardAttribute", name="Номер строки")
        self.assertEqual(table["children"], [standard, dict(kind="Attribute", name="Цена", origin="borrowed")])
        table, = self.ask("get_metadata_details", "Учёт", objectFqns=["Catalog.Товары.TabularSection.Цены"])["objects"]
        # One wrong name in a list must be named in the answer of a configuration too.
        self.assertIn("Объект не найден: Catalog.Нет", self.ask(
            "get_metadata_details", "Учёт", objectFqns=["Catalog.Товары", "Catalog.Нет"])["error"])
        self.assertEqual(table["children"], [standard, dict(kind="Attribute", name="Цена")])
        self.assertEqual({row["fqn"]: row["origin"] for row in self.ok("get_metadata_objects")["objects"]},
                         {"Catalog.Товары": "borrowed", "Catalog.Виды": "borrowed"})
        self.silent("Catalog.Товары", "Catalog.Виды")

    def test_borrow_after_rename(self):
        from extension_borrow import BorrowPlan
        from language import using

        self.borrow(fqn="Catalog.Виды")
        for path in ("Configuration.xml", "Catalogs/Виды.xml", CATALOG):
            write(self.main, path, self.text(self.main, path).replace("Виды", "Группы"))
        (self.main / "Catalogs/Виды.xml").rename(self.main / "Catalogs/Группы.xml")
        with using("en"), self.assertRaisesRegex(ValueError, 'Use Designer to rename "Виды" to "Группы"'):
            BorrowPlan(Dump(self.main), Dump(self.extension)).ensure("Catalogs/Группы.xml")
        for fqn in ("Catalog.Группы", "Catalog.Товары.Attribute.Вид"):
            self.refused('Переименуйте "Виды" в "Группы"', "borrow_metadata", fqn=fqn)

    def test_borrow_long_subscription(self):
        name = "Событие" + "А" * 85
        config = "Configuration.xml"
        path = f"EventSubscriptions/{name}.xml"
        write(self.main, config, self.text(self.main, config).replace(
            "</ChildObjects>", f"<EventSubscription>{name}</EventSubscription></ChildObjects>"))
        write(self.main, path, descriptor("EventSubscription", name))
        self.borrow(fqn="EventSubscription." + name)
        self.original(path)
        result = self.ws.change(dict(op="original", revision=self.ws.state["revision"],
                                     path=f"@{self.target}/{path}", kind="EventSubscription", name=name))
        self.assertEqual(result["uuid"], xml(self.main / path)[0].get("uuid"))
        self.refused("80", "create_metadata", "Учёт", fqn="Catalog." + name)

    def test_borrow_long_reference(self):
        name = "Вид" + "А" * 80
        for path in ("Configuration.xml", CATALOG, "Catalogs/Виды.xml"):
            write(self.main, path, self.text(self.main, path).replace("Виды", name))
        path = f"Catalogs/{name}.xml"
        (self.main / "Catalogs/Виды.xml").rename(self.main / path)
        self.borrow(fqn="Catalog.Товары.Attribute.Вид")
        self.original(path)
        self.borrow(modulePath=f"Catalogs/{name}/Ext/ObjectModule.bsl")

    def test_borrow_long_command(self):
        name = "Печать" + "А" * 80
        write(self.main, CATALOG, self.text(self.main, CATALOG).replace("Печать", name))
        self.borrow(modulePath=COMMAND.replace("Печать", name))
        self.original(CATALOG, "ChildObjects/Command")

    def test_borrow_form(self):
        self.borrow(fqn="Catalog.Товары.Form.Карточка")
        self.original("Catalogs/Товары/Forms/Карточка.xml")
        self.assertIsNotNone(xml(self.extension / "Catalogs/Товары/Forms/Карточка/Ext/Form.xml").find("BaseForm"))
        self.silent("Catalog.Товары", "Catalog.Товары.Form.Карточка")

    def test_extension_forms(self):
        main = partial(self.ok, project="Учёт")
        initial = document_form(main)
        self.assertNotIn("origin", initial["children"][0])
        self.before = snapshot(self.main)
        self.borrow(fqn="Catalog.Товары.Attribute.Артикул")
        state = extension_forms(self.ok)
        self.silent(OWN_FORM, DOCUMENT_FORM)
        self.assertTrue(state["children"][0]["changed"])
        self.assertEqual(state["buttons"][0]["origin"], "own")
        self.assertEqual(state["extensionPrefix"], "Расш_")
        self.original("Documents/Заказ.xml", "ChildObjects/Attribute")
        form = dict(formPath=DOCUMENT_FORM, revision=state["revision"])
        bind = dict(form, moduleRevision=state["moduleRevision"], createHandler=True)
        self.refused("одновременно", "bind_form_event", **bind, event="OnOpen", callType="instead")
        self.refused("только для заимствованных", "bind_form_event", **bind, event="OnChange",
                     elementRef=state["children"][1]["ref"], callType="before")
        self.refused("принадлежит основной форме", "bind_form_command", **bind, command="Печать", handler="Другая")
        self.refused("уже занято", "add_form_element", **form, kind="Attribute", name="Объект", type="Boolean")
        self.refused("без параметров размещения", "add_form_element", **form, kind="Attribute", name="Реквизит",
                     type="Boolean", parent="Группа")
        self.refused("Модуль формы изменился", "bind_form_event", **dict(bind, moduleRevision="old"), event="OnOpen")
        self.assertEqual(snapshot(self.main), self.before)
        edit_form(main, initial, "add_form_element", kind="LabelDecoration", name="Условия")
        self.before = snapshot(self.main)
        self.refused("Перечитайте форму", "refresh_form", **form, stamp=state["stamp"])
        saved = refresh(self.ok)
        verify_forms(self.extension)
        self.assertFalse(self.ok("refresh_form", formPath=DOCUMENT_FORM, revision=saved["revision"],
                                 stamp=saved["stamp"])["updated"])
        self.silent(DOCUMENT_FORM)
        own = check_form(self.ok, OWN_FORM)
        self.refused("только для заимствованной", "refresh_form", formPath=OWN_FORM,
                     revision=own["revision"], stamp=own["stamp"])

    def test_borrowed_controls(self):
        form = "Catalog.Товары.Form.Карточка"
        self.refused("borrow_metadata", "get_form_layout_snapshot", formPath=form)
        self.borrow(fqn=form, mainAttribute="Form")
        self.original(CATALOG, "ChildObjects/TabularSection/ChildObjects/Attribute")
        state = check_form(self.ok, form)
        price = next(n for n in state["children"] if n["name"] == "Цены")
        self.assertTrue(all(c["origin"] == "borrowed" for c in price["children"]))
        state = self.ok("add_form_element", formPath=form, revision=state["revision"],
                        kind="LabelDecoration", name="Свой")
        args = dict(formPath=form, revision=state["revision"])
        self.refused("основной форме", "move_form_element", **args, element="Код", target="Свой", position="after")
        moved = self.ok("move_form_element", **args, element="Свой", target="Код", position="before")
        self.assertEqual(moved["order"][:2], ["Свой", "Код"])
        state = check_form(self.ok, form)
        args["revision"] = state["revision"]
        own, code = (n["ref"] for n in state["children"][:2])
        self.refused('Элемент "Код" принадлежит основной форме', "remove_form_elements", **args, refs=[own, code])
        self.assertEqual(self.ok("remove_form_elements", **args, refs=[own])["removed"], 1)
        self.assertEqual([n["name"] for n in check_form(self.ok, form)["children"]], FIELDS)
        self.silent(form)

    def test_refresh_conflict(self):
        form = "Catalog.Товары.Form.Карточка"
        self.borrow(fqn=form)
        for project, width in (("Дополнение", 15), ("Учёт", 20)):
            state = self.ok("get_form_layout_snapshot", project=project, formPath=form)
            prop = dict(formPath=form, refs=[state["children"][0]["ref"]], revision=state["revision"])
            fields = self.ok("form_element_properties", project=project, **prop)["properties"]
            self.assertIn("Width", {p["key"] for p in fields})
            self.ok("form_element_properties", project=project, **prop, changes=[dict(name="Width", value=width)])
        self.before = snapshot(self.main)
        state = check_form(self.ok, form)
        self.assertTrue(state["extensionForm"]["outdated"])
        self.refused("Код · Width", "refresh_form", formPath=form, revision=state["revision"], stamp=state["stamp"])
        self.assertEqual(snapshot(self.main), self.before)
        self.bind("")
        offline = self.ok("get_form_layout_snapshot", formPath=form)
        self.assertFalse(offline["extensionForm"]["available"])
        self.assertIn("недоступна", offline["extensionForm"]["reason"])
        self.refused("нет связанной", "refresh_form", formPath=form, revision=offline["revision"], stamp=offline["stamp"])

    def test_open_borrowed_form_follows_the_original(self):
        path = "Catalogs/Товары/Forms/Карточка.xml"
        self.borrow(fqn="Catalog.Товары.Form.Карточка")
        with self.page() as page:
            page.evaluate("async path => { await show(await resolveFileNode(path), 'form'); }", f"@{self.target}/{path}")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.assertFalse(page.evaluate("active.doc.extensionForm.outdated"))
            state = check_form(partial(self.ok, project="Учёт"), "Catalog.Товары.Form.Карточка")
            self.ok("add_form_element", project="Учёт", formPath="Catalog.Товары.Form.Карточка", revision=state["revision"],
                    kind="LabelDecoration", name="Условия")
            page.wait_for_function("active.doc.extensionForm.outdated", timeout=8000)

    def test_long_field_handlers(self):
        form = "Catalog.Товары.Form.Карточка"
        self.borrow(fqn=form, mainAttribute="Form")
        state = check_form(self.ok, form)
        fields = ["Поле" * size + digit for size in (18, 15) for digit in "12"]
        for name in fields:
            self.ok("add_form_element", formPath=form, revision=state["revision"], dataPath="Объект.Артикул", name=name)
            state = check_form(self.ok, form)
        handlers = []
        for name in [fields[0], fields[1], fields[1], *fields[2:]]:
            ref = next(key for key, target in state["eventTargets"].items() if target["name"] == name)
            state = self.ok("bind_form_event", formPath=form, revision=state["revision"], moduleRevision=state["moduleRevision"],
                            elementRef=ref, event="OnChange", createHandler=True,
                            generation="serverNoContext" if name in fields[2:] else "client")
            handlers.append(state["eventTargets"][ref]["handlers"]["OnChange"])
        self.assertEqual(len(set(handlers)), 4)
        self.assertTrue(handlers[1].endswith("2") and handlers[4].endswith("2"))
        self.assertEqual(handlers[1], handlers[2])
        helpers = {name + "НаСервереБезКонтекста" for name in handlers[3:]}
        self.assertEqual({m["name"] for m in state["methods"]}, set(handlers) | helpers)
        self.assertEqual(max(len(m["name"]) for m in state["methods"]), 80)

    def test_own_handlers_and_paths_in_borrowed_form(self):
        form = "Catalog.Товары.Form.Карточка"
        self.borrow(fqn=form, mainAttribute="Form")
        state = check_form(self.ok, form)
        self.ok("add_form_element", formPath=form, revision=state["revision"], dataPath="Объект.Артикул", name="Свой")
        state = check_form(self.ok, form)
        state = self.ok("bind_form_event", formPath=form, revision=state["revision"], moduleRevision=state["moduleRevision"],
                        elementRef=state["children"][-1]["ref"], event="OnChange", createHandler=True)
        self.ok("bind_form_command", formPath=form, revision=state["revision"], moduleRevision=state["moduleRevision"],
                command="Расш_Команда", button="Расш_Кнопка", handler="Расш_Команда", createHandler=True)
        self.silent(form)
        path = "Catalogs/Товары/Forms/Карточка/Ext/Form.xml"
        write(self.extension, path, self.text(self.extension, path).replace("Объект.Артикул", "Объект.Утерян"))
        write(self.extension, path[:-4] + "/Module.bsl", method("Другой"))
        findings = self.ok("check_object", fqn=form)["findings"]
        self.assertCountEqual([item["code"] for item in findings], ["handler", "handler", "data-path"])
        self.assertEqual(snapshot(self.main), self.before)

    def test_form_project_collision(self):
        form = dict(projectName="Учёт", formPath="Catalog.Товары.Form.Карточка", revision="0")
        bind = dict(form, handler="Новый", moduleRevision="0")
        with patch.dict(self.ws.state["projects"][-1], label="Учёт"):
            answers = self.call(("add_form_fields", dict(form, fields=["Код"])),
                                ("add_form_element", dict(form, kind="LabelDecoration")),
                                ("bind_form_event", dict(bind, event="OnOpen")),
                                ("bind_form_command", dict(bind, command="Команда")),
                                ("form_element_properties", dict(form, refs=["0"], changes=[dict(name="Enabled", value=False)])),
                                ("remove_form_elements", dict(form, refs=["0"])),
                                ("move_form_element", dict(form, element="Код", target="Артикул", position="after")),
                                ("refresh_form", dict(form, stamp="0")))
        for reply in answers:
            self.assertIn(f"конфигурация (id=main), расширение (id={self.target})", reply["error"])
        self.assertEqual(snapshot(self.main), self.before)

    def test_catalog_with_references_form_and_predefined_item(self):
        """An agent of a user broke such an extension when it copied the catalog by editing XML."""
        for member in ("", ".Attribute.Артикул", ".Attribute.Вид", ".Attribute.Статус", ".TabularSection.Цены",
                       ".TabularSection.Цены.Attribute.Цена", ".Form.Карточка"):
            self.borrow(fqn="Catalog.Товары" + member)
        borrowed = {"Catalog.Товары", "Catalog.Виды", "Enum.Статусы"}
        self.assertEqual({row["fqn"] for row in self.ok("get_metadata_objects")["objects"]}, borrowed)
        # The predefined items stay in the configuration.
        self.assertFalse((self.extension / "Catalogs/Товары/Ext/Predefined.xml").exists())
        self.silent(*sorted(borrowed), "Catalog.Товары.Form.Карточка")

    def test_intercept_method(self):
        reply = self.borrow(modulePath=MODULE)
        self.assertEqual((reply["modulePath"], reply["namePrefix"]), (MODULE, "Расш_"))
        self.original("CommonModules/Расчёты.xml")
        module = dict(modulePath=MODULE)
        revision = self.ok("read_module_source", **module)["revision"]
        source = '&После("Пересчитать")\nПроцедура Расш_Пересчитать()\nКонецПроцедуры'
        self.ok("edit_module_method", **module, revision=revision, action="add", name="Расш_Пересчитать", source=source)
        self.assertIn(source, self.text(self.extension, MODULE))
        # The code is kept when the module is added again.
        self.assertFalse(self.ok("borrow_metadata", **module)["created"])
        self.assertIn(source, self.text(self.extension, MODULE))
        self.silent("CommonModule.Расчёты")

    def test_command_comes_with_its_module(self):
        self.refused("вместе с её модулем", "borrow_metadata", fqn="Catalog.Товары.Command.Печать")
        self.borrow(modulePath=COMMAND)
        self.silent("Catalog.Товары")

    def test_refusals(self):
        self.refused("не расширение", "borrow_metadata", "Учёт", fqn="Catalog.Товары")
        self.refused("Укажите fqn или modulePath", "borrow_metadata")
        self.refused("Укажите fqn или modulePath", "borrow_metadata", fqn="Catalog.Товары", modulePath=MODULE)
        self.refused('В конфигурации "Учёт" нет Catalog.Нет', "borrow_metadata", fqn="Catalog.Нет")
        self.refused("через borrow_metadata", "get_metadata_details", objectFqns=["Catalog.Товары"])
        self.refused("через borrow_metadata", "create_metadata", fqn="Catalog.Товары.Attribute.Вес")
        self.borrow(fqn="Catalog.Товары.Attribute.Артикул")
        attribute = "Catalog.Товары.Attribute.Артикул"
        self.refused("есть в основной конфигурации", "create_metadata", fqn="Catalog.Товары.Attribute.Вид")
        self.refused("Тип заимствованного", "modify_metadata", fqn=attribute,
                     properties=[dict(name="type", value="String(5)")])
        self.refused("Объект заимствован", "modify_metadata", fqn="Catalog.Товары",
                     properties=[dict(name="Hierarchical", value=True)])
        # An own object of the extension has the name of a later object of the configuration.
        self.ok("create_metadata", fqn="Catalog.Склады")
        self.assertNotIn("error", self.ask("create_metadata", "Учёт", fqn="Catalog.Расш_Склады"))
        self.refused("другой объект с именем", "borrow_metadata", fqn="Catalog.Расш_Склады")

    def test_other_projects(self):
        root = self.folder / "Обработки"
        write(root, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        self.attach("external", root / "Обмен.xml", owner="main")
        self.refused("TemplateType=SpreadsheetDocument", "create_metadata", "Обмен", fqn="ExternalDataProcessor.Обмен.Template.Данные")
        self.refused("не расширение", "borrow_metadata", "Обмен", fqn="Catalog.Товары")
        alone = self.folder / "Отдельное"
        configuration(alone, "Отдельное", PURPOSE)
        self.attach("extension", alone)
        self.refused("не связано", "borrow_metadata", "Отдельное", fqn="Catalog.Товары")
        # Without a prefix the name stays as it is.
        self.assertEqual(self.ask("create_metadata", "Отдельное", fqn="Catalog.Свой")["fqn"], "Catalog.Свой")

    def test_removal(self):
        self.ok("create_metadata", fqn="Catalog.Склады")
        self.borrow(fqn="Catalog.Товары")
        attribute = "Catalog.Товары.Attribute.Расш_Склад"
        self.ok("create_metadata", fqn=attribute, properties=[dict(name="type", value="CatalogRef.Расш_Склады")])
        fqn = dict(fqn="Catalog.Расш_Склады")
        report = self.ok("review_object_removal", **fqn)
        self.assertEqual(report["origin"], "own")
        self.assertIn((CATALOG, "Расш_Склад"), [(row["path"], row.get("attribute")) for row in report["results"]])
        proof = dict(revision=report["revision"], reviewToken=report["reviewToken"])
        self.assertEqual(self.ask("remove_metadata_object", **fqn, **proof)["refused"], ["confirmed"])
        self.refused("проверьте использование", "remove_metadata_object", **fqn, revision=report["revision"],
                     reviewToken="x", confirmed=True)
        release = self.ws.release_indexer

        def reopen(dump):
            release(dump)
            self.ws.language(dump).state = "starting"

        with patch.object(self.ws, "release_indexer", reopen):
            self.assertEqual(self.ok("remove_metadata_object", **fqn, **proof, confirmed=True)["removed"], fqn["fqn"])
        self.assertTrue(self.ws.languages[self.ws.dumps[self.target]].problems.metadata.dirty)
        self.assertFalse((self.extension / "Catalogs/Расш_Склады.xml").exists())

        report = self.ok("review_attribute_removal", fqn=attribute)
        self.assertEqual(report["origin"], "own")
        self.ok("remove_object_attribute", fqn=attribute, revision=report["revision"],
                reviewToken=report["reviewToken"], confirmed=True)
        # The original of a borrowed object stays.
        report = self.ok("review_object_removal", fqn="Catalog.Товары")
        self.assertEqual(report["origin"], "borrowed")
        self.ok("remove_metadata_object", fqn="Catalog.Товары", revision=report["revision"],
                reviewToken=report["reviewToken"], confirmed=True)
        self.assertEqual(self.ok("get_metadata_objects")["objects"], [])
        self.assertEqual(snapshot(self.main), self.before)

    def test_stale_review(self):
        """The token is genuine and the object is the same, but another file has got a new usage."""
        attribute = "Catalog.Расш_Склады.Attribute.Адрес"
        self.ok("apply_metadata_changes", operations=[
            created("Catalog.Склады"), created("Catalog.Склады.Attribute.Адрес", "String(100)"), created("Catalog.Зоны")])
        for kind, tool, fqn, change in (
                ("object", "remove_metadata_object", "Catalog.Расш_Склады", lambda: self.ok(
                    "create_metadata", fqn="Catalog.Расш_Зоны.Attribute.Склад",
                    properties=[dict(name="type", value="CatalogRef.Расш_Склады")])),
                ("attribute", "remove_object_attribute", attribute, lambda: write(
                    self.extension, "Catalogs/Расш_Зоны/Ext/ObjectModule.bsl", method("Проба", "Х = Склад.Адрес;\n")))):
            with self.subTest(kind):
                report = self.ok(f"review_{kind}_removal", fqn=fqn)
                proof = dict(fqn=fqn, revision=report["revision"], reviewToken=report["reviewToken"], confirmed=True)
                change()
                self.refused("Места использования изменились", tool, **proof)

    def test_projects_of_one_name(self):
        self.ok("create_metadata", fqn="Catalog.Склады")
        with patch.dict(self.ws.state["projects"][-1], label="Учёт"):
            row = dict(fqn="Catalog.Виды", revision="0", reviewToken="x", confirmed=True)
            for tool, args in (("create_metadata", dict(fqn="Catalog.Новый")), ("modify_metadata", dict(fqn="Catalog.Виды")),
                               ("apply_metadata_changes", dict(operations=[created("Catalog.Новый")])),
                               ("remove_metadata_object", row),
                               ("remove_object_attribute", dict(row, fqn="Catalog.Товары.Attribute.Артикул")),
                               ("borrow_metadata", dict(fqn="Catalog.Виды"))):
                with self.subTest(tool):
                    self.refused(f"конфигурация (id=main), расширение (id={self.target})", tool, "Учёт", **args)
            # Reading still prefers the main configuration.
            self.assertNotIn("origin", self.ask("get_metadata_objects", "Учёт")["objects"][0])
        self.assertEqual(snapshot(self.main), self.before)

    def test_folder_of_another_kind(self):
        self.ok("create_metadata", fqn="Catalog.Склады")
        file = self.extension / "Configuration.xml"
        text = file.read_text("utf-8-sig")
        write(self.extension, "Configuration.xml", text.replace(PURPOSE, ""))
        fqn = dict(fqn="Catalog.Расш_Склады")
        for tool, args in (("create_metadata", dict(fqn="Catalog.Новый")),
                           ("modify_metadata", dict(fqn, properties=[dict(name="Comment", value="Проба")])),
                           ("remove_metadata_object", dict(fqn, revision="0", reviewToken="x", confirmed=True))):
            with self.subTest(tool):
                self.refused("подключён как расширение, а в его папке конфигурация", tool, **args)
        write(self.extension, "Configuration.xml", text)
        self.ok("create_metadata", fqn="Catalog.Новый")
        main = (self.main / "Configuration.xml").read_text("utf-8-sig")
        write(self.main, "Configuration.xml", main.replace("<Properties>", "<Properties>" + PURPOSE, 1))
        self.refused("подключён как конфигурация, а в его папке расширение", "create_metadata", "Учёт", fqn="Catalog.Новый")

    def test_removal_keeps_another_project(self):
        self.ok("create_metadata", fqn="Catalog.Склады")
        nested = self.extension / "Catalogs/Расш_Склады/Вложенное"
        configuration(nested, "Вложенное", PURPOSE)
        self.attach("extension", nested)
        fqn = dict(fqn="Catalog.Расш_Склады")
        self.refused("находится другой проект", "review_object_removal", **fqn)
        # The project was connected after the review.
        with patch.object(projects.Workspace, "nested", return_value=set()):
            report = self.ok("review_object_removal", **fqn)
        self.refused("находится другой проект", "remove_metadata_object", **fqn, revision=report["revision"],
                     reviewToken=report["reviewToken"], confirmed=True)

    def test_next_step_for_locked_object(self):
        support(self.main, CATALOG, 0)
        before = snapshot(self.main)
        fqn = "Catalog.Товары.Attribute.Артикул"
        operation = created("Catalog.Товары.Attribute.Длина", "Number(5)")
        self.refused("Выберите", "apply_metadata_changes", "Учёт", operations=[operation])
        self.refused("Выберите", "modify_metadata", "Учёт", fqn=fqn, properties=[dict(name="Comment", value="1")])
        self.refused("Выберите", "review_attribute_rename", "Учёт", fqn=fqn, newName="КодТовара")
        self.refused("review_attribute_rename", "rename_object_attribute", "Учёт", fqn=fqn, newName="КодТовара",
                     reviewToken="old", revision="old", confirmed=True)
        self.assertEqual(snapshot(self.main), before)

    def test_support_rules_of_new_files(self):
        self.borrow(fqn="CommonModule.Расчёты")
        owner = "CommonModules/Расчёты.xml"
        self.assertFalse((self.extension / MODULE).exists())
        support(self.extension, owner, 0)
        self.refused("правилами поддержки", "borrow_metadata", modulePath=MODULE)
        support(self.extension, owner, 1)
        self.assertEqual(self.borrow(modulePath=MODULE)["files"], [MODULE])

    def test_support_rules_of_form_pictures(self):
        descriptor_path = "Catalogs/Товары/Forms/Карточка.xml"
        body = "Catalogs/Товары/Forms/Карточка/Ext/Form.xml"
        image = "Catalogs/Товары/Forms/Карточка/Ext/Form/Items/Рисунок/Picture.png"
        text = (self.main / body).read_text("utf-8-sig")
        button = ('<Button name="Рисунок" id="900"><Picture><xr:Abs xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">Picture.png'
                  '</xr:Abs></Picture></Button>')
        self.assertIn("<ChildItems>", text)
        header = image.replace("Рисунок/Picture", "Поле/HeaderPicture")
        field = ('<InputField name="Поле" id="901"><HeaderPicture>'
                 '<xr:Abs xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">HeaderPicture.png</xr:Abs>'
                 '<xr:LoadTransparent xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">false</xr:LoadTransparent>'
                 '</HeaderPicture></InputField>')
        write(self.main, body, text.replace("<ChildItems>", "<ChildItems>" + button + field, 1))
        write(self.main, header, "header")
        write(self.main, image, "png")
        form = dict(fqn="Catalog.Товары.Form.Карточка")
        self.assertIn(image, self.borrow(**form)["files"])
        self.assertEqual((self.extension / header).read_bytes(), (self.main / header).read_bytes())
        (self.extension / image).rename(self.folder / "Picture.png")
        support(self.extension, descriptor_path, 0)
        self.refused("правилами поддержки", "borrow_metadata", **form)
        support(self.extension, descriptor_path, 1)
        self.assertEqual(self.borrow(**form)["files"], [image])

    def test_source_changes_before_borrowing(self):
        """Two sections with an attribute of the same name exchange their places."""
        section = "Catalog.Товары.TabularSection.Скидки"
        self.assertNotIn("error", self.ask("apply_metadata_changes", "Учёт", operations=[
            created(section), created(section + ".Attribute.Цена", "Number(15,2)")]))
        borrow = projects.borrow

        def exchanged(*args):
            text = (self.main / CATALOG).read_text("utf-8-sig")
            write(self.main, CATALOG, text.replace("Цены", "\0").replace("Скидки", "Цены").replace("\0", "Скидки"))
            return borrow(*args)

        fqn = "Catalog.Товары.TabularSection.Цены.Attribute.Цена"
        with patch.object(projects, "borrow", exchanged):
            self.refused("Состав метаданных изменился", "borrow_metadata", fqn=fqn)
        self.borrow(fqn=fqn)
        sections = xml(self.extension / CATALOG)[0].findall("ChildObjects/TabularSection/Properties/Name")
        self.assertEqual([item.text for item in sections], ["Цены"])

    def test_members_need_the_original(self):
        self.ok("create_metadata", fqn="Catalog.Склады")
        self.borrow(fqn="Catalog.Товары")
        self.assertNotIn("error", self.ask("create_metadata", "Учёт", fqn="Catalog.Товары.Template.Ценник"))
        before = snapshot(self.extension)
        for member in ("Form.Карточка", "Template.Ценник", "Command.Печать"):
            address = "Catalog.Товары." + member
            message = self.ask("create_metadata", fqn=address)["error"]
            self.assertIn("есть в основной конфигурации", message)
            missing = self.ask("get_metadata_details", objectFqns=[address])["error"]
            for text in (message, missing):
                self.assertEqual("borrow_metadata" in text, member.startswith("Form."))
            self.assertEqual(snapshot(self.extension), before)
        other = self.folder / "Другая"
        configuration(other, "Другая")
        owner = self.attach("configuration", other)
        self.assertNotIn("error", self.ask("create_metadata", "Другая", fqn="Catalog.Товары"))
        weight = dict(properties=[dict(name="type", value="Number(10,3)")])
        for binding, reason in (("", "нет доступной основной конфигурации"), (owner, "Не подтверждена связь с оригиналом")):
            with self.subTest(reason):
                self.bind(binding)
                self.refused(reason, "create_metadata", fqn="Catalog.Товары.Attribute.Артикул", **weight)
                self.refused("оригинал не проверен", "create_metadata", fqn="Catalog.Товары.Form.Новая")
                self.ok("create_metadata", fqn="Catalog.Расш_Склады.Attribute.Вес" + str(len(binding)), **weight)
        self.bind("main")
        self.ok("create_metadata", fqn="Catalog.Товары.Attribute.Расш_Вес", **weight)

    def test_missing_and_locked_attribute(self):
        field = "Catalog.Товары.Attribute.Артикул"
        self.bind("")
        self.assertNotIn("borrow_metadata", self.ask("get_metadata_details", objectFqns=[field])["error"])
        support(self.main, CATALOG, 0)
        self.assertIn("поддержки", self.ask("review_attribute_removal", "Учёт", fqn=field)["error"])

    def test_references_without_the_prefix(self):
        done = self.ok("apply_metadata_changes", operations=[
            created("Catalog.Склады"), created("Catalog.Склады.Attribute.Основной", "CatalogRef.Склады"),
            created("AccumulationRegister.Остатки"), created("Document.Приход"),
            dict(action="modify", fqn="Document.Приход",
                 properties=[dict(name="RegisterRecords", value=["AccumulationRegister.Остатки"]),
                             dict(name="Comment", value="Catalog.Склады")])])["completed"]
        self.assertEqual(done[1]["fqn"], "Catalog.Расш_Склады.Attribute.Основной")
        field = xml(self.extension / "Catalogs/Расш_Склады.xml")[0].find("ChildObjects/Attribute")
        self.assertEqual(field.findtext("Properties/Type/Type"), "cfg:CatalogRef.Расш_Склады")
        document = xml(self.extension / "Documents/Расш_Приход.xml")[0].find("Properties")
        self.assertEqual(document.findtext("RegisterRecords/Item"), "AccumulationRegister.Расш_Остатки")
        self.assertEqual(document.findtext("Comment"), "Catalog.Склады")

    def test_ambiguous_name_without_the_prefix(self):
        # The first name is only in the configuration, the second one is in the extension too.
        self.borrow(fqn="Catalog.Товары")
        for name in ("Виды", "Товары"):
            own = f"Catalog.Расш_{name}"
            for last in (created(own + ".Attribute.Проба", "CatalogRef." + name), created(f"Catalog.{name}.Attribute.Проба")):
                with self.subTest(last):
                    self.refused(f"Имя Catalog.{name} неоднозначно", "apply_metadata_changes",
                                 operations=[created("Catalog." + name), last])
        # The full name is enough, and an operation before the creation means the present object.
        self.ok("apply_metadata_changes", operations=[
            created("Catalog.Товары.Attribute.Расш_Вес", "Number(10,3)"), created("Catalog.Товары"),
            created("Catalog.Расш_Товары.Attribute.Аналог", "CatalogRef.Расш_Товары")])
        self.assertIsNone(xml(self.extension / "Catalogs/Расш_Товары.xml")[0].find("Properties/ObjectBelonging"))

    def test_unreadable_descriptor(self):
        self.borrow(fqn="Catalog.Товары.Form.Карточка")
        write(self.extension, "Catalogs/Товары/Forms/Карточка.xml", "<MetaDataObject")
        catalog, = self.ok("get_metadata_details", objectFqns=["Catalog.Товары"])["objects"]
        self.assertIn(dict(kind="Form", name="Карточка", origin="unknown"), catalog["children"])
        write(self.extension, CATALOG, "<MetaDataObject")
        origins = {row["fqn"]: row["origin"] for row in self.ok("get_metadata_objects")["objects"]}
        self.assertEqual(origins["Catalog.Товары"], "unknown")


if __name__ == "__main__":
    unittest.main()
