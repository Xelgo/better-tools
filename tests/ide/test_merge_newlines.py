"""A part of a description that the comparison transfers takes the line endings of the project file #215."""

import os
import subprocess
import sys
import unittest
from codecs import BOM_UTF8
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from metadata import Dump
from metadata_merge import Comparison, line_endings
from projects import Workspace

LF, CRLF = "\n", "\r\n"
CONFIG, GOODS, STORES, PRICES = ("Configuration.xml", "Catalogs/Товары.xml", "Catalogs/Склады.xml",
                                 "Catalogs/Цены.xml")
MODULE = "Catalogs/Товары/Ext/ObjectModule.bsl"
FORM = "Catalogs/Склады/Forms/Список"


def uid(number):
    return f"{number:08}-1111-1111-1111-111111111111"


def description(kind, number, name, properties="", children=None):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<MetaDataObject>", f'\t<{kind} uuid="{uid(number)}">',
             "\t\t<Properties>", f"\t\t\t<Name>{name}</Name>", properties, "\t\t</Properties>"]
    if children is not None:
        lines += ["\t\t<ChildObjects>", *("\t\t\t" + item for item in children), "\t\t</ChildObjects>"]
    return "\n".join(line for line in [*lines, f"\t</{kind}>", "</MetaDataObject>"] if line)


def inline(kind, number, name):
    """An object that lives inside the description of its owner."""
    return (f'<{kind} uuid="{uid(number)}">\n\t\t\t\t<Properties>\n\t\t\t\t\t<Name>{name}</Name>\n'
            f"\t\t\t\t</Properties>\n\t\t\t</{kind}>")


def goods(synonym, comment, command):
    return description("Catalog", 2, "Товары",
                       "\t\t\t<Synonym>\n\t\t\t\t<item>\n\t\t\t\t\t<lang>ru</lang>\n"
                       f"\t\t\t\t\t<content>{synonym}</content>\n\t\t\t\t</item>\n\t\t\t</Synonym>\n"
                       f"\t\t\t<Comment>{comment}</Comment>",
                       [inline("Command", command, "Печать")])


def catalogs(*names):
    return [f"<Catalog>{name}</Catalog>" for name in names]


# A property, a value of several lines, a whole nested object, members added and removed.
OLD = {
    CONFIG: description("Configuration", 1, "Пример",
                        children=catalogs("Товары", "Склады", "Цены", "Старый")),
    GOODS: goods("Товары", "Первая\nвторая", 21),
    STORES: description("Catalog", 3, "Склады", children=[inline("Attribute", 31, "Адрес")]),
    PRICES: description("Catalog", 4, "Цены", children=[inline("Attribute", 41, "Убрать")]),
    "Catalogs/Старый.xml": description("Catalog", 5, "Старый"),
}
NEW = {
    CONFIG: description("Configuration", 1, "Пример",
                        children=catalogs("Товары", "Склады", "Цены", "Новый")),
    GOODS: goods("Номенклатура", "Первая\nдругая\nтретья", 22),
    STORES: description("Catalog", 3, "Склады",
                        children=[inline("Attribute", 31, "Адрес"), "<Form>Список</Form>"]),
    PRICES: description("Catalog", 4, "Цены", children=[inline("Attribute", 42, "Добавить")]),
    "Catalogs/Новый.xml": description("Catalog", 6, "Новый"),
    FORM + ".xml": description("Form", 7, "Список"),
    FORM + "/Ext/Form.xml": "<Form>\n\t<ChildItems/>\n</Form>",
}
CHANGED = OLD.keys() & NEW.keys()


def write(root, files):
    for rel, raw in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(raw)


def read(root):
    """Sources only: the workspace keeps backups of merged files in a dot folder of the project."""
    files = {path.relative_to(root): path for path in root.rglob("*") if path.suffix in (".xml", ".bsl")}
    return {rel.as_posix(): path.read_bytes() for rel, path in files.items()
            if not any(part.startswith(".") for part in rel.parts)}


def text(value, line, odd=None):
    """`odd` ends one line outside of everything that is transferred: a file that is already mixed."""
    value = value.replace("\n", line)
    return value if odd is None else value.replace("</Name>" + line, "</Name>" + odd, 1)


def transferred(value, line, incoming_line, odd=None):
    """The breaks inside of a value are a part of it and stay as in the source."""
    result = text(value, line, odd)
    start, end = result.find("<Comment>"), result.find("</Comment>")
    return result if start < 0 else result[:start] + result[start:end].replace(line, incoming_line) + result[end:]


