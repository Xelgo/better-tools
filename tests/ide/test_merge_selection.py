"""Partial selections in disposable Designer exports."""

import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from metadata import Dump
from metadata_merge import CONFIG, RULES, Comparison

OWNER = "Catalogs/Items.xml"
MODULE = "Catalogs/Items/Commands/Run/Ext/CommandModule.bsl"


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


def rules(mode):
    return (f'{{6,0,1,{uid(1)},0,{uid(1)},"","","Sample",3,1,0,{uid(1)},{uid(1)},'
            f'{mode},0,{uid(2)},{uid(2)},1,0,{uid(3)},{uid(4)},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}').encode()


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
