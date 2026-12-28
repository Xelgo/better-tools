"""Configuration.xml is shared by all form previews in one dump."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, project, write
from app import Dump, document


class FormConfiguration(unittest.TestCase):
    def test_one_read_per_revision(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve() / "Проект"
        data = project(root, '<LabelDecoration name="Label" id="1"/>', "<Language>En</Language><Role>One</Role>")
        for lang in ("En", "De"):
            write(root, f"Languages/{lang}.xml", descriptor("Language", lang, properties=
                  f"<LanguageCode>{lang.lower()}</LanguageCode>"))
        dump = Dump(root)
        config = root / "Configuration.xml"
        rel = data["path"] + "/Ext/Form.xml"
        raw = (root / rel).read_bytes()
        other = "CommonForms/Second/Ext/Form.xml"
        write(root, other, '<Form version="2.20"><ChildItems><LabelDecoration name="B" id="2"/></ChildItems></Form>')

        def check(lang, role):
            for path in (rel, other):
                doc = document(dump, path, raw if path == rel else (root / path).read_bytes())
                self.assertEqual(doc["titleLanguages"], {lang.lower(): lang})
                self.assertEqual(doc["visibilityRoles"], [role])

        with patch.object(ElementTree, "parse", wraps=ElementTree.parse) as parse:
            check("En", "One")
            self.assertEqual(sum(call.args[0] == config for call in parse.call_args_list), 1)
            # Внешний редактор заменил файл, сохранив размер и время изменения.
            changed = config.with_suffix(".new")
            changed.write_bytes(config.read_bytes().replace(b">En<", b">De<").replace(b">One<", b">Two<"))
            info = config.stat()
            os.utime(changed, ns=(info.st_atime_ns, info.st_mtime_ns))
            changed.replace(config)
            check("De", "Two")
            self.assertEqual(sum(call.args[0] == config for call in parse.call_args_list), 2)