class MergeNewlines(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.base / "profile")))

    def git(self, root, *args):
        return subprocess.check_output(
            ["git", "-C", root, "-c", "core.autocrlf=false", "-c", "user.name=Test",
             "-c", "user.email=test@example.org", *args], encoding="utf-8").strip()

    def merge(self, source, line, incoming_line, odd=None):
        """Compare in the window with a folder or a commit and take everything."""
        folder = self.base / f"{source} {len(list(self.base.iterdir()))}"
        root, other = folder / "project", folder / "other"
        # The project has BOM and ends with a new line, the source has neither.
        mine = {rel: BOM_UTF8 + (text(value, line, odd) + line).encode() for rel, value in OLD.items()}
        theirs = {rel: text(value, incoming_line).encode() for rel, value in NEW.items()}
        module = text("// Локальный\n// модуль\n// проекта\n// конец", line)
        mine[MODULE] = module.replace(line, odd or line, 1).encode()
        theirs[MODULE] = text("// Из источника", incoming_line).encode()
        if source == "git":
            write(root, theirs)
            self.git(root, "init", "-q")
            self.git(root, "add", ".")
            self.git(root, "commit", "-qm", "Источник")
            options = dict(commit=self.git(root, "rev-parse", "HEAD"))
            for rel in theirs.keys() - mine.keys():
                (root / rel).unlink()
        else:
            write(other, theirs)
            options = dict(path=str(other))
        write(root, mine)
        ws = Workspace(Dump(root), folder / "state/index.json")
        self.addCleanup(ws.close)

        def command(op, **params):
            return ws.change(dict(op=op, revision=ws.state["revision"], **params))

        view = command("compare", id="main", source=source, **options)
        module = next(row["id"] for row in view["rows"] if row["file"] == MODULE)
        command("merge", token=view["token"], selected=[row["id"] for row in view["rows"]], confirm=True,
                moduleResults=[dict(index=module, text="// Объединённый\n// модуль")])
        # Only the module that was merged by hand still differs from the source.
        rows = command("compare", id="main", source=source, **options)["rows"]
        self.assertEqual([row["file"] for row in rows], [MODULE])
        return read(root), theirs

    def check(self, source, line, incoming_line, odd=None):
        result, theirs = self.merge(source, line, incoming_line, odd)
        # Changed descriptions are those of the source with the breaks between tags of the project, BOM and end kept.
        expected = {rel: BOM_UTF8 + (transferred(NEW[rel], line, incoming_line, odd) + line).encode()
                    for rel in CHANGED}
        # A file that is added as a whole stays byte for byte.
        expected.update({rel: raw for rel, raw in theirs.items() if rel not in CHANGED})
        expected[MODULE] = text("// Объединённый\n// модуль", line).encode()
        self.assertEqual(result, expected)

    def test_project_endings(self):
        for source in ("folder", "git"):
            for line, incoming_line in ((LF, CRLF), (CRLF, LF)):
                with self.subTest(source=source, project=repr(line)):
                    self.check(source, line, incoming_line)

    def test_mixed_project_keeps_its_bytes(self):
        for line, odd in ((LF, CRLF), (CRLF, LF)):
            with self.subTest(prevailing=repr(line)):
                self.check("folder", line, odd, odd)

    def test_description_of_extension(self):
        """The base holds the same extension with another identity: its description comes from the base."""
        purpose = "\t\t\t<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>\n"

        def extension(number, comment, *names):
            return description("Configuration", number, "Дополнение",
                               f"{purpose}\t\t\t<Comment>{comment}</Comment>", catalogs(*names))

        old, new = extension(1, "Старый", "Товары"), extension(9, "Из\nбазы", "Товары", "Новый")
        catalog = description("Catalog", 2, "Товары")
        for index, (line, incoming_line) in enumerate(((LF, CRLF), (CRLF, LF))):
            with self.subTest(project=repr(line)):
                root, other = self.base / f"project {index}", self.base / f"base {index}"
                write(root, {CONFIG: text(old, line).encode(), GOODS: text(catalog, line).encode()})
                added = text(description("Catalog", 6, "Новый"), incoming_line).encode()
                write(other, {CONFIG: text(new, incoming_line).encode(),
                              GOODS: text(catalog, incoming_line).encode(), "Catalogs/Новый.xml": added})
                review = Comparison(1, "test")
                self.addCleanup(review.close)
                project = dict(id="main", label="Дополнение", path=str(root), kind="extension")
                review.compare(project, other, database=True)
                with patch("metadata_merge.line_endings", wraps=line_endings) as endings:
                    review.apply([row["id"] for row in review.rows])
                endings.assert_called_once()
                self.assertEqual((root / CONFIG).read_bytes(), transferred(new, line, incoming_line).encode())
                self.assertEqual((root / "Catalogs/Новый.xml").read_bytes(), added)


if __name__ == "__main__":
    unittest.main()
