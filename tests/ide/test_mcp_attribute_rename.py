"""Attribute rename through the real MCP stdio adapter and a synthetic workspace."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_metadata_scenarios import APP, MCP, reader

sys.path.insert(0, str(APP))
import app
import project_writes
from metadata import xml
from storage import root_key
from check_forms import descriptor, write


MAIN = "Учёт"
EXT = "Прокат"
OBJ = "Document.ТД_ОперацияПроката"
OTHER = "Document.ТД_ЗаявкаПроката"
OLD = OBJ + ".Attribute.Временный"
NEW = OBJ + ".Attribute.Пробный"
FORM = OBJ + ".Form.Карточка"
DOC = "Documents/ТД_ОперацияПроката.xml"
FORM_PATH = "Documents/ТД_ОперацияПроката/Forms/Карточка/Ext/Form.xml"
MODULE = "Documents/ТД_ОперацияПроката/Ext/ObjectModule.bsl"
RIGHTS = "Roles/ТД_Оператор/Ext/Rights.xml"
BSL = 'Процедура Обработать()\n Данные.Временный = 1;\n ЭтотОбъект.Временный = 2;\nКонецПроцедуры\n'


@contextmanager
def client(target, key=None):
    args = ["node", APP / "mcp.mjs", target, *([key] if key else [])]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8") as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def sources(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and not {".BetterTools", ".metadata"}.intersection(p.parts)}


def fields(root, rel):
    return {e.findtext("Properties/Name"): e.get("uuid")
            for e in xml(root / rel)[0].findall("ChildObjects/Attribute")}


@unittest.skipUnless(shutil.which("node") and all(
    any((parent / "node_modules" / package / "package.json").is_file() for parent in (APP, *APP.parents))
    for package in ("@modelcontextprotocol/server", "zod")
), "The stdio tests need Node.js and the installed ZCode workspace dependencies")
class RenameAttribute(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.area, self.main, self.ext = (self.folder / n for n in ("Область", MAIN, EXT))
        self.area.mkdir()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        write(self.main, "Configuration.xml", descriptor("Configuration", MAIN))
        write(self.ext, "Configuration.xml", descriptor("Configuration", EXT, "",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose><NamePrefix>ТД_</NamePrefix>"))
        ws = app.Workspace(app.Dump(self.area))
        self.addCleanup(ws.close)
        ws.change(dict(op="project", revision=ws.state["revision"], kind="configuration", path=str(self.main)))
        ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", path=str(self.ext), owner="main"))
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.area), True
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.mcp = self.enterContext(client(f"http://127.0.0.1:{server.server_port}", server.workspace_key))

    def call(self, tool, project=EXT, **args):
        return self.mcp.call(tool, projectName=project, **args)

    def refused(self, tool, reason, project=EXT, **args):
        result = self.mcp.request("tools/call", dict(name=tool, arguments=dict(projectName=project, **args)))
        self.assertTrue(result.get("isError"), result)
        self.assertIn(reason, result["content"][0]["text"])

    def create(self, *fqns, project=EXT):
        return self.call("apply_metadata_changes", project, operations=[dict(action="create", fqn=fqn) for fqn in fqns])

    def fixture(self):
        base = "Document.Заявка"
        self.create(base, base + ".Attribute.Временный", project=MAIN)
        self.call("borrow_metadata", fqn=base + ".Attribute.Временный")
        self.create(OBJ, OLD, OBJ + ".Attribute.Соседний", OTHER, OTHER + ".Attribute.Временный", "Role.ТД_Оператор")
        for form, names in ((FORM, ["Временный", "Соседний"]), (OTHER + ".Form.Карточка", ["Временный"])):
            self.call("create_metadata", fqn=form, formType="OBJECT")
            for name in names:
                snapshot = self.call("get_form_layout_snapshot", formPath=form)
                self.call("add_form_element", formPath=form, revision=snapshot["revision"], dataPath="Объект." + name)
        write(self.ext, MODULE, BSL)
        write(self.ext, RIGHTS, '<Rights xmlns="http://v8.1c.ru/8.2/roles">'
              f'<object><name>{OLD}</name><right><name>View</name><value>true</value></right></object>'
              f'<object><name>{OTHER}.Attribute.Временный</name></object></Rights>')

    def preview(self, **args):
        return self.call("review_attribute_rename", **(dict(fqn=OLD, newName="Пробный") | args))

    @staticmethod
    def apply_args(review):
        return dict(fqn=OLD, newName="Пробный", reviewToken=review["reviewToken"],
                    revision=review["revision"], confirmed=True)

    def test_restriction_review(self):
        self.fixture()
        rule = "<restrictionTemplate><name>Отбор</name><condition>Т.Временный = 1</condition></restrictionTemplate>"
        path = self.ext / RIGHTS
        write(self.ext, RIGHTS, path.read_text("utf-8-sig").replace("</Rights>", "\n" + rule + "</Rights>"))
        review = self.preview()
        row, = [r for r in review["attention"] if r["path"] == RIGHTS and "Отбор" in r["text"]]
        self.assertIn("Роль ТД_Оператор, шаблон Отбор", row["reason"])
        self.assertIn("вручную", row["reason"])
        self.call("rename_object_attribute", **self.apply_args(review))
        self.assertIn(rule, path.read_text("utf-8-sig"))
        self.assertEqual(xml(path).findtext("object/name"), NEW)

    def test_review_lists_paths_through_a_reference(self):
        goods, order = "Catalog.Товары", "Document.Заказ"
        self.create(goods, goods + ".Attribute.Артикул", order, project=MAIN)
        self.call("apply_metadata_changes", MAIN, operations=[dict(
            action="create", fqn=order + ".Attribute.Товар", properties=[dict(name="type", value="CatalogRef.Товары")])])
        rel = "Documents/Заказ/Ext/ObjectModule.bsl"
        write(self.main, rel, "ЭтотОбъект.Артикул = 1;\nСообщить(ЭтотОбъект.Товар.Артикул);\n")
        review = self.call("review_attribute_rename", MAIN, fqn=goods + ".Attribute.Артикул", newName="Код1")
        self.assertEqual([(r["path"], r["line"]) for r in review["attention"]], [(rel, 2)])

    def test_review_apply_and_reopen_workspace(self):
        self.fixture()
        before, base = sources(self.ext), sources(self.main)
        old_fields = fields(self.ext, DOC)
        guide = self.mcp.call("get_tool_guide", toolName="rename_object_attribute")
        self.assertIn("reviewToken", guide["schema"]["properties"])
        preview = self.preview(limit=1)
        self.assertEqual(preview["uuid"], old_fields["Временный"])
        self.assertEqual(preview["changedCount"], 3)
        self.assertEqual(preview["attentionCount"], 2)
        rest = self.preview(reviewToken=preview["reviewToken"], offset=preview["nextOffset"])
        self.assertEqual({r["path"] for r in rest["changes"]}, {FORM_PATH, RIGHTS})
        self.assertEqual({r["path"] for r in rest["attention"]}, {MODULE})
        self.assertEqual(sources(self.ext), before)
        saved = self.call("rename_object_attribute", **self.apply_args(preview))
        self.assertEqual((saved["fqn"], saved["uuid"], saved["previousFqn"]), (NEW, old_fields["Временный"], OLD))
        self.assertEqual(saved["attention"], rest["attention"])
        self.assertEqual(set(saved["files"]), {DOC, FORM_PATH, RIGHTS})
        self.assertEqual(sources(self.main), base)
        after = sources(self.ext)
        self.assertEqual({p for p in before if before[p] != after[p]}, set(saved["files"]))
        self.assertEqual(fields(self.ext, DOC), {"Пробный": old_fields["Временный"], "Соседний": old_fields["Соседний"]})
        self.assertEqual(xml(self.ext / RIGHTS).findtext("object/name"), NEW)
        self.assertFalse((self.ext / ".metadata").exists())
        self.assertFalse((self.ext / ".build").exists())
        self.assertTrue(list((self.area / ".metadata/BetterTools").rglob("written.json")))

        # A second reader must open the saved output. Its isolated profile reuses this workspace registry.
        with reader(self.area) as url, client(url) as reopened:
            reopened.call("get_metadata_details", projectName=EXT, objectFqns=[NEW])
            reopened.call("get_metadata_details", error=True, projectName=EXT, objectFqns=[OLD])
            snapshot = reopened.call("get_form_layout_snapshot", projectName=EXT, formPath=FORM)
            self.assertEqual({item["data"] for item in snapshot["children"]}, {"Объект.Пробный", "Объект.Соседний"})
            self.assertEqual(snapshot["children"][0]["name"], "Временный")
            checked = reopened.call("check_object", projectName=EXT, fqn=FORM)
            self.assertEqual(checked["findings"], [])
            usages = reopened.call("find_usages", projectName=EXT, fqn=NEW)
            while usages["state"] == "running":
                usages = reopened.call("find_usages", projectName=EXT, searchId=usages["searchId"])
            self.assertTrue(any(row["path"] == FORM_PATH and row["kind"] == "форма" for row in usages["results"]))

    def test_refusals_do_not_write(self):
        self.fixture()
        before = sources(self.ext)
        for fqn, name, reason in ((OLD, "сОседний", "Имя уже занято"), (OLD, "9Поле", "Имя должно"),
                                  (OLD, "Дата", "Имя уже занято"),
                                  ("Document.Заявка.Attribute.Временный", "Другой", "Заимствованный реквизит")):
            self.refused("review_attribute_rename", reason, fqn=fqn, newName=name)
        args = self.apply_args(self.preview())
        self.refused("rename_object_attribute", "Повторите обзор", **(args | {"revision": "old"}))
        self.assertEqual(sources(self.ext), before)
        for rel in (FORM_PATH, DOC, MODULE):
            file = self.ext / rel
            file.write_bytes(before[rel] + b"\n")
            changed = sources(self.ext)
            self.refused("rename_object_attribute", "Повторите обзор", **args)
            self.assertEqual(sources(self.ext), changed)
            file.write_bytes(before[rel])

    def test_table_field_and_typed_form_alias(self):
        table = OBJ + ".TabularSection.Строки"
        field = table + ".Attribute.Временный"
        self.create(OBJ, OLD, table, field, OTHER)
        other_form = OTHER + ".Form.Карточка"
        self.call("create_metadata", fqn=other_form, formType="OBJECT")
        # A form may show a different document through a separately typed attribute.
        snapshot = self.call("get_form_layout_snapshot", formPath=other_form)
        attr = self.call("add_form_element", formPath=other_form, revision=snapshot["revision"],
                         kind="Attribute", name="ДанныеПроката", type="DocumentObject.ТД_ОперацияПроката")
        grid = self.call("add_form_element", formPath=other_form, revision=attr["revision"],
                         name="ТаблицаПроката", dataPath="ДанныеПроката.Строки")
        self.call("add_form_element", formPath=other_form, revision=grid["revision"],
                  parent="ТаблицаПроката", dataPath="ДанныеПроката.Строки.Временный")
        preview = self.preview(fqn=field)
        self.assertEqual({r["after"] for r in preview["changes"]}, {"Пробный", "ДанныеПроката.Строки.Пробный"})
        result = self.call("rename_object_attribute", **(self.apply_args(preview) | {"fqn": field}))
        self.assertEqual(result["fqn"], table + ".Attribute.Пробный")
        self.assertIn("Временный", fields(self.ext, DOC))
        snapshot = self.call("get_form_layout_snapshot", formPath=other_form)
        self.assertEqual(snapshot["children"][0]["children"][0]["data"], "ДанныеПроката.Строки.Пробный")

    def test_support_and_rollback_after_first_publication(self):
        self.fixture()
        args = self.apply_args(self.preview())
        uids = [xml(self.ext / p)[0].get("uuid") for p in ("Configuration.xml", DOC, RIGHTS.replace("/Ext/Rights.xml", ".xml"))]
        rules = self.ext / "Ext/ParentConfigurations.bin"
        rows = "".join(f"{mode},0,{uid},{uid}," for mode, uid in zip((1, 1, 0), uids))
        write(self.ext, rules.relative_to(self.ext).as_posix(),
              f'{{6,0,1,{uids[0]},0,{uids[0]},"1.0","Vendor","Пример",3,{rows}0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}')
        before = sources(self.ext)
        self.refused("rename_object_attribute", "правила поддержки изменились", **args)
        self.refused("review_attribute_rename", "запрещено правилами поддержки", fqn=OLD, newName="Пробный")
        self.assertEqual(sources(self.ext), before)
        rules.unlink()

        args = self.apply_args(self.preview())
        before = sources(self.ext)
        put = project_writes.put
        published = []

        def fail(path, old, new, **kwargs):
            if kwargs.get("record") and published:
                raise OSError("Вторая публикация недоступна")
            put(path, old, new, **kwargs)
            if kwargs.get("record"):
                published.append(path)

        with patch.object(project_writes, "put", side_effect=fail):
            self.refused("rename_object_attribute", "Вторая публикация недоступна", **args)
        self.assertEqual(len(published), 1)
        self.assertEqual(sources(self.ext), before)
        self.assertTrue(list((self.area / ".metadata/BetterTools").rglob("cancelled.json")))
        self.call("rename_object_attribute", **args)

    def test_direct_open(self):
        with client(self.main) as direct:
            base = "Document.Отчёт"
            fqn = base + ".Attribute.Черновик"
            direct.call("create_metadata", fqn=base)
            direct.call("create_metadata", fqn=fqn)
            preview = direct.call("review_attribute_rename", fqn=fqn, newName="Готовый")
            result = direct.call("rename_object_attribute", fqn=fqn, newName="Готовый", confirmed=True,
                                 revision=preview["revision"], reviewToken=preview["reviewToken"])
            self.assertEqual(result["uuid"], fields(self.main, "Documents/Отчёт.xml")["Готовый"])


if __name__ == "__main__":
    unittest.main()
