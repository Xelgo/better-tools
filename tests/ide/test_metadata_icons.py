"""Coverage of metadata kinds and Lucide theme colors in the navigator."""
from pathlib import Path
import re
import sys
import unittest

ONEC = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(ONEC))
from object_kinds import LABELS


class MetadataIcons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        registry = (ONEC / "web/icons.js").read_text("utf8")
        registry = registry[registry.index("const icons = {") : registry.index("const aliases = {")]
        cls.icons = {kind: (symbol, color or "accent") for kind, symbol, color in re.findall(
            r'^    "?([\w-]+)"?: \["([\w-]+)"(?:, "([\w-]+)")?\],$', registry, re.M)}

    def test_kinds(self):
        self.assertEqual(set(LABELS) - self.icons.keys(), set())
        self.assertEqual(self.icons["Configuration"], ("boxes", "accent"))
        self.assertEqual(self.icons["Extension"], ("puzzle", "accent"))
        self.assertEqual(self.icons["Catalog"], ("book-open", "tree-purple"))
        self.assertEqual(self.icons["Document"], ("file-text", "green"))
        self.assertEqual(self.icons["General"], ("blocks", "tree-rose"))

    def test_no_global_styles_on_icons(self):
        classes = set()
        for path in (ONEC / "web").glob("*.css"):
            css = re.sub(r"/\*.*?\*/", "", path.read_text("utf8"), flags=re.S)
            # Commas inside :is(...) separate arguments of a scoped selector.
            css = re.sub(r"\([^()]*\)", "", css)
            classes.update(re.findall(r"(?:^|[{},])\s*\.([\w-]+)(?=\s*[{,])", css))
        self.assertEqual(classes.intersection(self.icons), set())

    def test_themes(self):
        css = "".join((ONEC / "web" / name).read_text("utf8") for name in ("ide.css", "workspace.css"))
        for color in {color for _, color in self.icons.values()}:
            self.assertGreaterEqual(css.count("--" + color + ":"), 2, color)


if __name__ == "__main__":
    unittest.main()
