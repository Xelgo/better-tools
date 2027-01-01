"""Partial selections in disposable Designer exports."""

import json
import sys
import unittest
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"))
import language
from metadata import Dump
from metadata_merge import CONFIG, RULES, Comparison

OWNER = "Catalogs/Items.xml"
MODULE = "Catalogs/Items/Commands/Run/Ext/CommandModule.bsl"
DEFAULT = "<DefaultObjectForm>Catalog.Items.Form.Main</DefaultObjectForm>"
EMPTY = "<DefaultObjectForm/>"


def uid(n):
    return f"00000000-0000-4000-8000-{n:012}"


def obj(kind, name, n, children="", props=""):
    return (f'<MetaDataObject><{kind} uuid="{uid(n)}"><Properties><Name>{name}</Name>{props}</Properties>'
            f'<ChildObjects>{children}</ChildObjects></{kind}></MetaDataObject>').encode()


def catalog(children="", props="", name="Items", n=2):
    return {CONFIG: obj("Configuration", "Sample", 1, f"<Catalog>{name}</Catalog>"),
            f"Catalogs/{name}.xml": obj("Catalog", name, n, children, props)}


def form(name="Items", form_name="Main", n=2):
    base = f"Catalogs/{name}/Forms/{form_name}"
    return catalog(f"<Form>{form_name}</Form>", name=name, n=n) | {
        base + ".xml": obj("Form", form_name, n + 10), base + "/Ext/Form.xml": b"<Form/>"}


def rules(mode, members=((1, 3, 4),), root=1):
    items = "".join(f"{m},0,{uid(i)},{uid(j)}," for m, i, j in members)
    return (f'{{6,0,1,{uid(1)},0,{uid(1)},"","","Sample",{2 + len(members)},{root},0,{uid(1)},{uid(1)},'
            f'{mode},0,{uid(2)},{uid(2)},{items}0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}').encode()


def member(kind, name, n, children=""):
    return f'<{kind} uuid="{uid(n)}"><Properties><Name>{name}</Name></Properties>{children}</{kind}>'


def available(review):
    return [r["id"] for r in review.rows if not r["locked"]]


