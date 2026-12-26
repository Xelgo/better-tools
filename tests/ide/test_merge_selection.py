"""Partial selections in disposable Designer exports."""

import sys
import unittest
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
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


def rules(mode, members=((1, 3, 4),)):
    items = "".join(f"{m},0,{uid(i)},{uid(j)}," for m, i, j in members)
    return (f'{{6,0,1,{uid(1)},0,{uid(1)},"","","Sample",{2 + len(members)},1,0,{uid(1)},{uid(1)},'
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
                self.assertEqual(row.get("linked"), ids)
            with self.assertRaisesRegex(ValueError, "связанные"):
                review.apply(ids[1:])
            review.apply(ids)
            self.assertFalse((self.root / "Catalogs/Items/Forms/Main.xml").exists())
            self.assertTrue(all((self.root / rel).exists() for rel in other))

        review = self.compare(form(), form("Goods", n=3))
        review.apply([r["id"] for r in review.rows if "Goods" in r["path"]])
        self.assertTrue((self.root / OWNER).exists())
        self.assertTrue((self.root / "Catalogs/Goods.xml").exists())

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
            ids = [r["id"] for r in review.rows if ("Свойства" in r["path"]) == add]
            with patch("metadata_merge.commit") as commit:
                with self.assertRaisesRegex(ValueError, "Main.*" + ("Отметьте" if add else label)):
                    review.apply(ids)
                commit.assert_not_called()
            if add:
                review.apply([r["id"] for r in review.rows if r["path"][-1] != label])
                self.assertTrue(all((self.root / rel).exists() for rel in after))
            else:
                review.apply([r["id"] for r in review.rows])
                self.assertFalse(any((self.root / rel).exists() for rel in after.keys() - before.keys()))

    def test_configuration_defaults(self):
        for key, kind, label in (("DefaultLanguage", "Language", "Основной язык"),
                                 ("DefaultReportForm", "CommonForm", "Основная форма отчёта")):
            before = {CONFIG: obj("Configuration", "Sample", 1, props=f"<{key}/>")}
            after = {CONFIG: obj("Configuration", "Sample", 1, f"<{kind}>Main</{kind}>",
                                 f"<{key}>{kind}.Main</{key}>"), f"{kind}s/Main.xml": obj(kind, "Main", 2)}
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
            with patch("metadata_merge.commit") as commit:
                with self.assertRaisesRegex(ValueError, "Run.*" + missing):
                    review.apply([r["id"] for r in review.rows if r["file"] == (MODULE if MODULE in right else OWNER)])
                commit.assert_not_called()
            self.assertEqual(review.apply([0, 1]), 2)
        review = self.compare(catalog(), full)
        self.assertEqual(review.apply([r["id"] for r in review.rows if r["file"] == OWNER]), 1)
        self.assertEqual((self.root / OWNER).read_bytes(), command[OWNER])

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
        self.assertRegex(review.rows[available(review)[0]]["warning"], "Main.*поддержк.*Снимите.*Форма объекта")
        self.assertEqual(review.apply(available(review)), 1)
        self.assertRegex(" ".join(review.warnings), "Main.*поддержк")

    def test_existing_damage(self):
        defined = catalog(member("Command", "Run", 5)) | {MODULE: b"// run"}
        orphan = catalog() | {MODULE: b"// run"}
        assigned = form() | catalog("<Form>Main</Form>", DEFAULT)
        for left, right, name in (
            (defined, orphan, "Run"),
            (defined, {CONFIG: obj("Configuration", "Sample", 1), MODULE: b"// run"}, "Run"),
            (catalog(), orphan, "Run"),
            (orphan, catalog() | {MODULE: b"// edit"}, "Run"),
            (orphan, catalog(props="<Comment>new</Comment>") | {MODULE: b"// run"}, "Run"),
            (assigned, catalog(props=DEFAULT), "Main"),
            (catalog(props=EMPTY), catalog(props=DEFAULT), "Main"),
        ):
            review = self.compare(left, right)
            review.apply(available(review))
            self.assertIn(name, " ".join(review.warnings))
            self.assertTrue(all((self.root / rel).read_bytes() == data for rel, data in right.items() if rel != CONFIG))
            self.assertFalse(any((self.root / rel).exists() for rel in left.keys() - right.keys()))

        # A composition change unrelated to the orphan cannot fix it.
        review = self.compare(catalog(), catalog(member("Attribute", "Extra", 8)) | {MODULE: b"// run"})
        self.assertEqual(review.apply([r["id"] for r in review.rows if r["file"] == MODULE]), 1)
        self.assertIn("Run", " ".join(review.warnings))

    def test_command_rename(self):
        new = MODULE.replace("/Run/", "/Go/")
        left = catalog(member("Command", "Run", 5), "<Comment/>") | {MODULE: b"// run"}
        right = catalog(member("Command", "Go", 5), "<Comment>new</Comment>") | {new: b"// go"}
        review = self.compare(left, right)
        ids = [r["id"] for r in review.rows if r["file"] != OWNER or r["path"][-1] == "Имя"]
        self.assertEqual(len(ids), 3)
        for i in ids:
            self.assertEqual(review.rows[i].get("linked"), ids)
            with self.assertRaisesRegex(ValueError, "связанные"):
                review.apply([j for j in ids if j != i])
        self.assertEqual(review.apply(ids), 3)
        self.assertFalse((self.root / MODULE).exists())
        self.assertEqual((self.root / new).read_bytes(), right[new])
        self.assertEqual((self.root / OWNER).read_bytes(), left[OWNER].replace(b"Run", b"Go"))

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
        def sample(command, module, entry, descriptor, default):
            children = member("Attribute", "Code", 3)
            if command:
                children += member("Command", "Run", 5)
            if entry:
                children += "<Form>Main</Form>"
            files = catalog(children, DEFAULT if default else EMPTY)
            if module:
                files[MODULE] = b"// run"
            if descriptor:
                files.update({k: v for k, v in form().items() if "/Forms/" in k})
            return files

        for flags in product((False, True), repeat=5):
            for locked in ((), (3,), (5, 12), (2,)):
                with self.subTest(flags=flags, locked=locked):
                    support = {RULES: rules(1, [(0, i, i) for i in locked])} if locked else {}
                    left = sample(*flags) | support
                    right = sample(*(not v for v in flags)) | support
                    review = self.compare(left, right)
                    ids = available(review)
                    with patch("metadata_merge.commit") as commit:
                        self.assertEqual(review.apply(ids), len({review.rows[i]["file"] for i in ids}))
                        self.assertEqual(commit.called, bool(ids))
