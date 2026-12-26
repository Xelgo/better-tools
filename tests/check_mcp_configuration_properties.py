"""Exercise configuration root writes through the real MCP stdio server without an infobase."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from urllib.request import Request, urlopen

from check_forms import descriptor, write
from check_metadata_scenarios import APP, MCP, reader, xml


PROJECT = "Конфигурация"
GET = "get_configuration_properties"
SET = "set_configuration_properties"
ROOT = "Configuration.xml"


@contextmanager
def mcp(target, profile):
    with subprocess.Popen(["node", APP / "mcp.mjs", str(target)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf8", env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(profile), ONEC_NO_LSP="1")) as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def attach(origin, root, label):
    address = origin + "/api/workspace"
    with urlopen(address, timeout=10) as reply:
        revision = json.load(reply)["revision"]
    request = Request(address, json.dumps(dict(op="project", revision=revision, kind="configuration",
                                              path=str(root), label=label)).encode("utf8"),
                      headers={"Origin": origin, "X-1C-Editor": "1", "Content-Type": "application/json"})
    with urlopen(request, timeout=10) as reply:
        return json.load(reply)


def snapshot(root):
    return {file.relative_to(root).as_posix(): file.read_bytes() for file in root.rglob("*.xml")}


class ConfigurationProperties(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory(prefix="bt-mcp-configuration-"))).resolve()
        self.root = self.base / PROJECT
        self.profile = self.base / "profile"
        write(self.root, ROOT, descriptor(
            "Configuration", PROJECT, "<Language>Русский</Language><Language>Английский</Language>",
            "<Synonym/><DefaultLanguage>Language.Русский</DefaultLanguage>"
            "<CompatibilityMode>Version8_3_27</CompatibilityMode><Vendor>Поставщик</Vendor>"))
        for name, code in [("Русский", "ru"), ("Английский", "en")]:
            write(self.root, f"Languages/{name}.xml", descriptor("Language", name, properties=f"<LanguageCode>{code}</LanguageCode>"))

    def refused(self, client, tool, message=None, **arguments):
        reply = client.request("tools/call", dict(name=tool, arguments=dict(projectName=PROJECT, **arguments)))
        self.assertTrue(reply.get("isError"), reply)
        if message:
            self.assertIn(message, reply["content"][0]["text"])

    def test_original_modify_metadata_error(self):
        before = snapshot(self.root)
        with mcp(self.root, self.profile) as client:
            self.assertTrue(client.call(GET)["revision"])
            self.refused(client, "modify_metadata", "Недопустимый вид метаданных: Configuration",
                         fqn=f"Configuration.{PROJECT}", properties=[dict(name="Synonym", value="Учёт")])
        self.assertEqual(snapshot(self.root), before)

    def test_supplier_rules(self):
        support = self.root / "Ext/ParentConfigurations.bin"
        support.parent.mkdir()
        uid = xml(self.root / ROOT)[0].get("uuid")
        rules = (f'{{6,1,1,{uid},1,{uid},"1.0","Поставщик","Пример",1,1,0,{uid},{uid},'
                 '0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}').encode("utf8")
        support.write_bytes(rules)
        before = snapshot(self.root)
        with mcp(self.root, self.profile) as client:
            read = client.call(GET)
            self.refused(client, SET, "правилам поддержки", revision=read["revision"], properties={"Synonym": "Учёт"})
            self.assertEqual(client.call(GET), read)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(support.read_bytes(), rules)

    def test_external_project_and_reopen(self):
        area = self.base / "Область"
        area.mkdir()
        other = self.base / "Другой"
        original = snapshot(self.root)
        other.mkdir()
        (other / ROOT).write_bytes(original[ROOT])
        foreign = snapshot(other)
        with reader(area) as origin:
            attach(origin, self.root, PROJECT)
            attach(origin, other, "Другой")
            with mcp(origin, self.profile) as client:
                guide = client.call("get_tool_guide", toolName=SET)
                self.assertIn("Пример", guide["description"])
                self.assertIn("revision", guide["schema"]["required"])
                self.assertEqual(guide["schema"]["properties"]["properties"]["minProperties"], 1)
                before = client.call(GET)
                client.call(SET, True, projectName="Другой", revision=before["revision"], properties={"Synonym": "Учёт"})
                self.assertEqual(snapshot(self.root), original)
                self.assertEqual(snapshot(other), foreign)
                first = client.call(SET, revision=before["revision"], properties={"Synonym": "Учёт"})
                self.assertNotEqual(first["revision"], before["revision"])
                self.assertEqual(client.call(GET), first)
                props = xml(self.root / ROOT)[0].find("Properties")
                self.assertEqual(props.findtext("Synonym/item/content"), "Учёт")
                self.assertEqual(props.findtext("Name"), PROJECT)
                self.assertEqual(props.findtext("DefaultLanguage"), "Language.Русский")
                self.assertEqual(props.findtext("CompatibilityMode"), "Version8_3_27")
                self.assertEqual(props.findtext("Vendor"), "Поставщик")

        file = self.root / ROOT
        file.write_bytes(file.read_bytes().replace(b"</Synonym>",
            b"<v8:item><v8:lang>en</v8:lang><v8:content>Records</v8:content></v8:item></Synonym>"))
        before_combined = snapshot(self.root)
        properties = {"Name": "УчётПоставок", "Synonym": "Поставки", "DefaultLanguage": "Language.Английский"}
        with reader(area) as origin, mcp(origin, self.profile) as client:
            current = client.call(GET)
            revision = current["revision"]
            self.refused(client, SET, "изменён на диске", revision=first["revision"], properties=properties)
            self.refused(client, SET, "язык", revision=revision,
                         properties=dict(properties, DefaultLanguage="Language.Неизвестный"))
            self.refused(client, SET, "Имя", revision=revision, properties=dict(properties, Name="9 неверно"))
            self.refused(client, SET, revision=revision, properties={"CompatibilityMode": "DontUse"})
            self.refused(client, SET, revision=revision, properties={})
            self.refused(client, SET, revision=revision, properties={"Synonym": False})
            self.refused(client, SET, properties=properties)
            self.refused(client, SET, revision=revision, properties=properties, fqn="Configuration.Другой")
            client.call(SET, True, projectName="Другой", revision=revision, properties=properties)
            self.assertEqual(snapshot(self.root), before_combined)
            self.assertEqual(snapshot(other), foreign)
            result = client.call(SET, revision=revision, properties=properties)
            self.assertEqual(client.call(GET), result)
            self.assertEqual(client.call("list_projects")["projects"][0]["name"], PROJECT)

        expected = before_combined[ROOT]
        for old, new in ((f"<Name>{PROJECT}</Name>", "<Name>УчётПоставок</Name>"),
                         (">Учёт<", ">Поставки<"), ("Language.Русский", "Language.Английский")):
            expected = expected.replace(old.encode("utf8"), new.encode("utf8"))
        self.assertEqual(snapshot(self.root), dict(original, **{ROOT: expected}))
        self.assertEqual(snapshot(other), foreign)
        self.assertTrue((area / ".metadata/BetterTools").is_dir())
        self.assertFalse((self.root / ".metadata").exists())
        self.assertFalse((self.root / ".build/BetterTools").exists())
        with mcp(self.root, self.base / "direct-profile") as client:
            self.assertEqual(client.call(GET), result)
            saved = client.call(SET, revision=result["revision"], properties={"Synonym": ""})
            synonyms = [(p.get("language"), p["value"]) for p in saved["properties"] if p["key"] == "Synonym"]
            self.assertEqual(synonyms, [(None, ""), ("en", "Records")])


if __name__ == "__main__":
    unittest.main()
