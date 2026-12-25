"""Saved form attributes: reading, exact writing and the column of the editor."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c")
)
import check_form_save
from check_form_save import form_xml, outside_type, saved
from check_forms import descriptor, reader, sync_playwright, write
from form_elements import paths as form_paths, project as form_project, update_attribute
from metadata import Dump, Support
from properties import inspect_xml, patch_xml


def prop(raw, name, key="Save"):
    node = next(n for n in inspect_xml(raw)["nodes"] if n["kind"] == "Attribute" and n["name"] == name)
    return next(p for p in node["props"] if p["key"] == key)


def crlf(text):
    return text.replace("\n", "\r\n").encode()


class SavedFields(unittest.TestCase):
    def setUp(self):
        self.raw = form_xml("Документ")

    def write(self, name, *paths, raw=None):
        raw = raw or self.raw
        return patch_xml(raw, {prop(raw, name)["id"]: "\n".join(paths)})

    def test_reads_the_list(self):
        self.assertEqual(prop(self.raw, "Период")["value"], "Период\nПериод.Variant")
        self.assertEqual(prop(self.raw, "Флаг")["value"], "")
        self.assertTrue(prop(self.raw, "Флаг")["savedFields"])

    def test_element_place_and_removal(self):
        # The schema order puts the list before functional options, the Designer puts columns after it.
        for name, before in (("Флаг", "\n\t\t\t<FunctionalOptions>"), ("Таблица", "\n\t\t\t<Columns>")):
            added = self.write(name, name)
            self.assertEqual(added, self.raw.replace(crlf(before), crlf(saved(name) + before)))
            self.assertEqual(self.write(name, raw=added), self.raw)
        fields = ("Объект.Дата1", "Объект.Флаг1")
        added = self.write("Объект", *fields)
        flag = "\n\t\t\t<SavedData>true</SavedData>"
        self.assertEqual(added, self.raw.replace(crlf(flag), crlf(flag + saved(*fields))))
        self.assertEqual(prop(added, "Объект")["value"], "\n".join(fields))
        self.assertEqual(self.write("Объект", raw=added), self.raw)

    def test_change_of_a_stored_list(self):
        old = crlf(saved("Период", "Период.Variant"))
        self.assertEqual(self.write("Период", "Период.Variant"),
                         self.raw.replace(old, crlf(saved("Период.Variant"))))
        self.assertEqual(self.write("Период"), self.raw.replace(old, b""))
        self.assertEqual(self.write("Период", "Период", "Период.Variant"), self.raw)

    def test_other_changes_in_the_same_draft(self):
        changes = {prop(self.raw, "Период")["id"]: "", prop(self.raw, "Флаг")["id"]: "Флаг",
                   prop(self.raw, "Флаг", "SavedData")["id"]: "true"}
        expected = self.raw.replace(crlf(saved("Период", "Период.Variant")), b"")
        options = "\n\t\t\t<FunctionalOptions>"
        expected = expected.replace(
            crlf(options), crlf("\n\t\t\t<SavedData>true</SavedData>" + saved("Флаг") + options))
        self.assertEqual(patch_xml(self.raw, changes), expected)

    def test_mode_keeps_the_list(self):
        mode = next(p for p in inspect_xml(self.raw)["nodes"][0]["props"] if p["key"] == "SaveDataInSettings")
        self.assertEqual(patch_xml(self.raw, {mode["id"]: "DontUse"}), form_xml("Документ", ""))

    def test_extension_keeps_the_base_form(self):
        attributes = self.raw[self.raw.index(b"\r\n\t<Attributes>"):self.raw.index(b"\r\n</Form>")]
        base = b'\r\n\t<BaseForm version="2.20">' + attributes + b"\r\n\t</BaseForm>\r\n</Form>"
        raw = self.raw.replace(b"\r\n</Form>", base)
        self.assertEqual(self.write("Флаг", "Флаг", raw=raw),
                         self.write("Флаг", "Флаг").replace(b"\r\n</Form>", base))

    def test_foreign_paths_are_refused(self):
        for paths in (["Период"], ["Флаг", "Флаг"], ["Флаг."], ["ФлагДва"], ["", "Флаг"], ["Флаг.<a/>"]):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.write("Флаг", *paths)

    def test_unknown_content_is_read_only(self):
        raw = self.raw.replace("<Field>Старый</Field>".encode(), '<Field a="1">Старый</Field>'.encode())
        self.assertNotIn("savedFields", prop(raw, "Старый"))
        with self.assertRaises(ValueError):
            self.write("Старый", raw=raw)

    def test_rename_and_removal_of_the_attribute(self):
        renamed, _ = update_attribute(self.raw, dict(name="Период", newName="Срок"), False, Support(), 1)
        self.assertEqual(prop(renamed, "Срок")["value"], "Срок\nСрок.Variant")
        removed, _ = update_attribute(self.raw, dict(name="Период"), True, Support(), 1)
        self.assertNotIn("Период".encode(), removed)

    def test_removal_of_a_saved_column(self):
        raw = self.write("Таблица", "Таблица", "Таблица.Колонка")
        with self.assertRaisesRegex(ValueError, "Таблица.Колонка"):
            update_attribute(raw, dict(name="Колонка", table="Таблица"), True, Support(), 1)
        removed, _ = update_attribute(raw, dict(name="Таблица"), True, Support(), 1)
        self.assertNotIn("Таблица".encode(), removed)

    def test_comments_and_instructions_are_kept(self):
        field = "<Field>Период</Field>".encode()
        for extra in (b"<!-- note -->", b"<?note text?>"):
            raw = self.raw.replace(field, field + extra)
            with self.subTest(extra=extra):
                self.assertNotIn("savedFields", prop(raw, "Период"))
                with self.assertRaises(ValueError):
                    self.write("Период", "Период", raw=raw)
                self.assertIn(extra, self.write("Флаг", "Флаг", raw=raw))

    def test_stored_duplicate_does_not_block_an_edit(self):
        old = crlf(saved("Период", "Период.Variant"))
        raw = self.raw.replace(old, crlf(saved("Период", "Период", "Период.Variant")))
        result = self.write("Период", "Период", "Период", "Период.EndDate", "Период.Variant", raw=raw)
        self.assertEqual(result, self.raw.replace(old, crlf(saved("Период", "Период.EndDate", "Период.Variant"))))
        with self.assertRaises(ValueError):
            self.write("Период", "Период", "Период.EndDate", "Период.EndDate", raw=raw)

    def test_new_type_keeps_only_its_own_fields(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "Проект"
            data = check_form_save.prepare(root)
            attr, table, column = data["attr"], data["table"], data["columns"][0]
            # The other document has the same attribute and no tabular section.
            member = (f'<Attribute uuid="{uuid4()}"><Properties><Name>{attr}</Name>'
                      "<Type><v8:Type>xs:string</v8:Type></Type></Properties></Attribute>")
            write(root, "Documents/Другой.xml", descriptor("Document", "Другой", member))
            config = root / "Configuration.xml"
            text = config.read_text("utf-8-sig")
            write(root, config.name, text.replace("</ChildObjects>", "<Document>Другой</Document></ChildObjects>"))

            def lists(always, save):
                fields = "".join(f"\n\t\t\t\t<Field>{p}</Field>" for p in always)
                used = f"\n\t\t\t<UseAlways>{fields}\n\t\t\t</UseAlways>" if always else ""
                return used + (saved(*save) if save else "")

            def form(main, value_table):
                raw = data["file"].read_bytes()
                flag, columns = "\n\t\t\t<SavedData>true</SavedData>", "\n\t\t\t<Columns>"
                return raw.replace(crlf(flag), crlf(flag + main)).replace(crlf(columns), crlf(value_table + columns))

            def change(raw, **spec):
                return form_project(Dump(root), data["path"] + "/Ext/Form.xml", raw,
                                    {"formSteps": [{"attributeType": spec}]}, None, Support(), 1)[0]

            kept = [f"Объект.{attr}", "Объект.Number", "Объект.Номер"]
            fields = [kept[0], f"Объект.{table}", f"Объект.{table}.{column}", *kept[1:]]
            raw = form(lists(fields, fields), "")
            result = change(raw, name="Объект", types=[{"type": "DocumentObject", "reference": "Другой"}])
            self.assertEqual(outside_type(result, "Объект"),
                             outside_type(form(lists(kept, kept), ""), "Объект"))
            # The same type keeps the fields that the IDE does not know, such as common attributes.
            fields = ["Объект.Общий", kept[0]]
            raw = form(lists(fields, fields), "")
            result = change(raw, name="Объект", types=[{"type": "DocumentObject", "reference": data["doc"]}])
            self.assertEqual(outside_type(result, "Объект"), outside_type(raw, "Объект"))
            # A column is a part of its table. A list without fields leaves no element.
            part = "Таблица.Колонка.Variant"
            raw = form("", lists([part], ["Таблица", "Таблица.Колонка", part]))
            result = change(raw, table="Таблица", name="Колонка", types=[{"type": "boolean"}])
            self.assertEqual(outside_type(result, "Колонка"),
                             outside_type(form("", lists([], ["Таблица", "Таблица.Колонка"])), "Колонка"))

    def test_type_change_in_the_editor(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, ONEC_NO_LSP="1"):
            root = Path(temp).resolve() / "Проект"
            data = check_form_save.prepare(root)
            with reader(root) as url, sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1570, "height": 940})
                    page.set_default_timeout(20000)
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    check_form_save.exercise_type_change(page, url, data)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()

    def test_external_object(self):
        for kind, caption in check_form_save.EXTERNAL.items():
            with self.subTest(kind=kind), TemporaryDirectory() as temp:
                file, form = check_form_save.external_form(Path(temp).resolve(), kind, "Внешний")
                field = prop(form.read_bytes(), "Объект", "Type")
                self.assertEqual((field["sourceKind"], field["value"]), (kind, caption + ".Внешний"))
                dump = Dump(file.parent, external=file.name)
                rel = form.relative_to(file.parent).as_posix()
                self.assertIn("Объект.Порог", form_paths(dump, rel, form.read_bytes()))

    def test_editor(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, ONEC_NO_LSP="1"):
            root = Path(temp).resolve() / "Проект"
            data = check_form_save.prepare(root, "")
            with reader(root) as url, sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1570, "height": 940})
                    page.set_default_timeout(20000)
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    check_form_save.exercise(page, url, data)
                    for kind, caption in check_form_save.EXTERNAL.items():
                        file, form = check_form_save.external_form(Path(temp).resolve() / "Внешние", kind, "Внешний" + kind)
                        with self.subTest(kind=kind):
                            check_form_save.exercise_external(page, url, file, form, caption)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
