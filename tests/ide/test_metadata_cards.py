"""Metadata cards and explicit role permissions on disposable Designer files."""

import os
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path[:0] = [str(Path(__file__).resolve().parents[1]),
                str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c")]
from check_forms import descriptor, write
from test_module_panel import Tree, expect
import app
import creation
from language import using
import metadata
from properties import inspect_xml, patch_xml
import predefined
import rights
import tree_properties


class Cards(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(folder / "profile")))
        self.root = folder / "src"
        self.root.mkdir()
        self.dump = metadata.Dump(self.root)

    def configuration(self, children):
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт", children))

    def test_role_lookup(self):
        self.configuration("<Role>Другие</Role><Role>НетФайла</Role><Role>Просмотр</Role>")
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        write(self.root, "Roles/Другие/Ext/Rights.xml", "<Rights/>")
        write(self.root, "Roles/Просмотр/Ext/Rights.xml",
              "<Rights><object><name>catalog.ТОВары</name><right><name>Read</name>"
              "<value>true</value></right></object></Rights>")
        lock = threading.Lock()
        scope = "@" + "a" * 32 + "/"
        workspace = SimpleNamespace(resolve=lambda path: (self.dump, path, scope))
        request = app.Handler.__new__(app.Handler)
        request.server = SimpleNamespace(workspace=workspace, writer=lock)
        request.local = lambda: True
        request.headers = {"X-Better-Tools-Language": "ru"}
        request.path = "/api/relations/Role?path=Catalogs/Товары.xml"
        replies = []
        request.reply = replies.append
        parsed = []
        original = metadata.xml

        def parse(source):
            if isinstance(source, bytes) or source.name == "Rights.xml":
                parsed.append(lock.locked())
            return original(source)

        with patch.object(metadata, "xml", parse):
            request.do_GET()
        self.assertEqual(parsed, [False])
        self.assertEqual(replies, [dict(missing=1, items=[
            dict(name="Просмотр", target=scope + "Roles/Просмотр.xml", detail="Read — да")])])

    def test_broken_role_reports_path(self):
        self.configuration("<Role>Просмотр</Role>")
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        path = "Roles/Просмотр/Ext/Rights.xml"
        for content in ("<Rights><object>", "<Rights><object></Rights>", "<Wrong/>",
                        "<Rights><object><name>Catalog.Товары</name>"):
            with self.subTest(content=content):
                write(self.root, path, content)
                with self.assertRaisesRegex(ValueError, path):
                    self.dump.relations("Catalogs/Товары.xml", "Role")
        with using("en"), self.assertRaisesRegex(ValueError, f"Could not read role rights in {path}"):
            self.dump.relations("Catalogs/Товары.xml", "Role")

    def test_encoded_role_name(self):
        self.configuration("<Role>Просмотр</Role>")
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        path = "Roles/Просмотр/Ext/Rights.xml"
        raw = "<Rights><object><name>Catalog.Товары</name></object></Rights>"
        write(self.root, path, raw.replace("Catalog", "&#67;atalog"))
        result = self.dump.relations("Catalogs/Товары.xml", "Role")
        self.assertEqual([r["name"] for r in result["items"]], ["Просмотр"])
        self.dump.path(path).write_bytes(raw.encode("utf-16"))
        self.assertEqual(self.dump.relations("Catalogs/Товары.xml", "Role"), result)

    def role(self, members):
        self.configuration("<Role>Новая</Role>" + members)
        write(self.root, "Roles/Новая.xml", descriptor("Role", "Новая"))
        return rights.Rights(self.dump, "Roles/Новая/Ext/Rights.xml")

    def test_nested_subsystem(self):
        role = self.role("<Subsystem>Учёт</Subsystem>")
        path = "Subsystems/Учёт.xml"
        write(self.root, path, descriptor("Subsystem", "Учёт",
              "<Subsystem>НетФайла</Subsystem><Subsystem>Сбой</Subsystem><Subsystem>Склад</Subsystem>"))
        write(self.root, "Subsystems/Учёт/Subsystems/Сбой.xml", "<MetaDataObject>")
        child = "Subsystems/Учёт/Subsystems/Склад"
        write(self.root, child + ".xml", descriptor("Subsystem", "Склад", "<Subsystem>Приёмка</Subsystem>"))
        write(self.root, child + "/Subsystems/Приёмка.xml", descriptor("Subsystem", "Приёмка"))
        key = "Subsystem.Учёт.Subsystem.Склад.Subsystem.Приёмка"
        self.assertIn(key, rights.fields(self.dump, path))
        role.patch({key + "/View": True})
        self.assertTrue(role.assigned[key]["View"])
        with self.assertRaises(ValueError):
            role.patch({key + ".Subsystem.Лишняя/View": True})

    def test_standard_attributes(self):
        role = self.role("<Catalog>Товары</Catalog><DocumentJournal>Сводный</DocumentJournal>")
        path = "Catalogs/Товары.xml"
        table = "<TabularSection><Properties><Name>Цены</Name></Properties></TabularSection>"
        write(self.root, path, descriptor("Catalog", "Товары", table, "<DescriptionLength>0</DescriptionLength>"))
        write(self.root, "DocumentJournals/Сводный.xml", descriptor("DocumentJournal", "Сводный"))
        keys = ["Catalog.Товары.StandardAttribute.Code", "Catalog.Товары.TabularSection.Цены.StandardAttribute.LineNumber",
                "DocumentJournal.Сводный.StandardAttribute.Date"]
        role.patch({key + "/View": True for key in keys})
        self.assertEqual(set(role.assigned), set(keys))
        self.assertNotIn("Catalog.Товары.StandardAttribute.Description", rights.fields(self.dump, path))
        attrs = '<StandardAttributes><StandardAttribute name="Ref"/></StandardAttributes>'
        write(self.root, path, descriptor("Catalog", "Товары", properties=attrs))
        self.assertEqual(rights.fields(self.dump, path), ["Catalog.Товары.StandardAttribute.Ref"])

    def test_one_folder_level(self):
        self.configuration("<Catalog>Товары</Catalog>")
        path = "Catalogs/Товары/Ext/Predefined.xml"
        settings = ("<Hierarchical>true</Hierarchical><LimitLevelCount>true</LimitLevelCount>"
                    "<LevelCount>1</LevelCount><HierarchyType>HierarchyFoldersAndItems</HierarchyType>")
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", properties=settings))
        folder = dict(id=str(uuid4()), name="Группа", code="1", description="Группа", folder=True, parent="")
        item = dict(id=str(uuid4()), name="Товар", code="2", description="Товар", folder=False, parent=folder["id"])
        model = predefined.Predefined(self.dump, path)
        model.patch([folder, item])
        model.patch([dict(folder, description="Одежда"), item])
        self.assertEqual(model.rows[0]["description"], "Одежда")
        self.assertEqual(model.rows[1]["parent"], folder["id"])
        with self.assertRaisesRegex(ValueError, "глубин"):
            predefined.Predefined(self.dump, path).patch([folder, dict(item, folder=True)])
        with self.assertRaisesRegex(ValueError, "Цикл"):
            predefined.Predefined(self.dump, path).patch([dict(folder, parent=folder["id"])])
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", properties=settings.replace(
            "HierarchyFoldersAndItems", "HierarchyOfItems")))
        with self.assertRaisesRegex(ValueError, "глубин"):
            predefined.Predefined(self.dump, path).patch([dict(folder, folder=False), item])

    def test_characteristic_line_endings(self):
        self.configuration("<Catalog>Товары</Catalog>")
        path = "Catalogs/Товары.xml"
        source = "Catalog.Товары"
        ref = source + ".StandardAttribute.Ref"
        row = dict(types=source, values=source, KeyField=ref, ObjectField=ref, TypeField=ref, ValueField=ref)
        for line in ("\n", "\r\n"):
            with self.subTest(line=line):
                raw = descriptor("Catalog", "Товары", properties=line + "<Characteristics/>")
                self.dump.path(path).parent.mkdir(exist_ok=True)
                self.dump.path(path).write_bytes(raw.encode("utf-8-sig"))
                prop = tree_properties.Property(self.dump, path, "Characteristics")
                result = prop.characteristics([row, row])
                self.assertGreater(result.count(line.encode()), 10)
                self.assertNotIn(b"\n", result.replace(line.encode(), b""))
                self.assertNotIn(b"\r", result.replace(line.encode(), b""))

    def test_object_lengths(self):
        for kind, key, limit in (
            ("Catalog", "CodeLength", 50), ("ChartOfCalculationTypes", "CodeLength", 40),
            ("ExchangePlan", "CodeLength", 634), ("ChartOfAccounts", "CodeLength", 628),
            ("Catalog", "DescriptionLength", 634), ("ChartOfAccounts", "DescriptionLength", 628),
            ("Task", "DescriptionLength", 633), ("ChartOfCalculationTypes", "DescriptionLength", 634),
            ("Document", "NumberLength", 50), ("Task", "NumberLength", 634),
            ("BusinessProcess", "NumberLength", 634), ("DocumentNumerator", "NumberLength", 4294967295),
        ):
            with self.subTest(kind=kind, key=key):
                raw = descriptor(kind, "Пример", properties=f"<{key}>9</{key}>").encode()
                ref = next(p["id"] for p in inspect_xml(raw)["nodes"][0]["props"] if p["key"] == key)
                result = patch_xml(raw, {ref: str(limit)})
                self.assertIn(f"<{key}>{limit}</{key}>".encode(), result)
                with self.assertRaises(ValueError):
                    patch_xml(raw, {ref: str(limit + 1)})

    def test_catalog_description_limit(self):
        for count, flat, tree in ((0, 634, 628), (1, 628, 623), (2, 627, 621)):
            with self.subTest(owners=count):
                refs = "".join(f"<xr:Item>Catalog.Владелец{i}</xr:Item>" for i in range(count))
                props = (f"<Owners>{refs}</Owners><Hierarchical>false</Hierarchical>"
                         "<DescriptionLength>25</DescriptionLength>")
                raw = descriptor("Catalog", "Пример", properties=props).encode()
                ids = {p["key"]: p["id"] for p in inspect_xml(raw)["nodes"][0]["props"]}
                size, hierarchy = ids["DescriptionLength"], ids["Hierarchical"]
                long_name = patch_xml(raw, {size: str(flat)})
                with self.assertRaisesRegex(ValueError, str(flat)):
                    patch_xml(raw, {size: str(flat + 1)})
                with self.assertRaisesRegex(ValueError, str(tree)):
                    patch_xml(long_name, {hierarchy: "true"})
                nested = patch_xml(long_name, {hierarchy: "true", size: str(tree)})
                with self.assertRaisesRegex(ValueError, str(tree)):
                    patch_xml(nested, {size: str(tree + 1)})
                self.assertEqual(patch_xml(nested, {hierarchy: "false", size: str(flat)}), long_name)

    def test_numeric_lengths_use_draft_type(self):
        for kind, key in (("Catalog", "Code"), ("Document", "Number"), ("DocumentNumerator", "Number")):
            props = f"<{key}Length>9</{key}Length><{key}Type>String</{key}Type>"
            raw = descriptor(kind, "Пример", properties=props).encode()
            ids = {p["key"]: p["id"] for p in inspect_xml(raw)["nodes"][0]["props"]}
            size, datatype = ids[key + "Length"], ids[key + "Type"]
            with self.assertRaises(ValueError):
                patch_xml(raw, {size: "39", datatype: "Number"})
            numeric = patch_xml(raw, {size: "38", datatype: "Number"})
            with self.assertRaises(ValueError):
                patch_xml(numeric, {size: "39"})
            self.assertIn(b">50<", patch_xml(numeric, {size: "50", datatype: "String"}))

    def test_length_when_only_type_changes(self):
        for kind, key, length in (("Catalog", "Code", 50), ("Document", "Number", 50),
                                  ("Task", "Number", 634), ("ChartOfCalculationTypes", "Code", 40)):
            with self.subTest(kind=kind):
                props = f"<{key}Length>{length}</{key}Length><{key}Type>String</{key}Type>"
                raw = descriptor(kind, "Пример", properties=props).encode()
                ids = {p["key"]: p["id"] for p in inspect_xml(raw)["nodes"][0]["props"]}
                changes = {ids[key + "Type"]: "Number"}
                with self.assertRaisesRegex(ValueError, "38"):
                    patch_xml(raw, changes)
                changes[ids[key + "Length"]] = str(length)
                with self.assertRaisesRegex(ValueError, "38"):
                    patch_xml(raw, changes)

    def test_implicit_numerator_type(self):
        raw = descriptor("DocumentNumerator", "Серия").encode()
        ids = {p["key"]: p["id"] for p in inspect_xml(raw)["nodes"][0]["props"]}
        self.assertIn(b">38<", patch_xml(raw, {ids["NumberType"]: "Number", ids["NumberLength"]: "38"}))
        with self.assertRaisesRegex(ValueError, "38"):
            patch_xml(raw, {ids["NumberType"]: "Number", ids["NumberLength"]: "39"})

    def test_unchanged_length_and_long_comment(self):
        raw = descriptor("Catalog", "Пример", properties="<CodeLength>80</CodeLength>").encode()
        ids = {p["key"]: p["id"] for p in inspect_xml(raw)["nodes"][0]["props"]}
        changes = {ids["CodeLength"]: "80"}
        self.assertEqual(patch_xml(raw, changes), raw)
        comment = "я" * 65536
        self.assertIn(comment, creation.properties(dict(name="Пример", comment=comment)))
        changes[ids["Comment"]] = comment
        self.assertEqual(patch_xml(raw, changes), raw.replace(b"<Comment/>", f"<Comment>{comment}</Comment>".encode()))

    def test_paste_numeric_resource(self):
        from test_copy_attributes import copy, field, request

        self.configuration("<DefinedType>Сумма</DefinedType><AccumulationRegister>Приход</AccumulationRegister>"
                           "<AccumulationRegister>Остатки</AccumulationRegister>")
        src, dst = "AccumulationRegisters/Приход.xml", "AccumulationRegisters/Остатки.xml"
        resource = field("Всего", "<v8:TypeSet>cfg:DefinedType.Сумма</v8:TypeSet>", kind="Resource")
        write(self.root, src, descriptor("AccumulationRegister", "Приход", resource))
        write(self.root, dst, descriptor("AccumulationRegister", "Остатки"))
        items = copy(self.dump, src, "Всего")
        write(self.root, "DefinedTypes/Сумма.xml", amount(["string"]))
        with self.assertRaisesRegex(ValueError, "только число"):
            request(self.dump, dst, structure=dict(add=items))
        write(self.root, "DefinedTypes/Сумма.xml", amount())
        request(self.dump, dst, structure=dict(add=items))
        self.assertEqual(metadata.xml(self.dump.path(dst)).findtext(".//Resource/Properties/Type/TypeSet"),
                         "cfg:DefinedType.Сумма")

    def test_numeric_resource(self):
        kinds = ("AccumulationRegister", "AccountingRegister", "CalculationRegister")
        self.configuration("<DefinedType>Сумма</DefinedType>" + "".join(f"<{k}>Итоги</{k}>" for k in kinds))
        spec = dict(type="DefinedType", reference="Сумма")
        for kind in kinds:
            path = metadata.object_path(kind, "Итоги")
            write(self.root, path, descriptor(kind, "Итоги"))

            def save(**structure):
                return app.save(self.dump, dict(path=path, revision=app.revision(self.dump.path(path).read_bytes()),
                                                changes={}, structure=structure))

            write(self.root, "DefinedTypes/Сумма.xml", amount())
            result = save(add=[dict(kind="Resource", name="Всего", parent="0.0", **spec)])
            node = next(n for n in result["nodes"] if n["kind"] == "Resource")
            self.assertEqual(next(p for p in node["props"] if p["key"] == "Type")["types"], [spec])
            save(types={node["id"]: dict(type="decimal")})
            save(types={node["id"]: dict(types=[spec])})
            self.assertEqual(metadata.xml(self.dump.path(path)).findtext(".//Resource/Properties/Type/TypeSet"),
                             "cfg:DefinedType.Сумма")
            for types in (["string"], ["decimal", "string"], []):
                write(self.root, "DefinedTypes/Сумма.xml", amount(types))
                with self.assertRaisesRegex(ValueError, "только число"):
                    save(types={node["id"]: dict(types=[spec])})


