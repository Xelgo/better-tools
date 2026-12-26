"""Copy a saved group through MCP. Set BETTERTOOLS_TEST_MCP_STDIO=1 to use the real SDK."""

from contextlib import contextmanager
from functools import partial
import os
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import name, project
from check_metadata_scenarios import APP, MCP
from form_resources import picture_path
from metadata import xml
from storage import is_service_path
from test_mcp_extension import configuration, support
from test_mcp_modules import McpArea, PURPOSE


COPY = "copy_form_group"
PICTURE = b"local header picture"


@contextmanager
def stdio(*target):
    with subprocess.Popen(["node", APP / "mcp.mjs", *target], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, encoding="utf8") as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
                raise


def sources(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and not is_service_path(path.relative_to(root))}


def form_item(node, child):
    return next(item for item in node["children"] if item["name"] == child)


def model(node):
    return ET.canonicalize(ET.tostring(node, encoding="unicode"), strip_text=True)


class McpCopyFormGroup(McpArea):
    def setUp(self):
        super().setUp()
        self.stdio = bool(os.environ.get("BETTERTOOLS_TEST_MCP_STDIO"))
        self.client = None

    def call(self, *calls):
        if not self.stdio:
            return super().call(*calls)
        if self.client is None:
            self.client = self.enterContext(stdio(self.origin, self.key))
        return [self.invoke(self.client, tool, **args) for tool, args in calls]

    def invoke(self, client, tool, **args):
        self.assertIn(tool, client.tools)
        result = client.request("tools/call", dict(name=tool, arguments=args))
        return {"error": result["content"][0]["text"]} if result.get("isError") else result["structuredContent"]

    def fixture(self, title, *, extension=False, attached=True):
        root = self.folder / title
        names = [name() for _ in range(5)]
        attributes = [name() for _ in names]
        fields = [f'<InputField name="{field}" id="{number}"><DataPath>{attribute}</DataPath>'
                  f'<ReadOnly>{str(number % 2 == 0).lower()}</ReadOnly>'
                  f'<ContextMenu name="{field}КонтекстноеМеню" id="{number + 20}"/></InputField>'
                  for number, (field, attribute) in enumerate(zip(names, attributes), 11)]
        fields[0] = fields[0].replace("<ContextMenu", "<HeaderPicture><xr:Abs>HeaderPicture.png</xr:Abs></HeaderPicture><ContextMenu")
        controls = ('<UsualGroup name="Данные" id="40"><ChildItems><UsualGroup name="Шапка" id="41">'
                    '<Group>Vertical</Group><ChildItems>' + "".join(fields[:3]) +
                    '<UsualGroup name="Подробности" id="42"><ChildItems>' + "".join(fields[3:]) +
                    '</ChildItems></UsualGroup></ChildItems></UsualGroup>'
                    '<UsualGroup name="Сосед" id="43"/></ChildItems></UsualGroup>')
        data = project(root, controls)
        properties = PURPOSE + "<NamePrefix>ТД_</NamePrefix>" if extension else ""
        configuration(root, title, properties)
        config = root / "Configuration.xml"
        config.write_bytes(config.read_bytes().replace(b"<ChildObjects></ChildObjects>",
                           f'<ChildObjects><Document>{data["doc"]}</Document></ChildObjects>'.encode()))
        rel = data["path"] + "/Ext/Form.xml"
        form = root / rel
        extra = "".join(f'<Attribute name="{key}" id="{index}"><Type><v8:Type>xs:string</v8:Type></Type></Attribute>'
                        for index, key in enumerate(attributes, 2))
        form.write_bytes(form.read_bytes().replace(b"</Attributes>", extra.encode() + b"</Attributes>"))
        picture = root / picture_path(rel, names[0], "HeaderPicture.png")
        picture.parent.mkdir(parents=True)
        picture.write_bytes(PICTURE)
        if attached and extension:
            self.attach("extension", root, owner="main")
        elif attached:
            self.attach("configuration", root)
        return root, form, f'Document.{data["doc"]}.Form.{data["form"]}', names, picture

    def exercise(self, fixture, call):
        root, form, form_path, names, picture = fixture
        call = partial(call, formPath=form_path)
        before = call("get_form_layout_snapshot")
        original = form_item(form_item(before, "Данные"), "Шапка")
        original_xml = xml(form).find(".//UsualGroup[@name='Шапка']")
        request = dict(element="Шапка", revision=before["revision"])
        original_files = sources(root)
        for change in (dict(parent=names[0]), dict(parent="Подробности"), dict(before=names[0]),
                       dict(element=names[0]), dict(revision="stale")):
            self.assertIn("error", call(COPY, **(request | change)))
            self.assertEqual(original_files, sources(root))

        copied = call(COPY, **request)
        self.assertEqual(copied.get("cleared"), [], copied)
        current = call("get_form_layout_snapshot")
        self.assertEqual(current["revision"], copied["revision"])
        self.assertNotEqual(current["revision"], before["revision"])
        children = form_item(current, "Данные")["children"]
        self.assertEqual([n["name"] for n in children], ["Шапка", copied["name"], "Сосед"])
        self.assertEqual(children[0], original)
        self.assertEqual(children[1]["ref"], copied["ref"])

        layout = xml(form)
        copy = layout.find(f'.//UsualGroup[@name="{copied["name"]}"]')
        self.assertEqual(model(original_xml), model(layout.find(".//UsualGroup[@name='Шапка']")))
        nodes = [node for node in layout.find("ChildItems").iter() if node.get("id")]
        for key in ("name", "id"):
            self.assertEqual(len(nodes), len({n.get(key).casefold() for n in nodes}))
        self.assertEqual(len(list(copy.iter("InputField"))), 5)
        self.assertEqual([n.tag for n in copy.find("ChildItems")], ["InputField"] * 3 + ["UsualGroup"])
        duplicate_fields = list(copy.iter("InputField"))
        new_picture = picture.parent.with_name(duplicate_fields[0].get("name")) / picture.name
        self.assertEqual(new_picture.read_bytes(), PICTURE)
        for source_node, copy_node in zip(original_xml.iter(), copy.iter(), strict=True):
            if copy_node.get("id"):
                self.assertNotEqual(copy_node.get("name"), source_node.get("name"))
                self.assertNotEqual(copy_node.get("id"), source_node.get("id"))
            self.assertEqual((copy_node.tag, (copy_node.text or "").strip()),
                             (source_node.tag, (source_node.text or "").strip()))
        saved = sources(root)
        self.assertIn("error", call(COPY, **request))
        self.assertEqual(sources(root), saved)

        removed = call("remove_form_elements", revision=current["revision"], refs=[copied["ref"]])
        after = call("get_form_layout_snapshot")
        self.assertEqual(after["revision"], removed["revision"])
        self.assertEqual(after["children"], before["children"])
        self.assertFalse(new_picture.exists())
        self.assertEqual(picture.read_bytes(), PICTURE)
        rel = str(form.relative_to(root))
        self.assertEqual(model(xml(form)), model(xml(original_files.pop(rel))))
        restored = sources(root)
        restored.pop(rel)
        self.assertEqual(restored, original_files)

        alternate = call(COPY, element="Шапка", parent="", before="Данные", revision=after["revision"])
        self.assertEqual(call("get_form_layout_snapshot")["children"][0]["ref"], alternate["ref"])

    def test_main_and_extension_outside_workspace(self):
        main = self.fixture("Основная")
        addon = self.fixture("Прокат", extension=True)
        for fixture in (main, addon):
            title = fixture[0].name
            with self.subTest(project=title):
                self.exercise(fixture, partial(self.ask, project=title))
                self.assertFalse((fixture[0] / ".metadata").exists())
                self.assertFalse((fixture[0] / ".build").exists())
        removed = list(self.ws.runtime.glob("projects/**/Removed/**/HeaderPicture.png"))
        self.assertEqual([path.read_bytes() for path in removed], [PICTURE, PICTURE])

    def test_direct_open(self):
        if not self.stdio:
            self.skipTest("Direct open starts a child reader through the real MCP SDK")
        fixture = self.fixture("Отдельная", attached=False)
        with stdio(fixture[0]) as client:
            guide = self.invoke(client, "get_tool_guide", toolName=COPY)
            self.assertIn("revision", guide["schema"]["required"])
            self.exercise(fixture, partial(self.invoke, client, projectName=fixture[0].name))

    def test_protected_and_borrowed_group(self):
        root, form, form_path, _, _ = self.fixture("Основная")
        addon = self.folder / "Прокат"
        configuration(addon, addon.name, PURPOSE + "<NamePrefix>ТД_</NamePrefix>")
        self.attach("extension", addon, owner="main")
        borrowed = self.ask("borrow_metadata", addon.name, fqn=form_path)
        self.assertTrue(borrowed.get("created"), borrowed)
        for title, directory, message in ((addon.name, addon, "основной формы"), (root.name, root, "поддержки")):
            if directory is root:
                support(root, form.relative_to(root).as_posix().removesuffix("/Ext/Form.xml") + ".xml", 0)
            before = sources(directory)
            snap = self.ask("get_form_layout_snapshot", title, formPath=form_path)
            result = self.ask(COPY, title, formPath=form_path, element="Шапка", revision=snap["revision"])
            self.assertIn(message, result.get("error", ""), result)
            self.assertEqual(sources(directory), before)

    def test_internal_links_and_missing_resource(self):
        root, form, form_path, fields, picture = self.fixture("Основная")
        table = name()
        data = name()
        addition = name()
        more = (f'<Table name="{table}" id="70"><DataPath>{data}</DataPath></Table>'
                f'<SearchStringAddition name="{addition}" id="71"><AdditionSource><Item>{table}</Item>'
                '<Type>SearchStringRepresentation</Type></AdditionSource></SearchStringAddition>')
        attribute = (f'<Attribute name="{data}" id="90"><Type><v8:Type>v8:ValueTable</v8:Type></Type></Attribute>')
        raw = form.read_bytes().replace(b"</Attributes>", attribute.encode() + b"</Attributes>")
        marker = f'<InputField name="{fields[0]}"'.encode()
        form.write_bytes(raw.replace(marker, more.encode() + marker, 1))
        call = partial(self.ask, project=root.name, formPath=form_path)
        state = call("get_form_layout_snapshot")
        picture.unlink()
        before = sources(root)
        args = dict(element="Шапка", revision=state["revision"])
        self.assertIn("не удалось прочитать", call(COPY, **args).get("error", ""))
        self.assertEqual(sources(root), before)
        picture.write_bytes(PICTURE)
        copied = call(COPY, **args)
        self.assertEqual(copied.get("cleared"), [], copied)
        layout = xml(form)
        orig = layout.find(".//UsualGroup[@name='Шапка']")
        copy = layout.find(f'.//UsualGroup[@name="{copied["name"]}"]')
        self.assertEqual(orig.findtext(".//AdditionSource/Item"), table)
        self.assertEqual(copy.findtext(".//AdditionSource/Item"), copy.find(".//Table").get("name"))
        self.assertNotEqual(copy.findtext(".//AdditionSource/Item"), table)
        self.assertEqual(copy.findtext(".//Table/DataPath"), data)