class MergeSelection(unittest.TestCase):
    def compare(self, left, right, *, kind="configuration", **options):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "project"
        peer = self.root.parent / "source"
        for folder, files in ((self.root, left), (peer, right)):
            for rel, data in files.items():
                (folder / rel).parent.mkdir(parents=True, exist_ok=True)
                (folder / rel).write_bytes(data)
        review = Comparison(1, "test")
        self.addCleanup(review.close)
        review.compare(dict(id="main", label="Sample", kind=kind, path=str(self.root)), peer, **options)
        return review

    def test_rename(self):
        for other in (form("Goods"), form(form_name="Entry")):
            review = self.compare(form(), other)
            ids = list(range(len(review.rows)))
            for row in review.rows:
                self.assertEqual(review.members(row), ids)
            self.assertIn("Catalogs/Items/Forms/Main.xml", [r["file"] for r in review.rows if r.get("renamed")])
            with self.assertRaisesRegex(ValueError, "связанные"):
                review.apply(ids[1:])
            review.apply(ids)
            old = self.root / "Catalogs/Items/Forms/Main"
            self.assertFalse(old.with_suffix(".xml").exists())
            self.assertFalse(old.exists())
            self.assertEqual((self.root / "Catalogs/Items").exists(), OWNER in other)
            self.assertTrue(all((self.root / rel).exists() for rel in other))

        review = self.compare(form(), form("Goods", n=3))
        self.assertFalse(any(r.get("renamed") for r in review.rows))
        review.apply([r["id"] for r in review.rows if "Goods" in r["path"]])
        self.assertTrue((self.root / OWNER).exists())
        self.assertTrue((self.root / "Catalogs/Goods.xml").exists())

    def test_manual_match(self):
        module = "Catalogs/Items/Ext/ObjectModule.bsl"
        other = module.replace("Items", "Goods")
        child = "Catalogs/Items/Forms/Main/Ext/Form/Module.bsl"
        left = form() | {module: b"old", child: b"own"}
        right = form("Goods", n=4) | {other: b"new", child.replace("Items", "Goods"): b"foreign"}
        review = self.compare(left, right)
        ids = {r["kind"]: r["id"] for r in review.rows if r.get("candidate")}
        first = review.token
        original = review.view()
        for invalid in [True, -1, ids["add"], 1000]:
            with self.assertRaises(ValueError):
                review.match_objects(invalid, ids["add"])
        review.match_objects(ids["remove"], ids["add"])
        self.assertNotEqual(review.token, first)
        with self.assertRaises(ValueError):
            review.match_objects(ids["remove"], ids["add"])
        matches = {r["file"]: r for r in review.rows}
        self.assertTrue(matches[child]["locked"])  # Same form name, different UUID.
        with self.assertRaises(ValueError):
            review.apply([matches[OWNER]["id"]])
        self.assertEqual(self.files(), left)
        restored = review.unmatch_objects()
        self.assertEqual(restored["rows"], original["rows"])
        self.assertEqual(restored["groups"], original["groups"])
        self.assertNotEqual(restored["token"], first)
        review.match_objects(ids["remove"], ids["add"])
        self.assertEqual(available(review), [matches[module]["id"]])
        self.assertEqual(review.detail(matches[module]["id"]), dict(left="old", right="new"))
        review.apply(available(review), [dict(index=matches[module]["id"], text="manual")])
        self.assertEqual(self.files(), left | {module: b"manual"})

    def test_matched_form_and_stale_identity(self):
        child = "Catalogs/Items/Forms/Main/Ext/Form/Module.bsl"
        source = child.replace("Items", "Goods")
        same = "Catalogs/Items/Ext/ObjectModule.bsl"
        left = form() | {child: b"old", same: b"text\n"}
        right = form("Goods", n=4) | {source: b"new", same.replace("Items", "Goods"): b"text\r\n",
                                      "Catalogs/Goods/Forms/Main.xml": obj("Form", "Main", 12)}
        review = self.compare(left, right)
        ids = {r["kind"]: r["id"] for r in review.rows if r.get("candidate")}
        review.match_objects(ids["remove"], ids["add"])
        self.assertNotIn(same, {r["file"] for r in review.rows})
        self.assertEqual([r["file"] for r in review.rows if not r["locked"]], [child])
        peer = self.root.parent / "source/Catalogs/Goods.xml"
        peer.write_bytes(obj("Catalog", "Goods", 5))
        with self.assertRaises(ValueError):
            review.apply(available(review))
        self.assertEqual(self.files(), left)
        peer.write_bytes(right["Catalogs/Goods.xml"])
        review.apply(available(review))
        self.assertEqual(self.files(), left | {child: b"new"})

    def test_manual_match_rejects_other_kind_and_locked_module(self):
        left = catalog() | {"Catalogs/Items/Ext/ObjectModule.bsl": b"old", RULES: rules(0)}
        right = {CONFIG: obj("Configuration", "Sample", 1, "<Document>Sale</Document><Catalog>Goods</Catalog>"),
                 "Documents/Sale.xml": obj("Document", "Sale", 8),
                 "Catalogs/Goods.xml": obj("Catalog", "Goods", 7), "Catalogs/Goods/Ext/ObjectModule.bsl": b"new"}
        review = self.compare(left, right)
        ids = {r["candidate"]["name"]: r["id"] for r in review.rows if r.get("candidate")}
        with self.assertRaises(ValueError):
            review.match_objects(ids["Items"], ids["Sale"])
        review.match_objects(ids["Items"], ids["Goods"])
        self.assertEqual(available(review), [])
        self.assertFalse(any("candidate" in r for r in self.compare(catalog(), right, database=True).rows))

    def test_removed_folders(self):
        module = "CommonModules/Code/Ext/Module.bsl"
        left = {CONFIG: obj("Configuration", "Sample", 1, "<CommonModule>Code</CommonModule>"),
                "CommonModules/Code.xml": obj("CommonModule", "Code", 2), module: b"// code"}
        for keep in (False, True):
            extra = {"CommonModules/Code/.notes": b"notes"} if keep else {}
            review = self.compare(left | extra, {CONFIG: obj("Configuration", "Sample", 1)})
            folder = self.root / "CommonModules/Code"
            review.apply(available(review))
            self.assertEqual(folder.exists(), keep)
            self.assertTrue(folder.parent.is_dir())
            if keep:
                self.assertEqual((folder / ".notes").read_bytes(), b"notes")
                self.assertEqual((self.root / module).read_bytes(), left[module])

    def test_supplier_attribute(self):
        def attr(n, name):
            return f'<Attribute uuid="{uid(n)}"><Properties><Name>{name}</Name></Properties></Attribute>'
        left = catalog(attr(3, "Code")) | {RULES: rules(1)}
        right = catalog(attr(4, "Code") + attr(5, "Extra"))
        review = self.compare(left, right, supplier=True)
        review.apply([r["id"] for r in review.rows if r["path"][-1] == "Состав и порядок"])
        self.assertEqual((self.root / OWNER).read_bytes(), catalog(attr(3, "Code") + attr(5, "Extra"))[OWNER])
        self.assertEqual(Dump(self.root).support.mode(uid(3)), 1)

    def check_default(self, before, after, label):
        for add in (True, False):
            review = self.compare(before, after) if add else self.compare(after, before)
            assigned = next(r for r in review.rows if r["path"][-1] == label)
            files = [r["id"] for r in review.rows if r is not assigned]
            with patch("metadata_merge.commit") as commit:
                with self.assertRaisesRegex(ValueError, "Отметьте"):
                    review.apply([assigned["id"]] if add else files)
                commit.assert_not_called()
            review.selection(files if add else [assigned["id"]])
            review.apply(available(review))
            for rel in after.keys() - before.keys():
                self.assertEqual((self.root / rel).exists(), add)

    def test_configuration_defaults(self):
        for key, kind, label in (("DefaultLanguage", "Language", "Основной язык"),
                                 ("DefaultReportForm", "CommonForm", "Основная форма отчёта"),
                                 ("DefaultReportVariantForm", "CommonForm", "Основная форма варианта отчёта")):
            before = {CONFIG: obj("Configuration", "Sample", 1, props=f"<{key}/>")}
            after = {CONFIG: obj("Configuration", "Sample", 1, f"<{kind}>Main</{kind}>",
                                 f"<{key}>{kind}.Main</{key}>"), f"{kind}s/Main.xml": obj(kind, "Main", 2)}
            if kind == "CommonForm":
                after["CommonForms/Main/Ext/Form.xml"] = b"<Form/>"
            self.check_default(before, after, label)

    def test_owner_default(self):
        after = form() | catalog("<Form>Main</Form>", "<DefaultObjectForm>Catalog.Items.Form.Main</DefaultObjectForm>")
        self.check_default(catalog(props="<DefaultObjectForm/>"), after, "Форма объекта")
        # A reference in an extension can name a form of the base.
        ext = obj("Configuration", "Sample", 1, "<Catalog>Items</Catalog>",
                  "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>")
        review = self.compare(catalog(props="<DefaultObjectForm/>") | {CONFIG: ext},
                              {OWNER: after[OWNER], CONFIG: ext}, kind="extension")
        self.assertEqual(review.apply([r["id"] for r in review.rows if "Свойства" in r["path"]]), 1)

    def test_command(self):
        command = catalog(f'<Command uuid="{uid(3)}"><Properties><Name>Run</Name></Properties></Command>')
        full = command | {MODULE: b"// run"}
        for left, right, missing in ((catalog(), full, "Состав и порядок"), (full, catalog(), "Модуль команды")):
            review = self.compare(left, right)
            self.assertTrue(all(review.members(r) == [0, 1] for r in review.rows))
            with patch("metadata_merge.commit") as commit:
                with self.assertRaisesRegex(ValueError, "Отметьте.*" + missing):
                    review.apply([r["id"] for r in review.rows if r["file"] == (MODULE if MODULE in right else OWNER)])
                commit.assert_not_called()
            self.assertEqual(review.apply([0, 1]), 2)

    def assert_transfer(self, left, right, **options):
        review = self.compare(left, right, **options)
        self.assertTrue(review.rows)
        self.assertEqual(available(review), list(range(len(review.rows))))
        review.apply(available(review))
        self.assertFalse(review.warnings)
        result = self.files()
        self.assertEqual(content(result), content(right))
        for path, raw in right.items():
            if "/Ext/" in path:
                self.assertEqual(result[path], raw)

    def test_command_without_module(self):
        def extension(files):
            purpose = b"<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"
            return files | {CONFIG: files[CONFIG].replace(b"</Properties>", purpose + b"</Properties>")}

        command = member("Command", "Run", 5)
        empty = {CONFIG: obj("Configuration", "Sample", 1)}
        bare = catalog(command)
        for left, right in ((catalog(), bare), (empty, bare), (bare | {MODULE: b"// run"}, bare),
                            (catalog(), catalog(member("Attribute", "Code", 3) + command)),
                            (bare, catalog(member("Command", "Go", 5)))):
            with self.subTest(files=list(left), new=right[OWNER]):
                self.assert_transfer(left, right)
                self.assert_transfer(extension(left), extension(right), kind="extension")

    def test_complete_sources(self):
        base = "Catalogs/Items/Ext/"
        layout = "Catalogs/Items/Forms/Main/Ext/Form"
        template = "Catalogs/Items/Templates/Print"
        print_form = catalog("<Template>Print</Template>") | {template + ".xml": obj("Template", "Print", 23)}
        module = {CONFIG: obj("Configuration", "Sample", 1, "<CommonModule>Code</CommonModule>"),
                  "CommonModules/Code.xml": obj("CommonModule", "Code", 9)}
        cases = [
            (module | {"CommonModules/Code/Ext/Module.bsl": b"// code"}, module),
            (catalog() | {base + "ManagerModule.bsl": b"// code", base + "Predefined.xml": b"<Data/>"}, catalog()),
            (catalog() | {base + "Help.xml": b"<Help><Page/></Help>", base + "Help/ru.html": b"page"},
             catalog() | {base + "Help.xml": b"<Help/>"}),
            (form() | {layout + ".xml": b"<Form><Button/></Form>", layout + "/Items/Go/Picture.png": b"img"}, form()),
            (form() | {layout + "/Module.bsl": b"// code"}, form()),
            (catalog(), form()),
            (print_form | {template + "/Ext/Template.xml": b"<Template/>"},
             print_form | {template + "/Ext/Template.bin": b"data"}),
        ]
        for left, right in cases:
            for options in ({}, dict(supplier=True), dict(database=True)):
                with self.subTest(options=options, removed=left.keys() - right.keys()):
                    self.assert_transfer(left, right, **options)

    def test_missing_form_body(self):
        base = "Catalogs/Items/Forms/Main"
        body = base + "/Ext/Form.xml"
        module = base + "/Ext/Form/Module.bsl"
        broken = catalog("<Form>Main</Form>") | {
            base + ".xml": obj("Form", "Main", 12, props="<FormType>Managed</FormType>")}
        full = broken | {body: b"<Form/>", module: b"// code"}
        for left in (catalog(), full, {CONFIG: obj("Configuration", "Sample", 1)}):
            for options in ({}, dict(supplier=True), dict(database=True),
                            dict(database=True, only=left.keys() | broken.keys(), baseline={})):
                with self.subTest(files=list(left), options=options):
                    review = self.compare(left, broken, **options)
                    self.assertTrue(review.rows)
                    self.assertFalse(available(review))
                    for row in review.rows:
                        self.assertIn("В источнике нет содержимого формы", row["reason"])
                    self.assertEqual(review.apply([]), 0)
                    self.assertEqual(self.files(), left)
        self.assert_transfer(full, full | {module: b"// edit"}, database=True, only={module}, baseline={})
        self.assert_transfer(full, catalog())
        before, after, _, new = switch("CommonForm", "DefaultReportForm")
        del after[new[:-4] + "/Ext/Form.xml"]
        review = self.compare(before, after)
        self.assertFalse(available(review))

    def test_form_formats(self):
        base = "Catalogs/Items/Forms/Main"
        ordinary = catalog("<Form>Main</Form>") | {
            base + ".xml": obj("Form", "Main", 12, props="<FormType>Ordinary</FormType>"),
            base + "/Ext/Form.bin": b"\x00\xff"}
        for left, right in ((catalog(), ordinary), (ordinary, form()), (form(), ordinary)):
            self.assert_transfer(left, right)
        # The index can include the descriptor alone. Keep the unchanged binary body.
        edited = ordinary | {base + ".xml": obj("Form", "Main", 12, props="<Comment>new</Comment>")}
        self.assert_transfer(ordinary, edited, database=True, only={base + ".xml"}, baseline={})
        purpose = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"
        ext = catalog() | {CONFIG: obj("Configuration", "Sample", 1, "<Catalog>Items</Catalog>", purpose)}
        minimal = catalog("<Form>Main</Form>") | {
            CONFIG: ext[CONFIG],
            base + ".xml": obj("Form", "Main", 12, props="<ObjectBelonging>Adopted</ObjectBelonging>"
                                                         "<FormType>Managed</FormType>"),
            base + "/Ext/Form.xml": b'<Form><AutoCommandBar id="-1"/><Attributes/><BaseForm/></Form>'}
        self.assert_transfer(ext, minimal, kind="extension")

    def test_rule_origin(self):
        for mode, label in ((0, "Обе стороны"), (1, "База"), (2, "Проект")):
            review = self.compare(catalog() | {RULES: rules(1)}, catalog() | {RULES: rules(2)},
                                  database=True, baseline={RULES: sha256(rules(mode)).hexdigest()})
            self.assertEqual([row["origin"] for row in review.rows if row.get("rule")], [label])

    def test_locked_dependency(self):
        attr = member("Attribute", "Code", 3)
        support = {RULES: rules(1, [(0, 3, 3), (0, 12, 12)])}
        review = self.compare(catalog(attr) | support,
                              catalog(attr + member("Command", "Run", 5)) | {MODULE: b"// run"} | support)
        module = next(r for r in review.rows if r["file"] == MODULE)
        self.assertTrue(module["locked"])
        self.assertRegex(module["reason"], "Состав и порядок.*поддержк.*Code")
        self.assertEqual(review.apply(available(review)), 0)
        self.assertFalse((self.root / MODULE).exists())

        review = self.compare(catalog(props=EMPTY) | support,
                              form() | catalog("<Form>Main</Form>", DEFAULT) | support)
        assignment = next(r for r in review.rows if r["path"][-1] == "Форма объекта")
        self.assertRegex(assignment["reason"], "Main.*поддержк")
        self.assertEqual(review.apply(available(review)), 0)
        self.assertEqual((self.root / OWNER).read_bytes(), catalog(props=EMPTY)[OWNER])

    def test_locked_removal(self):
        attr = member("Attribute", "Code", 3)
        full = form() | catalog(attr + member("Command", "Run", 5) + "<Form>Main</Form>", DEFAULT)
        full[MODULE] = b"// run"
        empty = {CONFIG: obj("Configuration", "Sample", 1)}
        for target, locked, name in ((empty, 2, "Items"), (empty, 12, "Main"),
                                     (catalog(attr, EMPTY), 3, "Code"), (catalog(attr, EMPTY), 12, "Main")):
            support = {RULES: rules(int(locked != 2), [(0, locked, locked)] if locked != 2 else [])}
            for left, right in ((full, target), (target, full)):
                for lang in ("ru", "en"):
                    with self.subTest(locked=locked, lang=lang, remove=left is full), language.using(lang):
                        review = self.compare(left | support, right | support)
                        self.assertTrue(review.rows)
                        for row in review.rows:
                            if row["locked"]:
                                self.assertIn(name, row["reason"])
                                if lang == "en":
                                    self.assertNotRegex(row["reason"], "[А-Яа-я]")
                        self.assertTrue(any(r["locked"] for r in review.rows))
                        review.apply(available(review))
                        result = self.files()
                        self.assertFalse(damage(result) - damage(left))
                        if target is empty:
                            self.assertEqual(result, left)
                        elif locked == 3:
                            self.assertEqual(result.get(MODULE), left.get(MODULE))
                        else:
                            self.assertEqual(result.get(MODULE), right.get(MODULE))
                            self.assertEqual("Catalogs/Items/Forms/Main.xml" in result, left is full)

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()
                and not p.relative_to(self.root).parts[0].startswith(".") and p != self.root / RULES}

    def test_default_switch(self):
        a = form() | catalog("<Form>Main</Form>", DEFAULT)
        b = form(form_name="New") | catalog("<Form>New</Form>", DEFAULT.replace("Main", "New"))
        b["Catalogs/Items/Forms/New.xml"] = obj("Form", "New", 13)
        for left, right in ((a, b), (b, a)):
            review = self.compare(left, right)
            self.assertEqual(len(review.groups), 3)
            review.apply(available(review))
            self.assertFalse(review.warnings)
        both = a | b | catalog("<Form>Main</Form><Form>New</Form>", DEFAULT)
        review = self.compare(both, both | catalog("<Form>Main</Form><Form>New</Form>", EMPTY))
        self.assertEqual(review.apply(available(review)), 1)
        self.assertFalse(review.warnings)

    def test_independent_defaults(self):
        for kind, prop, label in (("Form", "DefaultObjectForm", "Форма объекта"),
                                  ("CommonForm", "DefaultReportForm", "Основная форма отчёта"),
                                  ("Language", "DefaultLanguage", "Основной язык")):
            left, right, first, second = switch(kind, prop)
            for mode in (0, 1):
                with self.subTest(kind=kind, mode=mode):
                    support = {RULES: rules(1, [(mode, 12, 12)])}
                    review = self.compare(left | support, right | support)
                    assignment = next(r for r in review.rows if r["path"][-1] == label)
                    old = next(r for r in review.rows if r["file"] == first)
                    new = next(r for r in review.rows if r["file"] == second)
                    self.assertEqual(old["locked"], not mode)
                    self.assertFalse(assignment["locked"] or new["locked"])
                    with self.assertRaises(ValueError):
                        review.selection(review.members(old))
                    with self.assertRaisesRegex(ValueError, "Отметьте"):
                        review.selection([assignment["id"]])
                    review.selection(review.members(new))
                    review.apply(review.members(new) + [assignment["id"]])
                    files = self.files()
                    self.assertFalse(damage(files))
                    self.assertIn(first, files)
                    self.assertIn(second, files)
                    self.assertIn(b".New<", files[OWNER if kind == "Form" else CONFIG])
            support = {RULES: rules(1, [(0, 13, 13)])}
            review = self.compare(left | support, right | support)
            self.assertFalse(available(review))

    def test_partial_and_unknown(self):
        for left, right in incomplete():
            for scope in (None, left.keys() | right.keys(), left.keys() ^ right.keys()):
                if not scope and scope is not None:
                    continue
                with self.subTest(files=list(right), scope=scope):
                    review = self.compare(left, right, only=scope, database=scope is not None, baseline={})
                    self.assertTrue(review.rows)
                    for row in review.rows:
                        self.assertTrue(row["locked"], row)
                        if b"<Future>" in left[CONFIG] + right[CONFIG]:
                            self.assertIn("Неизвестный вид метаданных", row["reason"])
                        else:
                            self.assertRegex(row["reason"], "В источнике нет (описания объекта|записи об объекте)")
                    self.assertEqual(review.apply(available(review)), 0)
                    self.assertEqual(self.files(), left)
                    with self.assertRaises(ValueError):
                        review.apply([0])

    def test_order_and_identity(self):
        for left, right in reordered():
            review = self.compare(left, right)
            row = next(r for r in review.rows if r["path"][-1] == "Порядок")
            self.assertNotIn("group", row)
            for r in review.rows:
                if r["file"] != CONFIG:
                    self.assertEqual(len(review.members(r)), 2)
            if row["locked"]:
                self.assertFalse(available(review))
                continue
            review.apply([row["id"]])
            self.assertEqual(self.files().keys(), left.keys())
            self.assertFalse(damage(self.files()))
            self.assertLess(self.files()[CONFIG].index(b">Y<"), self.files()[CONFIG].index(b">X<"))
            review = self.compare(left, right)
            new = next(r for r in review.rows if r["file"] == "Catalogs/New.xml")
            review.apply(review.members(new))
            self.assertTrue(left.keys() <= self.files().keys())
            self.assertLess(self.files()[CONFIG].index(b">X<"), self.files()[CONFIG].index(b">Y<"))

    def test_linear_response(self):
        from types import SimpleNamespace
        from merge_support import link_choices
        rows = [dict(id=i) for i in range(20000)]
        groups = []
        link_choices([SimpleNamespace(locked=False)] * len(rows), rows, [list(range(len(rows)))], groups, [])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["members"], list(range(len(rows))))
        self.assertTrue(all(r == dict(id=r["id"], group=0) for r in rows))
        data = json.dumps(dict(rows=rows, groups=groups))
        self.assertLess(len(data), 40 * len(rows))
        print("20,000 rows, one group,", len(data), "bytes")

    def test_existing_damage(self):
        defined = catalog(member("Command", "Run", 5)) | {MODULE: b"// run"}
        orphan = catalog() | {MODULE: b"// run"}
        assigned = form() | catalog("<Form>Main</Form>", DEFAULT)
        for left, right in (
            (defined, orphan),
            (defined, {CONFIG: obj("Configuration", "Sample", 1), MODULE: b"// run"}),
            (catalog(), orphan),
            (assigned, catalog(props=DEFAULT)),
            (catalog(props=EMPTY), catalog(props=DEFAULT)),
        ):
            review = self.compare(left, right)
            self.assertEqual(review.apply(available(review)), 0)
            self.assertTrue(all(r["locked"] and r["reason"] for r in review.rows))
        unlisted = form() | catalog(props=EMPTY)
        review = self.compare(unlisted, unlisted | catalog(props=DEFAULT))
        self.assertTrue(review.rows[0]["locked"])
        self.assertIn("нет записи об объекте", review.rows[0]["reason"])
        for right in (orphan | {MODULE: b"// edit"}, catalog(props="<Comment>new</Comment>") | {MODULE: b"// run"}):
            review = self.compare(orphan, right)
            self.assertEqual(review.apply(available(review)), 1)
            self.assertIn("Run", " ".join(review.warnings))

    def test_command_rename(self):
        new = MODULE.replace("/Run/", "/Go/")
        left = catalog(member("Command", "Run", 5), "<Comment/>") | {MODULE: b"// run"}
        right = catalog(member("Command", "Go", 5), "<Comment>new</Comment>") | {new: b"// go"}
        review = self.compare(left, right)
        ids = [r["id"] for r in review.rows if r["file"] != OWNER or r["path"][-1] == "Имя"]
        self.assertEqual(len(ids), 3)
        for i in ids:
            self.assertEqual(review.members(review.rows[i]), ids)
            with self.assertRaisesRegex(ValueError, "связанные"):
                review.apply([j for j in ids if j != i])
        self.assertEqual(review.apply(ids), 3)
        self.assertFalse((self.root / MODULE).exists())
        self.assertEqual((self.root / new).read_bytes(), right[new])
        self.assertEqual((self.root / OWNER).read_bytes(), left[OWNER].replace(b"Run", b"Go"))

    def test_command_name_swap(self):
        other = MODULE.replace("/Run/", "/Go/")
        left = catalog(member("Command", "Run", 5) + member("Command", "Go", 6)) | {MODULE: b"run", other: b"go"}
        right = catalog(member("Command", "Go", 5) + member("Command", "Run", 6)) | {MODULE: b"go", other: b"run"}
        review = self.compare(left, right)
        self.assertEqual(len(available(review)), 4)
        self.assertTrue(all(review.members(row) == available(review) for row in review.rows))
        review.apply(review.members(review.rows[0]))
        self.assertTrue(all((self.root / k).read_bytes() == v for k, v in right.items()))

    def test_supplier_command_rename(self):
        new = MODULE.replace("/Run/", "/Go/")
        left = catalog(member("Command", "Run", 5)) | {MODULE: b"// run", RULES: rules(1, [(1, 5, 15)])}
        right = catalog(member("Command", "Go", 15)) | {new: b"// go"}
        review = self.compare(left, right, supplier=True)
        ids = available(review)
        self.assertEqual(len(ids), 3)
        self.assertTrue(all(review.members(review.rows[i]) == ids for i in ids))
        review.apply(ids)
        self.assertEqual((self.root / OWNER).read_bytes(), left[OWNER].replace(b"Run", b"Go"))
        self.assertEqual((self.root / new).read_bytes(), right[new])
        self.assertFalse((self.root / MODULE).exists())

    def test_database_description(self):
        support = {RULES: rules(0, [(0, 5, 5)])}
        right = catalog(member("Command", "Run", 5)) | {MODULE: b"// run"}
        review = self.compare(catalog() | support, right | support, database=True)
        self.assertEqual(len(available(review)), 2)
        with patch("metadata_merge.commit") as commit:
            with self.assertRaisesRegex(ValueError, 'Run.*"Описание"'):
                review.apply([r["id"] for r in review.rows if r["file"] == MODULE])
            commit.assert_not_called()
        self.assertEqual(review.apply(available(review)), 2)

    def test_supplier_members(self):
        def children(offset):
            fields = "".join(member(k, k, i + offset) for i, k in enumerate(
                ("Dimension", "Resource", "EnumValue", "Command"), 3))
            column = member("Attribute", "Column", 8 + offset)
            return fields + member("TabularSection", "Lines", 7 + offset, f"<ChildObjects>{column}</ChildObjects>")

        extra = member("Attribute", "Extra", 9)
        support = rules(1, [(1, i, i + 10) for i in range(3, 9)])
        review = self.compare(catalog(children(0)) | {RULES: support}, catalog(children(10) + extra), supplier=True)
        self.assertEqual(review.apply(available(review)), 1)
        self.assertEqual((self.root / OWNER).read_bytes(), catalog(children(0) + extra)[OWNER])

    def test_all_available(self):
        for case, (left, right) in enumerate(transfers()):
            existing = damage(left)
            same_root = ET.fromstring(left[CONFIG])[0].get("uuid") == ET.fromstring(right[CONFIG])[0].get("uuid")
            for bits in product((0, 1), repeat=5):
                root, owner, *children = bits
                support = {RULES: rules(owner, [(m, n, n) for m, n in zip(children, (3, 5, 12))], root)}
                with self.subTest(case=case, modes=bits):
                    try:
                        review = self.compare(left | support, right | support)
                        ids = available(review)
                        self.assertEqual(review.apply(ids), len({review.rows[i]["file"] for i in ids}))
                        result = self.files()
                        self.assertFalse(damage(result) - existing)
                        if not ids:
                            self.assertEqual(result, left)
                        if all(bits) and same_root and not existing and not damage(right):
                            self.assertEqual(content(result), content(right))
                    finally:
                        self.doCleanups()


