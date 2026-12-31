"""Choice table defaults, owner references and the metadata adapter."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_mcp_modules import McpArea, PURPOSE
from check_forms import descriptor, write
from form_elements import paths, place, project
import choice_forms
from dynamic_list import table_fields
from managed_forms import build, wizard_fields
from metadata import Dump, object_path, xml
from properties import inspect_xml


def owner(kind, properties="", children=""):
    return xml(descriptor(kind, "Проба", children, properties).encode())[0]


def choice(obj, names, purpose="CHOICE"):
    return xml(build(dict(kind="Form", formType=purpose, formFields=names), obj, "2.20", ("Источник", "Проба")))


class ChoiceForms(unittest.TestCase):
    def test_list_user_settings_like_designer(self):
        obj = owner("Catalog")
        for purpose in ("LIST", "CHOICE"):
            with self.subTest(purpose=purpose):
                form = choice(obj, wizard_fields(obj, None)[purpose], purpose)
                settings = form.find(".//Settings/ListSettings")
                self.assertEqual([n.tag for n in settings], [
                    "filter", "order", "conditionalAppearance", "itemsViewMode", "itemsUserSettingID"])
                for section, uid in (("filter", "dfcece9d-5077-440b-b6b3-45a5cb4538eb"),
                                     ("order", "88619765-ccb3-46c6-ac52-38e9c992ebd4"),
                                     ("conditionalAppearance", "b75fecce-942b-4aed-abc9-e6a02e460fb3")):
                    self.assertEqual([(n.tag, n.text) for n in settings.find(section)],
                                     [("viewMode", "Normal"), ("userSettingID", uid)])
                self.assertEqual(settings.findtext("itemsViewMode"), "Normal")
                self.assertEqual(settings.findtext("itemsUserSettingID"), "911b6018-f537-43e8-a417-da56b22f9aec")

    def test_designer_defaults(self):
        for kind, keys in {
            "Catalog": "Code Description", "Enum": "Ref", "Document": "Date Number",
            "ChartOfAccounts": "Code Description", "ChartOfCharacteristicTypes": "Code Description",
            "ChartOfCalculationTypes": "Code Description", "ExchangePlan": "Code Description",
            "Task": "Number Description Date Executed BusinessProcess RoutePoint",
            "BusinessProcess": "Number Date Completed HeadTask Started",
        }.items():
            with self.subTest(kind=kind):
                obj = owner(kind)
                form = choice(obj, wizard_fields(obj, None)["CHOICE"])
                self.assertEqual(form.findtext("WindowOpeningMode"), "LockOwnerWindow")
                table, = form.findall("ChildItems/Table")
                self.assertEqual(table.findtext("UserSettingsGroup"), form.find("ChildItems/UsualGroup").get("name"))
                self.assertEqual(table.findtext("ChoiceMode"), "true")
                self.assertEqual(table.findtext("CommandBarLocation"), "None")
                self.assertEqual(table.findtext("AutoCommandBar/Autofill"), "false")
                self.assertEqual(table.findtext("ChoiceFoldersAndItems"), "Items")
                self.assertEqual(table.findtext("RowPictureDataPath"), ("~" if kind == "Enum" else "") + "Список.DefaultPicture")
                self.assertIsNone(table.find("Title"))
                self.assertEqual([c.findtext("DataPath") for c in table.find("ChildItems")],
                                 ["Список." + key for key in keys.split()])

    def test_group_tree(self):
        for kind in ("Catalog", "ChartOfCharacteristicTypes"):
            obj = owner(kind, "<Hierarchical>true</Hierarchical><CodeLength>0</CodeLength>")
            columns = wizard_fields(obj, None)
            self.assertEqual(columns["FOLDER_CHOICE"], ["Наименование"])
            self.assertIsNone(choice(obj, columns["CHOICE"]).find("ChildItems/Table/Representation"))
            form = choice(obj, columns["FOLDER_CHOICE"], "FOLDER_CHOICE")
            table = form.find("ChildItems/Table")
            self.assertEqual(table.findtext("Representation"), "Tree")
            self.assertEqual(table.findtext("ChoiceMode"), "true")
            self.assertEqual(table.findtext("ChoiceFoldersAndItems"), "Folders")
            self.assertEqual(table.findtext("AllowRootChoice"), "true")
            self.assertEqual(table.findtext("CommandSet/ExcludedCommand"), "Create")
            self.assertEqual(form.findtext(".//ListSettings/filter/item/left"), "IsFolder")
            self.assertEqual(form.findtext(".//ListSettings/filter/item/right"), "true")

    def test_group_choice_needs_groups(self):
        obj = owner("Catalog", "<Hierarchical>true</Hierarchical><HierarchyType>HierarchyOfItems</HierarchyType>")
        self.assertNotIn("FOLDER_CHOICE", wizard_fields(obj, None))
        with self.assertRaises(ValueError):
            choice(obj, ["Наименование"], "FOLDER_CHOICE")

    def test_chart_of_accounts_flags(self):
        flags = "".join(f"<{tag}><Properties><Name>{name}</Name></Properties></{tag}>" for tag, name in (
            ("AccountingFlag", "Валютный"), ("ExtDimensionAccountingFlag", "Суммовой")))
        obj = owner("ChartOfAccounts", "", flags)
        for purpose in ("LIST", "CHOICE"):
            columns = wizard_fields(obj, None)[purpose]
            self.assertEqual(columns, ["Код", "Наименование"])
            form = choice(obj, [*columns, "Валютный"], purpose)
            table = form.find("ChildItems/Table")
            self.assertEqual(table.findtext("ChoiceMode") == "true", purpose == "CHOICE")
            self.assertEqual([c.findtext("DataPath") for c in table.find("ChildItems")],
                             ["Список.Code", "Список.Description", "Список.Валютный"])
        self.assertEqual(choice_forms.optional_fields(obj), [
            "Ссылка", "Предопределенный", "ИмяПредопределенныхДанных", "Родитель",
            "ПометкаУдаления", "Вид", "Забалансовый", "Валютный"])
        self.assertNotIn("Суммовой", table_fields(obj))

    def test_external_table(self):
        obj = owner("Table", "<TableDataType>ObjectData</TableDataType>",
                    "<Field><Properties><Name>Марка</Name></Properties></Field>")
        columns = wizard_fields(obj, None)["CHOICE"]
        self.assertEqual(choice_forms.optional_fields(obj), ["Ссылка"])
        form = choice(obj, [*columns, "Ссылка"])
        self.assertEqual(form.findtext(".//MainTable"), "ExternalDataSource.Источник.Table.Проба")
        self.assertEqual([c.findtext("DataPath") for c in form.findall(".//LabelField")], ["Список.Марка", "Список.Ref"])

    def test_document_number_disabled(self):
        obj = owner("Document", "<NumberLength>0</NumberLength>")
        self.assertEqual(wizard_fields(obj, None)["CHOICE"], ["Дата"])
        with self.assertRaises(ValueError):
            choice(obj, ["Номер"])


class ReplaceTable(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        write(self.root, "Configuration.xml", descriptor("Configuration", "Склад"))
        self.dump = Dump(self.root)

    def replace(self, kind, slots="", purpose="CHOICE", props="", children="", multiple=False, version="2.20"):
        base = "ExternalDataSources/Источник/Tables/Проба" if kind == "Table" else object_path(kind, "Проба")[:-4]
        ref = "ExternalDataSource.Источник.Table.Проба" if kind == "Table" else kind + ".Проба"
        rel = base + "/Forms/Подбор/Ext/Form.xml"
        props += "".join(f"<{slot}>{ref}.Form.Подбор</{slot}>" for slot in slots.split())
        write(self.root, base + ".xml", descriptor(kind, "Проба", children, props))
        obj = owner(kind, props, children)
        raw = build(dict(kind="Form", formType=purpose, formFields=wizard_fields(obj, None)[purpose]),
                    obj, version, ("Источник", "Проба"))
        ref = next(n["id"] for n in inspect_xml(raw)["nodes"] if n["kind"] == "Table")
        steps = [dict(removed=[ref], element=dict(dataPath="Список"))]
        if multiple:
            steps = [dict(removed=[ref], element=dict(kind="UsualGroup", name="Группа")),
                     dict(element=dict(dataPaths=["Список"], parent="Группа")),
                     dict(element=dict(dataPath="Список"))]
        result, _, _ = project(self.dump, rel, raw, dict(formSteps=steps), None, self.dump.support, 1)
        return xml(result)

    def test_unassigned_choice_by_xml_version(self):
        for version, mode in (("2.20", "LockOwnerWindow"), ("2.21", "LockOwner")):
            for purpose, items in (("CHOICE", "Items"), ("FOLDER_CHOICE", "Folders")):
                with self.subTest(version=version, purpose=purpose):
                    form = self.replace("Catalog", purpose=purpose, version=version,
                                        props="<Hierarchical>true</Hierarchical>")
                    self.assertEqual(form.findtext("WindowOpeningMode"), mode)
                    table, = form.findall("ChildItems/Table")
                    self.assertEqual(table.findtext("ChoiceMode"), "true")
                    self.assertEqual(table.findtext("ChoiceFoldersAndItems"), items)

    def test_designer_drop_with_choice_enabled(self):
        for kind, keys in {
            "Catalog": "Description Code", "Enum": "Ref", "Document": "Date Number",
            "ChartOfAccounts": "Code Description Type OffBalance",
            "ChartOfCharacteristicTypes": "Code Description ValueType",
            "ChartOfCalculationTypes": "Code Description", "ExchangePlan": "Code Description ExchangeDate",
            "Task": "Date Number Description Executed BusinessProcess RoutePoint",
            "BusinessProcess": "Date Number Started Completed HeadTask", "Table": "Марка",
        }.items():
            with self.subTest(kind=kind):
                opts = dict(props="<TableDataType>ObjectData</TableDataType>",
                            children="<Field><Properties><Name>Марка</Name></Properties></Field>") if kind == "Table" else {}
                form = self.replace(kind, "DefaultChoiceForm", **opts)
                table, = form.findall("ChildItems/Table")
                self.assertEqual(table.findtext("ChoiceMode"), "true")
                self.assertEqual(table.findtext("ShowCommandBar"), "auto")
                self.assertIsNone(table.find("AutoCommandBar/Autofill"))
                self.assertEqual(table.findtext("UseAlternationRowColorBWA"), "true")
                self.assertEqual(table.findtext("RowPictureDataPath"), ("~" if kind == "Enum" else "") + "Список.DefaultPicture")
                self.assertIsNone(table.find(".//Title"))
                self.assertEqual([c.findtext("DataPath") for c in table.find("ChildItems")],
                                 ["Список." + key for key in keys.split()])
                for i, column in enumerate(table.find("ChildItems")):
                    self.assertEqual(column.get("id"), str(24 + 4 * i))
                    self.assertEqual(column.findtext("EditMode"), "EnterOnInput")
                    self.assertEqual(column.findtext("AutoEditMode"), "true")
                if kind == "Task":
                    self.assertEqual(table.find("ChildItems")[4].get("name"), "БизнесПроцесс")
                if kind == "BusinessProcess":
                    self.assertEqual(table.find("ChildItems")[-1].get("name"), "ВедущаяЗадача")

    def test_draft_and_second_table(self):
        for purpose, slots, expected in (
            ("CHOICE", "", "Items"), ("FOLDER_CHOICE", "", "Folders"),
            ("FOLDER_CHOICE", "DefaultFolderChoiceForm", "Folders"),
            ("CHOICE", "DefaultChoiceForm DefaultFolderChoiceForm", "Items"),
            ("LIST", "", None), ("LIST", "DefaultListForm DefaultChoiceForm", None),
            ("CHOICE", "DefaultListForm DefaultChoiceForm", None),
            ("FOLDER_CHOICE", "DefaultListForm DefaultFolderChoiceForm", None),
        ):
            with self.subTest(purpose=purpose, slots=slots):
                form = self.replace("Catalog", slots, purpose, "<Hierarchical>true</Hierarchical>", multiple=True)
                first, second = form.iter("Table")
                self.assertEqual(first.findtext("ChoiceMode") == "true", bool(expected))
                self.assertEqual(first.findtext("ChoiceFoldersAndItems"), expected)
                self.assertIsNone(second.find("ChoiceMode"))
                if "DefaultListForm" in slots:
                    self.assertEqual(first.findtext("ShowCommandBar"), "auto")
                    self.assertEqual([c.get("name") for c in first.find("ChildItems")], ["Наименование", "Код"])
                if expected == "Folders":
                    self.assertEqual(first.findtext("Representation"), "Tree")
                    self.assertEqual(first.findtext("AllowRootChoice"), "true")
                    self.assertEqual(form.findtext(".//ListSettings/filter/item/left"), "IsFolder")


class ChoiceAdapter(McpArea):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "Склад"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Склад", "<Enum>Цвета</Enum><Catalog>Товары</Catalog>"))
        write(self.root, "Enums/Цвета.xml", descriptor("Enum", "Цвета"))
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", "", "<Hierarchical>true</Hierarchical>"))
        self.attach("configuration", self.root)

    def test_choice_guide(self):
        guide, = self.call(("get_tool_guide", dict(toolName="create_metadata")))
        description = guide["schema"]["properties"]["formFields"]["description"]
        for phrase in ("CHOICE", "FOLDER_CHOICE", "Без formFields"):
            self.assertIn(phrase, description)

    def test_account_list_with_flag(self):
        for fqn in ("ChartOfAccounts.Счета", "ChartOfAccounts.Счета.AccountingFlag.Валютный"):
            self.assertNotIn("error", self.ask("create_metadata", "Склад", fqn=fqn))
        result = self.ask("create_metadata", "Склад", fqn="ChartOfAccounts.Счета.Form.Список",
                          formType="LIST", formFields=["Код", "Валютный"])
        self.assertNotIn("error", result)
        table = xml(self.root / "ChartsOfAccounts/Счета/Forms/Список/Ext/Form.xml").find("ChildItems/Table")
        self.assertEqual([c.findtext("DataPath") for c in table.find("ChildItems")],
                         ["Список.Code", "Список.Валютный"])

    def test_enum_and_folder(self):
        for fqn, purpose, column, path, slot in (
            ("Enum.Цвета", "CHOICE", "Ссылка", "Enums/Цвета", "DefaultChoiceForm"),
            ("Catalog.Товары", "FOLDER_CHOICE", "Наименование", "Catalogs/Товары", "DefaultFolderChoiceForm"),
        ):
            with self.subTest(fqn=fqn):
                address = fqn + ".Form.Подбор"
                result = self.ask("create_metadata", "Склад", fqn=address, formType=purpose,
                                  formFields=[column], setAsDefault=True)
                self.assertNotIn("error", result)
                self.assertEqual(xml(self.root / (path + ".xml"))[0].findtext("Properties/" + slot), address)
                form = xml(self.root / path / "Forms/Подбор/Ext/Form.xml")
                self.assertEqual(form.findtext("ChildItems/Table/ChoiceMode"), "true")

    def test_drag_in_saved_form(self):
        dump = Dump(self.root)
        path = "Catalogs/Товары/Forms/Подбор/Ext/Form.xml"
        result = self.ask("create_metadata", "Склад", fqn="Catalog.Товары.Form.Подбор", formType="CHOICE")
        self.assertNotIn("error", result)
        empty = (self.root / path).read_bytes()
        self.assertIsNone(xml(empty).find("ChildItems"))
        legacy = build(dict(kind="Form", formType="LIST"), owner("Catalog", ""), "2.20")
        legacy = legacy.replace("Catalog.Проба".encode(), "Catalog.Товары".encode())
        for raw, slots, expected in (
            (empty, "", "Items"), (legacy, "DefaultChoiceForm", "Items"),
            (legacy, "DefaultFolderChoiceForm", "Folders"), (legacy, "DefaultListForm", None),
            (legacy, "DefaultListForm DefaultChoiceForm", None),
            (legacy, "DefaultChoiceForm DefaultFolderChoiceForm", "Items"),
        ):
            with self.subTest(slots=slots):
                prop = "".join(f"<{slot}>Catalog.Товары.Form.Подбор</{slot}>" for slot in slots.split())
                write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", "<Form>Подбор</Form>", prop))
                available = paths(dump, path, raw)
                placed, _ = place(raw, dict(dataPath="Список"), available)
                table = xml(placed).find("ChildItems/Table")
                self.assertEqual(table.findtext("ChoiceMode") == "true", bool(expected))
                self.assertEqual(table.findtext("ChoiceFoldersAndItems"), expected)

    def test_replace_in_extension(self):
        root = self.folder / "Дополнение"
        write(root, "Configuration.xml", descriptor("Configuration", root.name, "<Catalog>ТД_Виды</Catalog>", PURPOSE))
        write(root, "Catalogs/ТД_Виды.xml", descriptor("Catalog", "ТД_Виды", "", "<Hierarchical>true</Hierarchical>"))
        self.attach("extension", root, owner="main")
        for purpose, expected in (("CHOICE", "Items"), ("FOLDER_CHOICE", "Folders"), ("LIST", None)):
            with self.subTest(purpose=purpose):
                form = "Catalog.ТД_Виды.Form." + purpose
                created = self.ask("create_metadata", fqn=form, formType=purpose, formFields=["Код"], setAsDefault=True)
                self.assertNotIn("error", created)
                state = self.ask("get_form_layout_snapshot", formPath=form)
                table, = [n for n in state["children"] if n["kind"] == "Table"]
                removed = self.ask("remove_form_elements", formPath=form, refs=[table["ref"]], revision=state["revision"])
                self.assertNotIn("error", removed)
                added = self.ask("add_form_element", formPath=form, dataPath="Список", revision=removed["revision"])
                self.assertNotIn("error", added)
                table = xml(root / f"Catalogs/ТД_Виды/Forms/{purpose}/Ext/Form.xml").find("ChildItems/Table")
                self.assertEqual(table.findtext("ChoiceMode") == "true", bool(expected))
                self.assertEqual(table.findtext("ChoiceFoldersAndItems"), expected)
                self.assertEqual([c.get("name") for c in table.find("ChildItems")], ["Наименование", "Код"])


if __name__ == "__main__":
    unittest.main()
