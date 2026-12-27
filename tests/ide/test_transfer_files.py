"""Pictures, help, templates and packages taken from the base as whole files."""

import json
import sys
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import language
import project_writes
from metadata_merge import Comparison, RULES
from object_kinds import plural
from storage import project_data

ROOT = "11111111-1111-1111-1111-111111111111"
VENDOR = "33333333-3333-3333-3333-333333333333"
XML = b"<Content/>"
# Line ends, a zero and bytes that are not UTF-8 show any attempt to treat a file as text.
RAW = b"\x89PNG\r\n\x1a\n\0\xff\r\n"
OBJECTS = {
    ("CommonPicture", "Logo"): {"Ext/Picture.xml": XML, "Ext/Picture/Picture.png": RAW},
    ("CommonPicture", "Vector"): {"Ext/Picture.xml": XML, "Ext/Picture/Picture.svg": b"<svg/>\r\n"},
    ("CommonTemplate", "Text"): {"Ext/Template.txt": "Текст\r\n".encode("cp1251")},
    ("CommonTemplate", "Page"): {"Ext/Template.xml": XML, "Ext/Template/ru.html": b"<html/>\r\n",
                                 "Ext/Template/_files/image.jpg": RAW},
    ("CommonTemplate", "Data"): {"Ext/Template.bin": RAW},
    ("XDTOPackage", "Package"): {"Ext/Package.bin": b"<package/>\r\n"},
    ("CommonForm", "Ordinary"): {"Ext/Form.bin": RAW},
    ("Catalog", "Goods"): {"Ext/Help.xml": XML, "Ext/Help/ru.html": b"<html/>\r\n",
                           "Ext/ObjectModule.bsl": b"// code", "Commands/Run/Ext/CommandModule.bsl": b"// code"},
}
COMMAND = ('<ChildObjects><Command uuid="77777777-7777-7777-7777-777777777777"><Properties><Name>Run</Name>'
           '</Properties></Command></ChildObjects>')


def rules(vendor=0, closed=0):
    """The root is editable. Objects outside the delivery belong to the project."""
    return (f'{{6,{closed},1,{ROOT},0,{ROOT},"1.0","Vendor","Sample",2,1,0,{ROOT},{ROOT},'
            f'{vendor},0,{VENDOR},{VENDOR},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}').encode()


def uid(key):
    return f"44444444-4444-4444-4444-44444444{[*OBJECTS].index(key):04}" if key in OBJECTS else VENDOR


def base_of(key):
    return f"{plural(key[0])}/{key[1]}"


def paths_of(key):
    return {base_of(key) + ".xml", *(f"{base_of(key)}/{rel}" for rel in OBJECTS[key])}