def switch(kind, prop):
    def side(name, n):
        if kind == "Form":
            key = f"Catalogs/Items/Forms/{name}.xml"
            files = form(form_name=name) | catalog(f"<Form>{name}</Form>", DEFAULT.replace("Main", name))
        else:
            key = f"{kind}s/{name}.xml"
            files = {CONFIG: obj("Configuration", "Sample", 1, f"<{kind}>{name}</{kind}>",
                                 f"<{prop}>{kind}.{name}</{prop}>")}
            if kind == "CommonForm":
                files[f"CommonForms/{name}/Ext/Form.xml"] = b"<Form/>"
        return files | {key: obj(kind, name, n)}, key

    left, first = side("Main", 12)
    right, second = side("New", 13)
    return left, right, first, second


def incomplete():
    template = catalog("<Template>Print</Template>")
    yield template | {"Catalogs/Items/Templates/Print.xml": obj("Template", "Print", 23),
                      "Catalogs/Items/Templates/Print/Ext/Template.bin": b"data"}, template
    full = form() | catalog("<Form>Main</Form>", DEFAULT)
    yield full, {CONFIG: full[CONFIG]}
    yield full, {k: v for k, v in full.items() if "/Forms/" not in k}
    yield catalog(), {CONFIG: obj("Configuration", "Sample", 1, "<Catalog>Items</Catalog><Catalog>New</Catalog>"),
                      OWNER: catalog()[OWNER]}
    yield catalog(), catalog() | {CONFIG: obj("Configuration", "Sample", 1)}
    unknown = {CONFIG: obj("Configuration", "Sample", 1, "<Future>Next</Future>")}
    empty = {CONFIG: obj("Configuration", "Sample", 1)}
    yield empty, unknown
    yield unknown, empty


