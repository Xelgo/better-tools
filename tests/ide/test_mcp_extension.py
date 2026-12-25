"""MCP creates objects in an extension and adds objects of the main configuration to it by the command of the IDE."""

import unittest

from test_mcp_modules import McpArea, PURPOSE, method
from check_forms import descriptor, write
from check_mcp_extension import FIELDS, predefine
from designer_xml import namespaces
from metadata import Dump, xml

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
        self.assertEqual(table["children"], [dict(kind="Attribute", name="Цена", origin="borrowed")])
        self.assertEqual({row["fqn"]: row["origin"] for row in self.ok("get_metadata_objects")["objects"]},
                         {"Catalog.Товары": "borrowed", "Catalog.Виды": "borrowed"})
        self.silent("Catalog.Товары", "Catalog.Виды")

    def test_borrow_form(self):
        self.borrow(fqn="Catalog.Товары.Form.Карточка")
        self.original("Catalogs/Товары/Forms/Карточка.xml")
        self.assertIsNotNone(xml(self.extension / "Catalogs/Товары/Forms/Карточка/Ext/Form.xml").find("BaseForm"))
        self.silent("Catalog.Товары", "Catalog.Товары.Form.Карточка")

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
        self.refused("внешних отчётов", "create_metadata", "Обмен", fqn="ExternalDataProcessor.Обмен.Attribute.Дата")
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
        self.assertEqual(self.ok("remove_metadata_object", **fqn, **proof, confirmed=True)["removed"], fqn["fqn"])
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


if __name__ == "__main__":
    unittest.main()
