"""External debugger scenarios with independent workspace and source paths."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from debug_http import DebugHTTP
from debug_modules import Modules, PROPERTIES
from project_setup import external_xml
from storage import runtime, temporary_directory, workspace_scope, project_data


class ExternalDebug(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(temporary_directory())).resolve()
        self.projects = []
        self.area = self.root / "area"
        self.ws = SimpleNamespace(runtime=runtime(self.area), file=self.area / "settings/state.json",
                                  state={"projects": self.projects})
        self.enterContext(workspace_scope(self.ws))

    def member(self, key, kind="processor", owner="main", direct=False):
        folder = self.root / key
        src = folder / "Новый файл" / "Новый файл.xml"
        src.parent.mkdir(parents=True)
        src.write_text(self.descriptor or external_xml(kind, src.stem), encoding="utf-8-sig")
        member = dict(id=key, kind="external", path=str(src), owner=owner)
        self.projects.append(member)
        if direct:
            folder = project_data(src)
        else:
            member["externalFolder"] = key + "group"
            self.projects.append(dict(id=member["externalFolder"], kind="externalFolder", path=str(folder), owner=owner))
        output = folder / "bin" / (src.stem + (".epf" if kind == "processor" else ".erf"))
        output.parent.mkdir(parents=True)
        output.write_bytes(b"test")
        paths = []
        for suffix in ["Ext/ObjectModule.bsl", "Forms/Test/Ext/Form/Module.bsl"]:
            module = src.with_suffix("") / suffix
            module.parent.mkdir(parents=True)
            module.write_text("A = 1;", encoding="utf-8")
            paths.append("@" + key + "/" + module.relative_to(src.parent).as_posix())
        (src.with_suffix("") / "Forms/Test.xml").write_text(f'<MetaDataObject><Form uuid="{self.form}"/></MetaDataObject>')
        return paths, output

    descriptor = ""
    form = str(uuid4())

    def wire(self, modules, paths):
        client = DebugHTTP("http://localhost:1111", "test")
        client.send = Mock()
        client.breakpoints(modules.points([dict(path=p, enabled=True, line=1, condition="") for p in paths]))
        return [{el.tag.split(":")[-1]: el.text for el in node}
                for node in client.send.call_args.args[1].iter("bp:id")]

    def test_wire_and_reverse_lookup(self):
        for kind in ("processor", "report"):
            paths, output = self.member(kind, kind, direct=kind == "report")
            modules = Modules("main", self.projects)
            ids = self.wire(modules, paths)
            self.assertEqual(len(ids), 2)
            self.assertEqual(ids[1]["objectID"], self.form)
            self.assertEqual(ids[1]["extId"], "1")
            self.assertEqual(ids[0]["propertyID"], PROPERTIES["ObjectModule"])
            for path, fields in zip(paths, ids):
                self.assertEqual(fields["type"], "ExtMDModule")
                self.assertEqual(fields["URL"], "file://" + output.as_posix())
                frame = ET.Element("moduleID")
                for k, v in fields.items():
                    ET.SubElement(frame, k).text = v
                self.assertEqual(Modules("main", self.projects).resolve(frame), path)
                frame.find("version").text = "a" * 40
                frame.find("URL").text = output.as_uri()
                self.assertEqual(modules.resolve(frame), path)
                self.assertEqual(self.wire(modules, [path])[0]["version"], "a" * 40)
                modules.rebuilt(kind)
                self.assertEqual(self.wire(modules, [path])[0]["version"], "0" * 40)

    def test_duplicate_uuid_and_unrelated_base(self):
        self.descriptor = external_xml("processor", "Demo")
        paths, output = self.member("one")
        copies, _ = self.member("two")
        other, _ = self.member("three", owner="other")
        modules = Modules("main", self.projects)
        self.assertEqual(len(self.wire(modules, paths + copies + other)), 4)
        frame = ET.fromstring(f"<id><type>ExtMDModule</type><objectID>{self.form}</objectID>"
                              f"<propertyID>{PROPERTIES['Form/Module']}</propertyID></id>")
        self.assertEqual(modules.resolve(frame), "")
        ET.SubElement(frame, "URL").text = output.as_uri()
        self.assertEqual(modules.resolve(frame), paths[1])
        frame.find("type").text = "ConfigModule"
        self.assertEqual(modules.resolve(frame), "")


if __name__ == "__main__":
    unittest.main()