def reordered():
    def side(names, n):
        return {CONFIG: obj("Configuration", "Sample", n, "".join(f"<Catalog>{k}</Catalog>" for k in names)),
                **{f"Catalogs/{k}.xml": obj("Catalog", k, i) for i, k in enumerate(("X", "Y", "Old", "New"), 20)
                   if k in names}}
    for n in (1, 10):
        yield side(["X", "Y", "Old"], 1), side(["Y", "New", "X"], n)


def transfers():
    def sample(owner, command, form_name, *, module, descriptor, assigned):
        children = member("Attribute", "Code", 3)
        if command:
            children += member("Command", command, 5)
        if form_name:
            children += f"<Form>{form_name}</Form>"
        default = DEFAULT.replace("Items", owner).replace("Main", assigned) if assigned else EMPTY
        files = catalog(children, default, owner)
        if module:
            files[MODULE.replace("Items", owner).replace("Run", module)] = b"// run"
        if descriptor:
            files.update({k: v for k, v in form(owner, descriptor).items() if "/Forms/" in k})
        return files

    def intact(owner, command, form_name):
        if not owner:
            return {CONFIG: obj("Configuration", "Sample", 1)}
        return sample(owner, command, form_name, module=command, descriptor=form_name, assigned=form_name)

    def moves(old, new):
        return (("", ""), ("", old), (old, ""), (old, old), (old, new))

    for owner, command, form_name in product(moves("Items", "Goods")[1:], moves("Run", "Go"), moves("Main", "Entry")):
        if not owner[0] and (command[0] or form_name[0]) or not owner[1] and (command[1] or form_name[1]):
            continue
        yield tuple(intact(*side) for side in zip(owner, command, form_name))

    yield from incomplete()
    full = form() | catalog("<Form>Main</Form>", DEFAULT)
    yield full | {"Catalogs/Items/Forms/Main/Ext/Form/Module.bsl": b"// code"}, full
    yield full, {k: v for k, v in full.items() if "/Ext/" not in k}
    yield from reordered()
    for kind, prop in (("Form", "DefaultObjectForm"), ("CommonForm", "DefaultReportForm"), ("Language", "DefaultLanguage")):
        yield switch(kind, prop)[:2]

    def damaged(command, module, entry, descriptor, assigned):
        return sample("Items", "Run" * command, "Main" * entry, module="Run" * module,
                      descriptor="Main" * descriptor, assigned="Main" * assigned)

    for flags in product((False, True), repeat=5):
        yield damaged(*flags), damaged(*(not v for v in flags))