def amount(types=("decimal",)):
    content = "".join(f"<v8:Type>xs:{t}</v8:Type>" for t in types)
    return descriptor("DefinedType", "Сумма", properties=f"<Type>{content}</Type>")


class ResourceEditor(Tree):
    def test_defined_type(self):
        self.register(self.root, "<DefinedType>Сумма</DefinedType><AccumulationRegister>Остатки</AccumulationRegister>")
        write(self.root, "DefinedTypes/Сумма.xml", amount())
        path = "AccumulationRegisters/Остатки.xml"
        write(self.root, path, descriptor("AccumulationRegister", "Остатки"))
        with self.session() as page:
            page.fill("#filter", "Остатки")
            self.row(page, "Остатки").click()
            page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
            page.click("#outline [data-add=Resource]")
            page.fill("#metadataName", "Стоимость")
            expect(page.locator("#metadataCompound")).to_be_disabled()
            page.click('#metadataTypes [data-toggle="DefinedType"]')
            page.check('#metadataTypes input[value="DefinedType.Сумма"]')
            page.click("#metadataDone")
            expect(page.locator("#outline")).to_contain_text("Стоимость")
            page.click("#save")
            expect(page.locator("#status")).to_contain_text("Сохранено")
            self.assertIn("cfg:DefinedType.Сумма", (self.root / path).read_text("utf-8-sig"))
