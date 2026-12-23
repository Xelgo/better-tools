"""Every metadata kind has its own drawing, and the sprite holds nothing else."""

import re
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree

ONEC = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(ONEC))
from object_kinds import LABELS

SVG = "{http://www.w3.org/2000/svg}"
COLORS = {"none"} | {f"var(--icon-{name})" for name in ("main", "accent", "neutral", "paper")}


class MetadataIcons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        registry = (ONEC / "web/icons.js").read_text("utf8")
        registry = registry[registry.index("const icons = {") : registry.index("const aliases = {")]
        cls.drawn = dict(re.findall(r'^    "?([\w-]+)"?: "(\w+)",$', registry, re.M))
        cls.sprite = ElementTree.parse(ONEC / "web/metadata-icons.svg").getroot()

    def test_kinds(self):
        self.assertEqual(set(LABELS) - self.drawn.keys(), set())
        symbols = [symbol.get("id") for symbol in self.sprite]
        self.assertEqual(sorted(symbols), sorted(set(self.drawn.values())))
        for kind in ("Form", "Template", "Command", "Attribute"):
            self.assertEqual(self.drawn["Common" + kind], self.drawn[kind])
        self.assertEqual(self.drawn["CommonModule"], self.drawn["bsl"])

    def test_drawings(self):
        shapes = {}
        for symbol in self.sprite:
            with self.subTest(symbol.get("id")):
                self.assertEqual((symbol.tag, symbol.get("viewBox")), (SVG + "symbol", "0 0 16 16"))
                items = list(symbol.iter())[1:]
                self.assertTrue(items)
                for item in items:
                    self.assertIn(item.tag.removeprefix(SVG), {"g", "path", "rect", "circle", "ellipse", "line", "polygon", "polyline"})
                    # Colors only from the theme, no styles, links or handlers.
                    self.assertFalse([name for name in item.keys() if name in ("style", "id", "class") or name.startswith("on") or "href" in name])
                    self.assertLessEqual({item.get(name, "none") for name in ("fill", "stroke")}, COLORS)
                shape = str([(item.tag, sorted(item.items())) for item in items])
                self.assertNotIn(shape, shapes, "The same drawing as " + shapes.get(shape, ""))
                shapes[shape] = symbol.get("id")

    def test_themes(self):
        css = (ONEC / "web/ide.css").read_text("utf8")
        for name in COLORS - {"none"}:
            self.assertEqual(css.count(name[4:-1] + ":"), 2, name)


if __name__ == "__main__":
    unittest.main()