def content(files):
    return {k: b"".join(v.split()) if k.endswith(".xml") else v for k, v in files.items()}


def damage(files):
    # Derive the required files from the result itself, independently of the comparison rows.
    expected, assigned, ids = {CONFIG}, set(), Counter()
    for rel, raw in files.items():
        if not rel.endswith(".xml") or "/Ext/" in rel:
            continue
        obj = ET.fromstring(raw)[0]
        ids.update(node.get("uuid") for node in obj.iter() if node.get("uuid"))
        base = rel[:-4]
        if obj.tag in ("Form", "CommonForm") and obj.findtext("Properties/FormType", "Managed") == "Managed":
            if base + "/Ext/Form.bin" not in files:
                expected.add(base + "/Ext/Form.xml")
        for item in obj.findall("ChildObjects/*"):
            if item.tag in ("Catalog", "Future", "Language", "CommonForm"):
                expected.add(f"{item.tag}s/{item.text}.xml")
            elif item.tag in ("Form", "Template"):
                expected.add(f"{base}/{item.tag}s/{item.text}.xml")
            elif item.tag == "Command":
                name = item.findtext("Properties/Name")
                module = f"{base}/Commands/{name}/Ext/CommandModule.bsl"
                if module in files:
                    expected.add(module)
        for prop in obj.findall("Properties/*"):
            if prop.tag.startswith("Default") and prop.text:
                target = prop.text.split(".")
                assigned.add(f"{target[0]}s/{target[-1]}.xml" if rel == CONFIG else f"{base}/Forms/{target[-1]}.xml")
    for rel in files:
        folder, inside, _ = rel.partition("/Ext/")
        if inside and "/Commands/" not in folder and folder + ".xml" in files:
            expected.add(rel)
    return ({("missing", k) for k in expected - files.keys()} |
            {("orphan", k) for k in files.keys() - expected} |
            {("assignment", k) for k in assigned if k not in files or k not in expected} |
            {("duplicate", k) for k, n in ids.items() if n > 1})