class TransferFiles(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.number = 0

    def tree(self, objects, *, extension=False, support=None, prefix="", edit=lambda raw: raw):
        self.number += 1
        root = self.base / str(self.number)
        refs = "<Language>Main</Language>"
        files = {"Languages/Main.xml": b'<MetaDataObject><Language uuid="88888888-8888-8888-8888-888888888888">'
                                       b'<Properties><Name>Main</Name></Properties></Language></MetaDataObject>'}
        for key, content in objects.items():
            kind, name = key[0], prefix + key[1]
            refs += f"<{kind}>{name}</{kind}>"
            files[f"{plural(kind)}/{name}.xml"] = (
                f'<MetaDataObject><{kind} uuid="{uid(key)}"><Properties><Name>{name}</Name></Properties>'
                f'{COMMAND if key[1] == "Goods" else ""}</{kind}></MetaDataObject>').encode()
            for rel, raw in content.items():
                files[f"{plural(kind)}/{name}/{rel}"] = raw if rel.endswith((".xml", ".bsl")) else edit(raw)
        purpose = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>" if extension else ""
        files["Configuration.xml"] = (
            f'<MetaDataObject><Configuration uuid="{ROOT}"><Properties><Name>Sample</Name>{purpose}</Properties>'
            f'<ChildObjects>{refs}</ChildObjects></Configuration></MetaDataObject>').encode()
        if support:
            files[RULES] = support
        for rel, raw in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(raw)
        return root

    def content(self, root):
        return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*")
                if path.is_file() and path.name != "Configuration.xml" and ".metadata" not in path.parts}

    def compare(self, local, remote, *, extension=False, database=True, **options):
        review = Comparison(1, "test")
        self.addCleanup(review.close)
        project = dict(id="main", label="Sample", path=str(local), kind="extension" if extension else "configuration")
        review.compare(project, remote, database=database, **options)
        return review

    def rows(self, review):
        return {row["file"]: row for row in review.rows}

    def sides(self, operation, **options):
        if operation == "add":
            return self.tree({}, **options), self.tree(OBJECTS, **options)
        if operation == "remove":
            return self.tree(OBJECTS, **options), self.tree({}, **options)
        if operation == "rename":
            return self.tree(OBJECTS, **options), self.tree(OBJECTS, prefix="New", **options)
        return self.tree(OBJECTS, **options), self.tree(OBJECTS, edit=lambda raw: raw + b"\0new", **options)

    def test_every_type(self):
        sources = {"plain": {}, "extension": dict(extension=True), "support": dict(support=rules())}
        for (name, options), operation, database in product(
                sources.items(), ("change", "add", "remove", "rename"), (True, False)):
            with self.subTest(source=name, operation=operation, database=database):
                local, remote = self.sides(operation, **options)
                extension = name == "extension"
                review = self.compare(local, remote, extension=extension, database=database)
                self.assertEqual([(row["file"], row["reason"]) for row in review.rows if row["locked"]], [])
                review.apply([row["id"] for row in review.rows])
                self.assertEqual(self.content(local), self.content(remote))
                self.assertFalse(self.compare(local, remote, extension=extension, database=database).rows)

    def test_object_is_never_incomplete(self):
        for extension, operation in product((False, True), ("add", "remove")):
            local, remote = self.sides(operation, extension=extension)
            before = self.content(local)
            review = self.compare(local, remote, extension=extension)
            rows = self.rows(review)
            for key in OBJECTS:
                with self.subTest(extension=extension, operation=operation, key=key):
                    linked = review.members(rows[base_of(key) + ".xml"])
                    self.assertLessEqual(paths_of(key), {review.rows[i]["file"] for i in linked})
                    for rel in paths_of(key):
                        with self.assertRaisesRegex(ValueError, "связанные"):
                            review.apply([row["id"] for row in review.rows if row["file"] != rel])
            self.assertEqual(self.content(local), before)

    def test_reordered_extension_selects_order_separately(self):
        a, b, added, removed = list(OBJECTS)[:4]
        local = self.tree({a: {}, b: {}, removed: {}}, extension=True)
        remote = self.tree({b: {}, a: {}, added: {}}, extension=True)
        config = remote / "Configuration.xml"
        config.write_bytes(config.read_bytes().replace(ROOT.encode(), VENDOR.encode()))
        for lang, label in (("ru", "Порядок"), ("en", "Order")):
            with self.subTest(lang=lang), language.using(lang):
                review = self.compare(local, remote, extension=True)
                row = next(r for r in review.rows if r["path"][-1] == label)
                self.assertNotIn("group", row)
                review.selection([row["id"]])
                added_row = next(r for r in review.rows if r["kind"] == "add")
                self.assertTrue(added_row["right"].endswith(" B" if lang == "en" else " Б"))
                files = {review.rows[i]["file"] for i in review.members(added_row)}
                self.assertEqual(files, {"Configuration.xml", base_of(added) + ".xml"})
                review.selection(review.members(added_row))

    def test_picture_changes_its_format(self):
        key = ("CommonPicture", "Logo")
        local = self.tree({key: OBJECTS[key]})
        remote = self.tree({key: {"Ext/Picture.xml": b"<Content>svg</Content>", "Ext/Picture/Picture.svg": b"<svg/>"}})
        review = self.compare(local, remote)
        self.assertEqual({row["kind"] for row in review.rows}, {"add", "remove", "edit"})
        for row in review.rows:
            self.assertEqual(review.members(row), [0, 1, 2])
        self.assertEqual(review.apply([0, 1, 2]), 3)
        self.assertEqual(self.content(local), self.content(remote))

    def test_partial_export_reads_only_its_files(self):
        key = ("CommonPicture", "Vector")
        local, remote = self.tree({}, extension=True), self.tree({key: OBJECTS[key]}, extension=True)
        with patch("metadata_merge.inventory", side_effect=AssertionError("unexpected full scan")):
            review = self.compare(local, remote, extension=True, only={"Configuration.xml", *paths_of(key)}, baseline={})
            self.assertEqual(review.apply([row["id"] for row in review.rows]), 4)
        self.assertEqual(self.content(local), self.content(remote))

    def test_new_reference_skips_formatting_the_whole_list(self):
        key = ("CommonPicture", "Logo")
        local, remote = self.tree({}), self.tree({key: OBJECTS[key]})
        review = self.compare(local, remote)
        with patch("metadata_merge.xml_endings", side_effect=AssertionError("formatted ChildObjects")):
            review.apply([row["id"] for row in review.rows])
        self.assertIn(b"<CommonPicture>Logo</CommonPicture>", (local / "Configuration.xml").read_bytes())

    def test_vendor_objects_stay_closed(self):
        content = {"Ext/Picture.xml": XML, "Ext/Picture/Picture.svg": b"<svg/>", "Ext/Help/ru.html": b"<html/>",
                   "Ext/Template.txt": b"text", "Ext/Template.bin": RAW}
        objects = {("CommonPicture", "Supplied"): content}
        def edit(raw):
            return raw + b"new"
        files = {f"CommonPictures/Supplied/{rel}" for rel in content if rel != "Ext/Picture.xml"}
        for support in (rules(), rules(1, closed=1)):
            local = self.tree(objects, support=support)
            remote = self.tree(objects, support=support, edit=edit)
            rows = self.rows(self.compare(local, remote, database=False))
            self.assertEqual(rows.keys(), files)
            for row in rows.values():
                self.assertTrue(row["locked"])
                self.assertIn("правилами поддержки", row["reason"])
            # The base may give such a file only as a whole.
            review = self.compare(local, remote)
            self.assertTrue(all(row["exact"] and not row["locked"] for row in review.rows))
            self.assertEqual(review.apply([row["id"] for row in review.rows]), len(files))
            self.assertEqual(self.content(local), self.content(remote))
        local = self.tree(objects, support=rules(1))
        remote = self.tree(objects, support=rules(1), edit=edit)
        self.assertFalse(any(row["locked"] for row in self.compare(local, remote, database=False).rows))

    def test_reason_of_a_closed_file(self):
        module = ("CommonModule", "Code")
        local, remote = self.tree({}), self.tree({module: {"Ext/Module.bsl": b"// code"}})
        descriptor = remote / "CommonModules/Code.xml"
        descriptor.write_bytes(descriptor.read_bytes().replace(b"<Name>Code<", b"<Name>Other<"))
        (remote / "Languages/notes.txt").write_bytes(b"text")
        (remote / RULES).parent.mkdir()
        (remote / RULES).write_bytes(rules())
        review = self.compare(local, remote, database=False)
        rows = self.rows(review)
        for rel, text in {"CommonModules/Code.xml": "неверный вид, имя", RULES: "Настройки поставки",
                          "CommonModules/Code/Ext/Module.bsl": "вместе с закрытым файлом CommonModules/Code.xml",
                          "Languages/notes.txt": "вне папки Ext"}.items():
            with self.subTest(rel):
                self.assertTrue(rows[rel]["locked"])
                self.assertIn(text, rows[rel]["reason"])
                with self.assertRaisesRegex(ValueError, text):
                    review.apply([rows[rel]["id"]])

    def test_foreign_files_are_left_alone(self):
        key = ("CommonPicture", "Logo")
        local, remote = self.tree({key: OBJECTS[key]}), self.tree({key: {**OBJECTS[key], "Ext/Picture.xml": b"<New/>"}})
        folder = "CommonPictures/Logo/Ext/Picture/"
        names = {folder + name for name in ("Thumbs.db", "desktop.ini", ".DS_Store")}
        for rel in names:
            (local / rel).write_bytes(b"local")
        (remote / folder / "Thumbs.db").write_bytes(b"remote")
        review = self.compare(local, remote, baseline={})
        self.assertEqual([row["file"] for row in review.rows], ["CommonPictures/Logo/Ext/Picture.xml"])
        review.show_outgoing(dict(label="Sample"), {}, dict.fromkeys(names, ""), set())
        self.assertEqual(review.outgoing, [])
        self.assertEqual(review.apply([0]), 1)
        self.assertTrue(all((local / rel).read_bytes() == b"local" for rel in names))

    def test_leftover_file_is_named(self):
        key = ("CommonTemplate", "Data")
        local, remote = self.tree({key: OBJECTS[key]}), self.tree({})
        (local / "CommonTemplates/Data/Ext/.hidden").write_bytes(b"")
        review = self.compare(local, remote)
        for row in review.rows:
            self.assertTrue(row["locked"])
            self.assertRegex(row["reason"], "Остались файлы объекта.*CommonTemplates/Data/Ext/.hidden")
        self.assertEqual(review.apply([row["id"] for row in review.rows if not row["locked"]]), 0)
        self.assertTrue((local / "CommonTemplates/Data/Ext/Template.bin").is_file())

    def test_backup_rollback_and_stale(self):
        local, remote = self.sides("change")
        before, after = self.content(local), self.content(remote)
        review = self.compare(local, remote)
        ids = [row["id"] for row in review.rows]
        last = local / review.rows[-1]["file"]
        put = project_writes.put

        def fail(path, old, new, **options):
            if path == last and new == after[review.rows[-1]["file"]]:
                raise OSError("test")
            put(path, old, new, **options)

        with patch.object(project_writes, "put", fail), self.assertRaises(OSError):
            review.apply(ids)
        self.assertEqual(self.content(local), before)
        with self.assertRaises(ValueError):
            review.apply(ids, [dict(index=ids[0], text="manual")])
        changed = remote / review.rows[0]["file"]
        raw = changed.read_bytes()
        changed.write_bytes(b"stale")
        with self.assertRaises(ValueError):
            review.apply(ids)
        self.assertEqual(self.content(local), before)
        changed.write_bytes(raw)
        self.assertEqual(review.apply(ids), len(ids))
        folder = project_data(local) / "merge" / review.token
        files = json.loads((folder / "written.json").read_bytes())["files"]
        self.assertEqual({item[1] for item in files}, {row["file"] for row in review.rows})
        for i, item in enumerate(files):
            self.assertEqual((folder / f"{i}.copy").read_bytes(), before[item[1]])

    def test_large_binary(self):
        key = ("CommonTemplate", "Data")
        size = 24 * 1024 * 1024
        rel = "CommonTemplates/Data/Ext/Template.bin"
        for old in ({}, {key: {"Ext/Template.bin": bytes(size)}}):
            local, remote = self.tree(old), self.tree({key: {"Ext/Template.bin": bytes(size) + b"\1"}})
            review = self.compare(local, remote)
            row = self.rows(review)[rel]
            self.assertEqual(row["right"], "25 165 825 Б")
            self.assertLess(len(review.detail(row["id"])["right"]), 200)
            review.apply([row["id"] for row in review.rows])
            self.assertTrue((local / rel).read_bytes() == (remote / rel).read_bytes())

    def test_borrowed_form_with_its_picture(self):
        key = ("CommonForm", "Borrowed")
        layout = (b'<Form><Button name="Go"><Picture><Abs>Picture.png</Abs></Picture></Button><BaseForm/></Form>')
        body, picture = "CommonForms/Borrowed/Ext/Form.xml", "CommonForms/Borrowed/Ext/Form/Items/Go/Picture.png"
        for old in ({}, {key: {"Ext/Form.xml": b"<Form><BaseForm/></Form>"}}):
            local = self.tree(old, extension=True)
            remote = self.tree({key: {"Ext/Form.xml": layout, "Ext/Form/Items/Go/Picture.png": RAW}}, extension=True)
            for root in (local, remote):
                path = root / "CommonForms/Borrowed.xml"
                if path.exists():
                    path.write_bytes(path.read_bytes().replace(
                        b"</Name>", b"</Name><ObjectBelonging>Adopted</ObjectBelonging>"))
            review = self.compare(local, remote, extension=True)
            rows = self.rows(review)
            self.assertIn(rows[picture]["id"], review.members(rows[body]))
            review.apply([row["id"] for row in review.rows])
            self.assertEqual(self.content(local), self.content(remote))


if __name__ == "__main__":
    unittest.main()
