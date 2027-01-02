"""MCP reads and edits the modules of extensions and external objects, and shows whose module it is."""

from contextlib import contextmanager
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_mcp_debug import TOOLS, ZOD
import app
from bsl_corpus import Corpus
import bsl_service
import check_forms
from check_forms import descriptor, expect, sync_playwright, write
from storage import root_key

COMMON = "CommonModules/Общий/Ext/Module.bsl"
EMPTY = "Catalogs/Товары/Ext/ObjectModule.bsl"
OUTER = "Обмен/Ext/ObjectModule.bsl"
PURPOSE = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"


def method(name, text=""):
    return f"Процедура {name}() Экспорт\n{text}КонецПроцедуры\n"


@unittest.skipUnless(shutil.which("node") and ZOD.is_file(), "The MCP adapter needs Node.js and the packages of ci")
class McpArea(unittest.TestCase):
    """A workspace with the server of the IDE and the tools of mcp.mjs."""

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        area = self.folder / "Область"
        area.mkdir()
        self.ws = ws = app.Workspace(app.Dump(area))
        self.addCleanup(ws.close)
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(area), True
        server.modules.timeout = 3  # A busy runner may take longer to answer a tab query.
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.origin, self.key = f"http://127.0.0.1:{server.server_port}", server.workspace_key

    def attach(self, kind, path, **values):
        self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind=kind, path=str(path), **values))
        return self.ws.state["projects"][-1]["id"]

    def call(self, *calls):
        """The tools of mcp.mjs with their schemas."""
        result = subprocess.run(
            ["node", "--input-type=module", "-e", TOOLS, (app.WEB.parent / "mcpReader.mjs").as_uri(), self.origin,
             self.key, json.dumps(dict(calls=calls, zod=ZOD.as_uri()))],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def ask(self, tool, project="Дополнение", **args):
        return self.call((tool, dict(projectName=project, **args)))[0]

    def text(self, root, path=COMMON):
        return (root / path).read_text("utf-8-sig")

    @contextmanager
    def page(self):
        if not self.ws.sources:
            self.ws.start_guard()
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_context(viewport={"width": 1500, "height": 900}).new_page()
                page.set_default_timeout(20000)
                page.goto(self.origin)
                # With several projects no document opens by itself.
                page.wait_for_selector("#tree .row")
                yield page
            finally:
                browser.close()

    def open_module(self, page, path):
        page.evaluate("path => window.openReference(path)", path)
        page.wait_for_function("path => active?.ready && active.path === path && editor.getModel() === active.model", arg=path)


class McpModules(McpArea):
    def setUp(self):
        super().setUp()
        self.main = self.folder / "Учёт"
        self.data = check_forms.project(self.main, extra="<CommonModule>Общий</CommonModule>")
        write(self.main, "CommonModules/Общий.xml", descriptor("CommonModule", "Общий"))
        write(self.main, COMMON, method("Основной"))
        self.attach("configuration", self.main)
        self.extension = self.extend("Дополнение")

    def extend(self, name):
        root = self.folder / name
        write(root, "Configuration.xml", descriptor(
            "Configuration", root.name, "<CommonModule>Общий</CommonModule><Catalog>Товары</Catalog>", PURPOSE))
        write(root, "CommonModules/Общий.xml", descriptor("CommonModule", "Общий"))
        write(root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        write(root, COMMON, method("Свой"))
        self.attach("extension", root, owner="main")
        return root

    def external(self, root="Обработки", name="Обмен"):
        root = self.folder / root
        write(root, name + ".xml", descriptor("ExternalDataProcessor", "Обмен"))
        write(root, name + "/Ext/ObjectModule.bsl", method("Выгрузить"))
        self.attach("external", root / (name + ".xml"), owner="main")
        return root

    def revision(self, project="Дополнение", path=COMMON):
        return self.ask("read_module_source", project, modulePath=path)["revision"]

    def test_usages_in_external_module_and_schema(self):
        root = self.external()
        write(root, OUTER, method("Выгрузить") + method("Начать", 'Выгрузить();\nВыполнить("Выгрузить()");\n'))
        first = self.ask("find_usages", "Обмен", modulePath=OUTER, method="Выгрузить", limit=1)
        self.assertEqual(first["groups"], {"Код": 1, "Возможно": 1})
        second = self.ask("find_usages", "Обмен", searchId=first["searchId"], offset=first["nextOffset"])
        self.assertEqual(second["results"][0]["note"], "код в Выполнить")
        write(self.extension, "Catalogs/Товары.xml", descriptor("Catalog", "Товары",
              '<Attribute><Properties><Name>Артикул</Name></Properties></Attribute>'))
        write(self.extension, "Reports/Остатки/Templates/Схема/Ext/Template.xml",
              '<DataCompositionSchema><field><dataPath>Артикул</dataPath></field></DataCompositionSchema>')
        field = self.ask("find_usages", fqn="Catalog.Товары.Attribute.Артикул")
        self.assertEqual(field["groups"], {"Возможно": 1})
        self.assertEqual(field["results"][0]["note"], "совпало имя поля")

    def test_exact_module_requests_do_not_list_modules(self):
        args = dict(projectName="Учёт", modulePath=COMMON)
        path = self.main / COMMON
        with patch.object(app, "project_files", return_value=[]) as inventory, \
                patch.object(bsl_service, "_candidates", return_value=[]) as walk, \
                patch.object(self.ws, "view", wraps=self.ws.view) as full_workspace:
            first = self.call(("read_module_source", args))[0]
            inventory.assert_not_called()
            self.assertEqual(first["source"], method("Основной"))
            replacement = path.with_suffix(".tmp")
            replacement.write_text(method("Изменён"), encoding="utf-8-sig")
            replacement.replace(path)
            source, structure, stale = self.call(
                ("read_module_source", dict(args, startLine=1, endLine=1)),
                ("get_module_structure", args),
                ("write_module_source", dict(args, revision=first["revision"], source="")))
            self.assertEqual(source["source"], "Процедура Изменён() Экспорт")
            self.assertNotEqual(source["revision"], first["revision"])
            self.assertEqual(structure["methods"][0]["name"], "Изменён")
            self.assertIn("изменён на диске", stale["error"])
            self.assertEqual(self.text(self.main), method("Изменён"))
            saved = self.call(("write_module_source", dict(args, revision=source["revision"], source="")))[0]
            self.assertIn("revision", saved)
            inventory.assert_not_called()
            walk.assert_not_called()
            full_workspace.assert_not_called()

    def test_exact_module_path_exclusions_and_virtual_form(self):
        form = self.data["path"] + "/Ext/Form/Module.bsl"
        (self.main / form).unlink()
        virtual = self.ask("read_module_source", "Учёт", modulePath=form)
        self.assertEqual(virtual["source"], "")
        self.assertTrue(virtual["revision"].startswith("missing:"))
        hidden = [f"{folder}/Test.bsl" for folder in bsl_service.EXCLUDED_DIRS]
        for path in hidden:
            write(self.main, path, method("Скрытый"))
        paths = hidden + ["./" + COMMON, COMMON.replace("/", "//", 1)]
        replies = self.call(*[("read_module_source", dict(projectName="Учёт", modulePath=path)) for path in paths])
        for path, reply in zip(paths, replies, strict=True):
            with self.subTest(path):
                self.assertIn("error", reply)

    def test_exact_module_rejects_links_inside_project(self):
        try:
            (self.main / "Link.bsl").symlink_to(self.main / COMMON)
            (self.main / "Alias").symlink_to(self.main / "CommonModules", target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        for path in ("Link.bsl", "Alias/Общий/Ext/Module.bsl"):
            self.assertIn("error", self.ask("read_module_source", "Учёт", modulePath=path))

    def test_same_path_in_configuration_and_extension(self):
        for project, kind, name in (("Учёт", "configuration", "Основной"), ("Дополнение", "extension", "Свой")):
            with self.subTest(project):
                own = dict(projectName=project)
                module = dict(own, modulePath=COMMON)
                source, structure, found, modules = self.call(
                    ("read_module_source", module), ("get_module_structure", module),
                    ("search_in_code", dict(own, query="общий")), ("list_modules", dict(own, nameFilter="общий")))
                self.assertEqual((source["project"], source["modulePath"]), (kind, COMMON))
                self.assertEqual(source["source"], method(name))
                self.assertEqual((structure["project"], [m["name"] for m in structure["methods"]]), (kind, [name]))
                self.assertEqual((found["project"], found["results"]), (kind, []))
                self.assertEqual((modules["project"], modules["total"], modules["objects"]), (kind, 1, [COMMON]))
                found = self.ask("search_in_code", project, query="процедура " + name)
                self.assertEqual([(row["modulePath"], row["line"]) for row in found["results"]], [(COMMON, 1)])
        self.assertEqual(self.ask("search_in_code", query="Основной")["results"], [])

    def test_write_changes_only_its_project(self):
        roots = {"Учёт": self.main, "Дополнение": self.extension}
        for project, root in roots.items():
            with self.subTest(project):
                other = next(r for r in roots.values() if r != root)
                before, old = self.text(other), self.revision(project)
                saved = self.ask("write_module_source", project, modulePath=COMMON, revision=old, source=method("Новый"))
                self.assertEqual(saved["project"], "extension" if root == self.extension else "configuration")
                self.assertEqual(saved["revision"], self.revision(project))
                self.assertEqual((self.text(root), self.text(other)), (method("Новый"), before))
                for tool, args in (("write_module_source", dict(source="")),
                                   ("edit_module_method", dict(action="delete", name="Новый"))):
                    reply = self.ask(tool, project, modulePath=COMMON, revision=old, **args)
                    self.assertIn("изменён на диске", reply["error"])
                self.assertEqual(self.text(root), method("Новый"))

    def test_method_and_empty_module(self):
        reply = self.ask("edit_module_method", modulePath=COMMON, revision=self.revision(), action="add",
                         name="Второй", source=method("Второй"))
        self.assertEqual((reply["project"], reply["modulePath"]), ("extension", COMMON))
        self.assertIn("startLine", reply)
        self.assertEqual([m["name"] for m in self.ask("get_module_structure", modulePath=COMMON)["methods"]],
                         ["Свой", "Второй"])
        self.assertEqual(self.text(self.main), method("Основной"))
        # The module has no file yet, and the configuration has no such object.
        self.assertIn("error", self.ask("read_module_source", "Учёт", modulePath=EMPTY))
        saved = self.ask("write_module_source", modulePath=EMPTY, revision=self.revision(path=EMPTY),
                         source=method("Записать"))
        self.assertEqual(saved["project"], "extension")
        self.assertEqual(self.text(self.extension, EMPTY), method("Записать"))
        self.assertFalse((self.main / EMPTY).exists())

    def test_module_after_support_removal(self):
        rules = self.main / "Ext/ParentConfigurations.bin"
        rules.parent.mkdir(exist_ok=True)
        marker = b"\xef\xbb\xbf{6,0,0,0,1,0}"
        rules.write_bytes(marker)
        doc = self.ask("read_module_source", "Учёт", modulePath=COMMON)
        self.assertFalse(doc.get("readOnly"), doc)
        self.ask("write_module_source", "Учёт", modulePath=COMMON, revision=doc["revision"], source=method("Новый"))
        self.assertEqual(self.text(self.main), method("Новый"))
        self.assertEqual(rules.read_bytes(), marker)
        rules.write_bytes(marker[:-1])
        self.assertTrue(self.ask("read_module_source", "Учёт", modulePath=COMMON)["readOnly"])

    def test_module_closed_by_support_rules(self):
        with patch.object(app.Dump, "permission", lambda *args, **kwargs: (0, "")):
            found = self.ask("search_in_code", query="свой")
            self.assertEqual(found, dict(project="extension", truncated=False, results=[
                dict(modulePath=COMMON, line=1, text="Процедура Свой() Экспорт", readOnly=True)]))
            path = found["results"][0]["modulePath"]
            self.assertIn(path, self.ask("list_modules")["objects"])
            doc = self.ask("read_module_source", modulePath=path)
            self.assertTrue(doc["readOnly"])
            self.assertEqual(doc["source"], method("Свой"))
            self.assertEqual(self.ask("get_module_structure", modulePath=path)["methods"][0]["name"], "Свой")
            for tool, args in (("write_module_source", dict(source="")),
                               ("edit_module_method", dict(action="delete", name="Свой"))):
                reply = self.ask(tool, modulePath=path, revision=doc["revision"], **args)
                self.assertIn("правилам поддержки", reply["error"])
                self.assertIn("Выберите", reply["error"])
            self.assertTrue(self.ask("read_module_source", modulePath=EMPTY)["readOnly"])
        writable = self.ask("search_in_code", query="свой")
        self.assertEqual(writable["results"], [dict(modulePath=COMMON, line=1, text="Процедура Свой() Экспорт")])

    def test_read_usage_paths_in_linked_projects(self):
        outer = self.external()
        for root, path in ((self.extension, COMMON), (outer, OUTER)):
            write(root, path, method("Вызов", "Общий.Основной();\n"))
        with patch.object(app.Dump, "permission", lambda *args, **kwargs: (0, "")):
            rows = self.ask("find_usages", "Учёт", modulePath=COMMON, method="Основной")["results"]
            self.assertEqual({(r["project"], r["path"]) for r in rows}, {("Дополнение", COMMON), ("Обмен", OUTER)})
            for row in rows:
                doc = self.ask("read_module_source", row["project"], modulePath=row["path"])
                self.assertEqual(doc["source"].splitlines()[row["line"] - 1], row["text"])

    def test_writable_matches_before_locked_at_limit(self):
        other = "CommonModules/Ядро/Ext/Module.bsl"
        write(self.extension, other, method("Свой"))
        with patch.object(app.Dump, "permission", lambda _, rel, **kwargs: (rel == other, "")):
            found = self.ask("search_in_code", query="Свой", limit=1)
            self.assertTrue(found["truncated"])
            self.assertEqual([r["modulePath"] for r in found["results"]], [other])

    def test_unreadable_module_and_external_without_modules(self):
        write(self.folder, "БезМодуля.xml", descriptor("ExternalDataProcessor", "БезМодуля"))
        self.attach("external", self.folder / "БезМодуля.xml", owner="main")
        self.assertEqual(self.ask("search_in_code", "БезМодуля", query="Свой")["results"], [])
        broken = "CommonModules/А/Ext/Module.bsl"
        write(self.extension, broken, "")
        (self.extension / broken).write_bytes(b"\xfe")
        result = self.ask("search_in_code", query="Свой")
        self.assertEqual(result["unread"], [broken])
        self.assertEqual(result["results"][0]["modulePath"], COMMON)

    def test_external_object(self):
        root = self.external()
        self.assertEqual(self.ask("list_modules", "Обмен")["objects"], [OUTER])
        saved = self.ask("edit_module_method", "Обмен", modulePath=OUTER, revision=self.revision("Обмен", OUTER),
                         action="add", name="Загрузить", source=method("Загрузить"))
        self.assertEqual(saved["project"], "external")
        self.assertIn("Процедура Загрузить", self.text(root, OUTER))
        self.assertEqual(self.ask("search_in_code", "Обмен", query="Загрузить")["results"][0]["modulePath"], OUTER)
        hit, = self.ask("search_methods", "Обмен", query="загрузить")["results"]
        self.assertEqual(hit["modulePath"], OUTER)
        item = dict(modulePath=OUTER, methods=[hit["name"]], revision=hit["revision"])
        result, = self.ask("read_methods", "Обмен", items=[item])["items"]
        self.assertEqual(result["methods"][0]["source"], method("Загрузить").strip())

    def test_names_of_external_files(self):
        for name in ("Отчёт-продажи", "Отчёт за 2026 год", "Обмен v1.2 (копия)"):
            with self.subTest(name):
                root = self.external(name=name)
                path = self.ask("list_modules", name)["objects"][0]
                self.assertEqual(path, name + "/Ext/ObjectModule.bsl")
                self.ask("edit_module_method", name, modulePath=path, revision=self.revision(name, path),
                         action="add", name="Загрузить", source=method("Загрузить"))
                self.assertIn("Процедура Загрузить", self.text(root, path))
                saved = self.ask("write_module_source", name, modulePath=path, revision=self.revision(name, path),
                                 source=method("Новый"))
                self.assertEqual(saved["revision"], self.revision(name, path))
                structure = self.ask("get_module_structure", name, modulePath=path)
                self.assertEqual([m["name"] for m in structure["methods"]], ["Новый"])
                # The analyzer is off here, the path itself is accepted.
                self.assertEqual(self.ask("check_module", name, modulePath=path)["state"], "missing")

    def test_path_stays_in_the_project(self):
        extension = self.ws.state["projects"][-1]["id"]
        self.external()
        for path in (f"../Дополнение/{COMMON}", f"CommonModules/../../Дополнение/{COMMON}", f"@{extension}/{COMMON}",
                     f"/{COMMON}", str(self.extension / COMMON), COMMON.replace("/", "\\")):
            for project in ("Учёт", "Обмен"):
                with self.subTest(path, project=project):
                    for tool, args in (("read_module_source", {}),
                                       ("write_module_source", dict(source="", revision=self.revision()))):
                        reply = self.ask(tool, project, modulePath=path, **args)
                        self.assertTrue("error" in reply or reply.get("refused") == ["modulePath"], reply)
        self.assertEqual(self.text(self.extension), method("Свой"))

    def test_missing_module_descriptor_hides_absolute_path(self):
        (self.extension / COMMON).unlink()
        (self.extension / "CommonModules/Общий.xml").unlink()
        reply = self.ask("read_module_source", modulePath=COMMON)
        self.assertEqual(reply["error"], "Файл не найден.")

    def test_nested_project_directory_identity(self):
        inner = self.extend("Учёт/Вложение")
        alias = self.main / "ДругойПуть"
        write(alias, COMMON, method("Свой"))
        # Simulate two spellings of one directory even on a case-sensitive test volume.
        lstat = Path.lstat
        with patch.object(Path, "lstat", lambda path: lstat(inner if path == alias else path)):
            self.assertIn("error", self.ask("read_module_source", "Учёт", modulePath=alias.name + "/" + COMMON))
        self.assertEqual(self.ask("read_module_source", "Учёт", modulePath=alias.name + "/" + COMMON)["source"],
                         method("Свой"))

    def test_projects_inside_another_project(self):
        """Their modules belong only to them."""
        inner = self.extend("Учёт/Расширения/Вложенное")
        self.external("Учёт/Обработки")
        self.assertEqual([m for m in self.ask("list_modules", "Учёт")["objects"] if m.startswith(("Расш", "Обр"))], [])
        for word in ("Свой", "Выгрузить"):
            self.assertEqual(self.ask("search_in_code", "Учёт", query=word)["results"], [])
            self.assertEqual(self.ask("search_methods", "Учёт", query=word)["results"], [])
        outer = "Расширения/Вложенное/" + COMMON
        self.assertEqual(self.ask("search_methods", "Учёт", query="Свой", modulePath=outer)["unread"], [outer])
        result, = self.ask("read_methods", "Учёт", items=[dict(modulePath=outer, methods=["Свой"])])["items"]
        self.assertEqual(result["status"], "unread")
        revision = self.revision("Вложенное")
        variant = "расширения/вложенное/" + COMMON
        self.assertIn("error", self.ask("read_module_source", "Учёт", modulePath=variant))
        self.assertIn("error", self.ask("write_module_source", "Учёт", modulePath=variant, revision=revision, source=""))
        self.assertIn("error", self.ask("read_module_source", "Учёт", modulePath=outer))
        self.assertIn("error", self.ask("write_module_source", "Учёт", modulePath=outer, revision=revision, source=""))
        self.assertEqual(self.text(inner), method("Свой"))
        self.assertIn(COMMON, self.ask("list_modules", "Вложенное")["objects"])
        self.assertEqual(self.ask("list_modules", "Обмен")["objects"], [OUTER])
        saved = self.ask("write_module_source", "Вложенное", modulePath=COMMON, revision=revision, source=method("Новый"))
        self.assertEqual(saved["project"], "extension")

    def test_first_project_is_an_extension(self):
        """It has the identifier "main" too, but no preference over an extension of the same name."""
        with patch.dict(self.ws.state["projects"][0], kind="extension", label="Дополнение"):
            self.assertIn("у нескольких проектов", self.ask("list_modules")["error"])

    def test_project_names(self):
        self.extend("Второе/Дополнение")
        module = dict(modulePath=COMMON)
        for tool, args in (("list_modules", {}), ("read_module_source", module), ("get_module_structure", module),
                           ("write_module_source", dict(module, source="", revision="0")),
                           ("edit_module_method", dict(module, revision="0", action="delete", name="Свой")),
                           ("search_in_code", dict(query="Свой"))):
            with self.subTest(tool):
                self.assertIn("у нескольких проектов", self.ask(tool, **args)["error"])
                self.assertIn("Проекты: Учёт", self.ask(tool, "Нет", **args)["error"])
        self.assertEqual(self.text(self.extension), method("Свой"))
        self.assertEqual(self.ask("read_module_source", "Учёт", **module)["project"], "configuration")

    def test_configuration_properties_name_the_main_configuration(self):
        tool = "get_configuration_properties"
        self.assertIn('только с основной конфигурацией "Учёт"', self.ask(tool)["error"])
        self.assertEqual(self.ask(tool, "Нет")["error"], "Проверьте projectName в list_projects.")

    def test_workspace_commands(self):
        other = self.folder / "Другая"
        write(other, "Configuration.xml", descriptor("Configuration", other.name))
        args = dict(kind="configuration", path=str(other))
        current, listing, rejected, unattended = self.call(
            ("get_current_workspace", {}), ("list_projects", {}),
            ("add_project_to_workspace", dict(args, workspaceId=root_key(other))),
            ("open_in_editor", dict(projectName="Учёт", modulePath=COMMON)))
        self.assertEqual(current, listing["workspace"])
        self.assertEqual(current["id"], self.key)
        self.assertIn("workspaceId", rejected["error"])
        self.assertIn("IDE", unattended["error"])
        with self.page() as page:
            page.wait_for_function("document.querySelector('#mcpStatus').dataset.state === 'ready'")
            self.open_module(page, COMMON)
            page.evaluate("editor.setValue('// Черновик')")
            added, refreshed = self.call(("add_project_to_workspace", dict(args, workspaceId=self.key)),
                                         ("refresh_workspace", {}))
            self.assertEqual(refreshed["windows"], 1)
            page.wait_for_function("id => selected?.workspaceId === id", arg=added["id"])
            self.assertEqual(page.evaluate("editor.getValue()"), "// Черновик")
            self.assertTrue(page.evaluate("active.dirty"))
            result = self.ask("open_in_editor", "Дополнение", fqn="Catalog.Товары")
            self.assertEqual(result["windows"], 1)
            page.wait_for_function("active?.mode === 'object' && active.ready && active.path.endsWith('/Catalogs/Товары.xml')")

    def test_detached_project_keeps_draft(self):
        with self.page() as page:
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            self.open_module(page, COMMON)
            page.evaluate("editor.setValue('// Черновик')")
            page.wait_for_function("active.dirty")
            other = page.context.new_page()
            other.goto(self.origin)
            other.wait_for_selector("#tree .row")
            other.evaluate("projects.detach(projects.nodes.find(n => n.workspaceId === 'main'))")
            other.click("#wsApply")
            expect(other.locator("#wsError")).to_contain_text("Сначала сохраните изменения")
            other.close()
            # Simulate a second client detaching the project without consulting this page.
            self.ws.change(dict(op="detach", revision=self.ws.state["revision"], id="main"))
            page.wait_for_function("!projects.nodes.some(n => n.workspaceId === 'main')")
            self.assertEqual(page.evaluate("editor.getValue()"), "// Черновик")
            self.assertTrue(page.evaluate("active.dirty"))
            page.locator("#tabs [role=tab][aria-selected=true] .tabClose").click()
            page.get_by_role("button", name="Отмена", exact=True).click()
            self.assertEqual(page.evaluate("editor.getValue()"), "// Черновик")
            self.assertFalse(errors)

    def test_list_projects(self):
        self.external()
        alone = self.folder / "Отдельное"
        write(alone, "Configuration.xml", descriptor("Configuration", "Отдельное", "", PURPOSE))
        self.attach("extension", alone)
        write(self.folder / "База", "1Cv8.1CD", "")
        self.ws.change(dict(op="bind", revision=self.ws.state["revision"], owner="main",
                            base=dict(kind="file", folder=str(self.folder / "База"), name="Рабочая")))
        main, *others = self.call(("list_projects", {}))[0]["projects"]
        self.assertEqual({key: main[key] for key in ("id", "name", "kind")},
                         dict(id="main", name="Учёт", kind="configuration"))
        self.assertNotIn("configuration", main)
        self.assertEqual([(a["name"], a["default"], a["updates"]) for a in main["applications"]],
                         [("Рабочая", True, ["Учёт", "Дополнение"])])
        self.assertEqual([(p["name"], p["kind"], p["configuration"], p["applications"]) for p in others],
                         [("Дополнение", "extension", "Учёт", []), ("Обмен", "external", "Учёт", []),
                          ("Отдельное", "extension", None, [])])
        # The base belongs to the configuration, the name of an extension does not start an update.
        self.assertIn("проект конфигурации", self.ask("update_database", confirm=True)["error"])

    def fake_analyzer(self):
        fake = Path(__file__).with_name("fake_analyzer.py")
        self.enterContext(patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER=sys.executable))
        self.enterContext(patch.object(bsl_service, "command",
                                       lambda exe: [str(exe), "-X", "utf8", str(fake), str(self.folder)]))

    def test_name_check_warning(self):
        self.external()
        self.fake_analyzer()
        self.enterContext(patch.object(bsl_service.LanguageServer, "_platform_data",
                                       return_value=dict(source="installed", version="8.5.1.100")))
        form = self.data["path"] + "/Ext/Form/Module.bsl"
        obj = f"Documents/{self.data['doc']}/Ext/ObjectModule.bsl"
        for name, path in [("Учёт", form), ("Обмен", OUTER)]:
            args = dict(projectName=name, modulePath=path)
            saved, checked = self.call(
                ("write_module_source", dict(args, revision=self.revision(name, path),
                                             source=method("Проверка", "НетТакогоМетода();\n"), check=True)),
                ("check_module", dict(args, important=True)))
            for reply in (saved["check"], checked):
                self.assertEqual((reply["state"], reply["total"], reply["diagnostics"]), ("checked", 0, []))
                self.assertIn("неизвестные имена", reply["nameCheckWarning"])
        for path in (COMMON, obj):
            reply = self.ask("check_module", "Учёт", modulePath=path)
            self.assertEqual(reply["state"], "checked")
            self.assertNotIn("nameCheckWarning", reply)

    def test_checked_names_have_no_warning(self):
        self.external()
        self.fake_analyzer()
        form = self.data["path"] + "/Ext/Form/Module.bsl"
        for name, path in [("Учёт", form), ("Обмен", OUTER)]:
            args = dict(projectName=name, modulePath=path)
            saved, checked = self.call(
                ("write_module_source", dict(args, revision=self.revision(name, path),
                                             source=method("Проверка", "НетТакогоМетода();\n"), check=True)),
                ("check_module", args))
            for reply in (saved["check"], checked):
                self.assertEqual(reply["state"], "checked")
                self.assertEqual(reply["platform"]["source"], "builtin")
                self.assertNotIn("nameCheckWarning", reply)
            for server in self.ws.languages.values():
                server.platform = dict(source="installed", version="8.5.1.100")
                server.corpus = Corpus(self.folder, "8.5.1.100", frozenset())
            checked, = self.call(("check_module", args))
            self.assertEqual(checked["platform"]["source"], "installed")
            self.assertNotIn("nameCheckWarning", checked)

    def test_old_compile_errors_after_unrelated_edit(self):
        self.fake_analyzer()
        write(self.main, COMMON, method("Проба", "А = 1\nБ = 2;\nПрервать;\n"))

        def report(*args):
            def item(line, column, code, severity):
                return dict(code=code, severity=severity, message=code,
                            range=dict(start=dict(line=line, character=column - 1), end=dict(line=line, character=column)))
            return dict(items=[item(1, 5, "SemicolonPresence", 3), item(3, 9, "MisplacedLoopControl", 2)])

        args = dict(projectName="Учёт", modulePath=COMMON)
        edit = dict(args, revision=self.revision("Учёт", COMMON), check=True,
                    edits=[dict(oldText="Проба", newText="Проверка")])
        with patch.object(bsl_service.LanguageServer, "_collect_diagnostics", side_effect=report):
            saved, brief, important = self.call(("edit_module_source", edit),
                                                ("check_module", dict(args, includeAll=False)),
                                                ("check_module", dict(args, important=True)))
        self.assertTrue(saved["check"]["baseline"])
        for reply in (saved["check"], brief, important):
            self.assertEqual([(d["code"], d["severity"]) for d in reply["diagnostics"]],
                             [("SemicolonPresence", "error"), ("MisplacedLoopControl", "error")])
            self.assertFalse(any(d.get("new") or d.get("changed") for d in reply["diagnostics"]))

    def test_help_progress_and_cancel(self):
        self.fake_analyzer()
        (self.folder / "extract").write_text("on")
        with self.page() as page:
            self.open_module(page, COMMON)
            badge = page.locator("#bslStatus")
            expect(badge).to_contain_text("Готовится справка платформы", timeout=15000)
            # Снимок до запуска BSL пришёл после первого статуса. Других операций для опроса нет.
            page.evaluate("""() => {
                projects.progress({state: "idle", message: "", chains: [], bslProcesses: []});
                projects.showProcesses();
            }""")
            stop = page.locator('[data-chain="bsl-start-main"] .chainStop')
            expect(stop).to_be_enabled()
            stop.click()
            expect(badge).to_have_attribute("data-state", "cancelled", timeout=15000)
            self.assertEqual(self.ask("check_module", "Учёт", modulePath=COMMON)["state"], "cancelled")
            (self.folder / "extract").write_text("off")
            badge.click()
            page.locator("#bslRetry").click()
            expect(badge).to_have_attribute("data-state", "ready", timeout=15000)

    def test_check_after_edit(self):
        """Neither the old tab nor the old analyzer buffer after a refresh can prevent a disk check."""
        self.fake_analyzer()
        path = f"@{self.ws.state['projects'][-1]['id']}/{COMMON}"
        file = self.extension / COMMON
        file.write_bytes(method("Свой", "// ВНИМАНИЕ\n").replace("\n", "\r\n").encode("utf-8-sig"))
        args = dict(projectName="Дополнение", modulePath=COMMON)
        with self.page() as page:
            self.open_module(page, path)
            marker = "code => monaco.editor.getModelMarkers({resource:active.model.uri}).some(m => m.code === code)"
            page.wait_for_function(marker, arg="ВНИМАНИЕ")
            self.assertFalse(page.evaluate("active.dirty || false"))
            self.hold_read(page)
            page.evaluate("""() => {
                const rpc = bslContext.rpc;
                const gate = Promise.withResolvers();
                window.resumeDiagnostics = gate.resolve;
                bslContext.rpc = async body => {
                    if (body.action === 'diagnostic') await gate.promise;
                    return rpc(body);
                };
            }""")
            code = "DeprecatedPlatformApi"
            edit = dict(args, action="replace", name="Свой", source=method("Свой", f"// {code}\n"), revision=self.revision())
            saved, *checks = self.call(("edit_module_method", edit), *[("check_module", args)] * 5)
            self.assertEqual([item.get("state") for item in checks], ["checked"] * 5)
            for item in checks:
                self.assertEqual(item["revision"], saved["revision"])
                self.assertEqual(item["tabs"][0]["state"], "pending")
                self.assertEqual([d["code"] for d in item["diagnostics"]], [code])
            page.evaluate("resumeRead()")
            page.wait_for_function("code => active.model.getValue().includes(code) && !active.dirty", arg=code)
            result = self.ask("check_module", modulePath=COMMON)
            self.assertEqual(result["state"], "checked")
            self.assertEqual(result["tabs"][0]["state"], "current")
            page.evaluate("resumeDiagnostics()")
            page.wait_for_function(marker, arg=code)
            self.assertIn(b"\r\n", file.read_bytes())
            page.evaluate("editor.setValue('// ВНИМАНИЕ')")
            page.wait_for_function(marker, arg="ВНИМАНИЕ")
            result = self.ask("check_module", modulePath=COMMON)
            self.assertEqual(result["tabs"][0]["state"], "edited")
            self.assertEqual(result["diagnostics"], checks[0]["diagnostics"])
            self.assertTrue(page.evaluate(marker, "ВНИМАНИЕ"))
            page.evaluate("() => { bslContext.rpc = async () => ({}); }")
            result = self.ask("check_module", modulePath=COMMON)
            self.assertEqual(result["tabs"][0]["state"], "unknown")
            self.assertEqual(result["state"], "checked")

    def hold_read(self, page):
        page.evaluate("""() => {
            const read = window.fetch, gate = Promise.withResolvers();
            window.resumeRead = gate.resolve;
            window.fetch = async (...args) => {
                const response = await read(...args);
                if (response.url.includes('/api/document?')) {
                    window.readPending = true;
                    await gate.promise;
                }
                return response;
            };
        }""")

    def test_draft_is_one_undo_away(self):
        with self.page() as page:
            self.open_module(page, f"@{self.ws.state['projects'][-1]['id']}/{COMMON}")
            page.evaluate("editor.setValue('// Черновик')")
            page.wait_for_function("active.dirty")
            page.evaluate("setAutosave(600)")
            self.ask("write_module_source", modulePath=COMMON, revision=self.revision(), source=method("Агент"))
            key = "⌘Z" if sys.platform == "darwin" else "Ctrl+Z"
            expect(page.locator("#status")).to_contain_text(key, timeout=8000)
            self.assertEqual(page.evaluate("active.model.getValue(1)"), method("Агент"))
            page.evaluate("autosave()")
            self.assertFalse(page.evaluate("active.dirty"))
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            page.wait_for_function("active.dirty && editor.getValue() === '// Черновик'")
            self.assertEqual(self.text(self.extension), method("Агент"))
            page.evaluate("saveActive()")
            self.assertEqual(self.text(self.extension), "// Черновик")
            # Saving exactly the user's draft does not create an edit to undo.
            page.evaluate("editor.setValue('// Общая правка')")
            self.ask("write_module_source", modulePath=COMMON, revision=self.revision(), source="// Общая правка")
            page.wait_for_function("!active.dirty && !active.model.canUndo()")
            expect(page.locator("#status")).not_to_contain_text(key)

    def test_two_windows_and_background_tab(self):
        path = f"@{self.ws.state['projects'][-1]['id']}/{COMMON}"
        second = method("Второй", "Б = 1;\n")
        write(self.extension, COMMON, method("Свой") + second)
        with self.page() as first:
            other = first.context.new_page()
            other.goto(self.origin)
            other.wait_for_selector("#tree .row")
            for page in (first, other):
                self.open_module(page, path)
            first.evaluate("editor.executeEdits('test', [{ range:new monaco.Range(4, 5, 4, 6), text:'2' }])")
            self.open_module(first, COMMON)
            first.evaluate("Object.defineProperty(document, 'hidden', {value:true})")
            for number in (1, 2):
                source = method("Свой", f"А = {number};\n")
                self.ask("edit_module_method", modulePath=COMMON, action="replace", name="Свой",
                         revision=self.revision(), source=source)
                other.wait_for_function("s => !active.dirty && active.model.getValue(1) === s", arg=source + second)
                first.wait_for_function("""([path, s]) => tabs.some(t => t !== active && t.path === path &&
                    t.dirty && t.model.getValue(1) === s)""", arg=[path, source + second.replace("1", "2")])
            result = self.ask("check_module", modulePath=COMMON)
            self.assertIn("отключён", result["message"])
            self.assertEqual([t["state"] for t in result["tabs"]], ["current", "edited"])
            first.evaluate("autosave()")
            self.assertEqual(self.text(self.extension), source + second.replace("1", "2"))

    def test_repeated_replacement_in_background(self):
        path = f"@{self.ws.state['projects'][-1]['id']}/{COMMON}"
        with self.page() as page:
            self.open_module(page, path)
            page.evaluate("jumpLine(2)")
            page.keyboard.type("// Черновик")
            draft = page.evaluate("editor.getValue()")
            self.open_module(page, COMMON)
            for number in range(3):
                source = method("Свой", f"А = {number};\n")
                self.ask("edit_module_method", modulePath=COMMON, name="Свой", action="replace",
                         revision=self.revision(), source=source)
                page.wait_for_function("""([path, s]) => tabs.some(t => t.path === path && !t.dirty &&
                    t.model.getValue(1) === s)""", arg=[path, source])
            self.open_module(page, path)
            key = "⌘Z" if sys.platform == "darwin" else "Ctrl+Z"
            self.assertEqual(self.ask("check_module", modulePath=COMMON)["tabs"][0]["state"], "replaced")
            expect(page.locator("#status")).to_contain_text(key)
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            self.assertEqual(page.evaluate("editor.getValue()"), draft)
            self.assertTrue(page.evaluate("active.dirty"))
            expect(page.locator("#status")).not_to_contain_text(key)
            self.assertEqual(self.text(self.extension), source)

    def test_new_methods_keep_their_order(self):
        path = f"@{self.ws.state['projects'][-1]['id']}/{COMMON}"
        # Without the last line end both insertions get the same position in the editor.
        cases = [("", "Процедура А()\nКонецПроцедуры\n\nПроцедура Б()\nКонецПроцедуры"), ("// А\n", "// А\n// Б\n\n// В")]
        for before, after in cases:
            write(self.extension, COMMON, before)
            with self.page() as page, self.subTest(before):
                self.open_module(page, path)
                self.assertEqual(page.evaluate("active.model.getValue(1)"), before)
                self.ask("write_module_source", modulePath=COMMON, revision=self.revision(), source=after)
                page.wait_for_function("s => active.model.getValue(1).length === s.length", arg=after)
                self.assertEqual(page.evaluate("active.model.getValue(1)"), after)
                self.assertFalse(page.evaluate("active.dirty"))

    def test_language_change_keeps_a_replaced_draft(self):
        with self.page() as page:
            self.open_module(page, f"@{self.ws.state['projects'][-1]['id']}/{COMMON}")
            page.evaluate("editor.setValue('// Черновик')")
            page.wait_for_function("active.dirty")
            self.ask("write_module_source", modulePath=COMMON, revision=self.revision(), source=method("Агент"))
            page.wait_for_function("active.replacedDraft && !active.dirty")
            page.evaluate('() => { void ideLanguage.change("en"); }')
            expect(page.locator("#questionText")).to_contain_text("Сохраните правки")
            page.click(".question .yes")
            expect(page.locator("html")).to_have_attribute("lang", "ru")
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            page.wait_for_function("active.dirty && editor.getValue() === '// Черновик'")

    def test_closing_asks_about_a_replaced_draft(self):
        path = f"@{self.ws.state['projects'][-1]['id']}/{COMMON}"
        with self.page() as page:
            self.open_module(page, path)
            page.evaluate("editor.setValue('// Черновик')")
            page.wait_for_function("active.dirty")
            self.ask("write_module_source", modulePath=COMMON, revision=self.revision(), source=method("Агент"))
            page.wait_for_function("s => !active.dirty && active.model.getValue(1) === s", arg=method("Агент"))
            self.assertTrue(page.evaluate("!dispatchEvent(new Event('beforeunload', { cancelable: true }))"))
            page.locator("#tabs [role=tab][aria-selected=true] .tabClose").click()
            question = page.locator("dialog[open]")
            expect(question).to_contain_text("черновик заменён MCP")
            question.get_by_role("button", name="Отмена", exact=True).click()
            # The window closes first, and gives the focus back to the tab when it is removed.
            expect(page.locator("dialog.question")).to_have_count(0)
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            page.wait_for_function("active.dirty && editor.getValue() === '// Черновик'")
            page.evaluate("saveActive()")
            self.assertTrue(page.evaluate("dispatchEvent(new Event('beforeunload', { cancelable: true }))"))

    def test_external_reload_after_replacement(self):
        with self.page() as page:
            self.open_module(page, COMMON)
            page.evaluate("editor.setValue('// Черновик')")
            self.ask("write_module_source", "Учёт", modulePath=COMMON, revision=self.revision("Учёт"),
                     source=method("Агент"))
            page.wait_for_function("!active.dirty && editor.getValue().includes('Агент')")
            write(self.main, COMMON, method("ДругаяПрограмма"))
            page.wait_for_function("!active.dirty && editor.getValue().includes('ДругаяПрограмма')")
            self.assertTrue(page.evaluate("active.model.canUndo()"))
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            self.assertEqual(page.evaluate("editor.getValue()"), "// Черновик")
            self.assertEqual(self.text(self.main), method("ДругаяПрограмма"))

    def test_restored_tab_not_loaded(self):
        path = f"@{self.ws.state['projects'][-1]['id']}/{COMMON}"
        with self.page() as page:
            self.open_module(page, path)
            self.open_module(page, COMMON)
            page.evaluate("flushTabs()")
            page.reload()
            page.wait_for_function("path => active?.ready && tabs.some(t => t.path === path && !t.ready)", arg=path)
            self.assertEqual(self.ask("check_module", modulePath=COMMON)["tabs"], [])
            self.open_module(page, path)
            self.assertEqual(self.ask("check_module", modulePath=COMMON)["tabs"][0]["state"], "current")

    def test_generated_form_handler(self):
        form = f"Document.{self.data['doc']}.Form.{self.data['form']}"
        path = self.data["path"] + "/Ext/Form/Module.bsl"
        state = self.ask("get_form_layout_snapshot", "Учёт", formPath=form)
        with self.page() as page:
            self.open_module(page, path)
            page.evaluate("editor.setValue('// Черновик')")
            result = self.ask("bind_form_command", "Учёт", formPath=form, revision=state["revision"],
                              moduleRevision=state["moduleRevision"], command="Проверка", handler="Проверка",
                              createHandler=True)
            self.assertNotIn("error", result)
            page.wait_for_function("active.model.getValue().includes('Процедура Проверка(')")
            self.assertEqual(page.evaluate("active.model.getValue(1)"), self.text(self.main, path))
            # The next handler is created by the form editor, without an MCP event.
            page.click("#formDesign")
            page.click("#formEvents")
            page.select_option("#bindEvent", "OnCreateAtServer")
            page.click("#wsApply")
            expect(page.locator("#wsApply")).not_to_be_visible()
            page.wait_for_function("active.mode === 'bsl' && editor.getValue().includes('ПриСозданииНаСервере(')")
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+z")
            self.assertEqual(page.evaluate("editor.getValue()"), "// Черновик")
            self.assertIn("ПриСозданииНаСервере(", self.text(self.main, path))

    def test_open_during_write(self):
        path = f"@{self.ws.state['projects'][-1]['id']}/{COMMON}"
        with self.page() as page:
            page.evaluate("Object.defineProperty(document, 'hidden', {value:true})")
            self.hold_read(page)
            page.evaluate("path => { void window.openReference(path); }", path)
            page.wait_for_function("window.readPending")
            for name in ("Первый", "Второй"):
                self.ask("write_module_source", modulePath=COMMON, revision=self.revision(), source=method(name))
            page.evaluate("resumeRead()")
            page.wait_for_function("text => active?.ready && active.model.getValue(1) === text && !active.dirty",
                                   arg=method("Второй"))

    def test_view_and_breakpoint(self):
        source = "".join(method(f"Тест{i}", f"Значение = {i};\n") for i in range(70))
        write(self.main, COMMON, source)
        with self.page() as page:
            self.open_module(page, COMMON)
            page.evaluate("panelDock.show('dbgPoints')")
            page.evaluate("jumpLine(122, 5)")
            page.keyboard.press("F9")
            page.wait_for_selector('#dbgPoints [data-point="122"]')
            page.evaluate("editor.getAction('editor.fold').run({selectionLines:[114]})")
            page.wait_for_function("editor.getVisibleRanges().some(r => r.endLineNumber === 115)")
            place = "[editor.getPosition().lineNumber, editor.getPosition().column, editor.getVisibleRanges()[0].startLineNumber]"
            page.wait_for_timeout(300)
            line, column, top = page.evaluate(place)
            self.ask("write_module_source", "Учёт", modulePath=COMMON, revision=self.revision("Учёт"),
                     source="// Заголовок\n" + source + "// Конец\n")
            page.wait_for_selector('#dbgPoints [data-point="123"]')
            page.wait_for_function("editor.getVisibleRanges().some(r => r.endLineNumber === 116)")
            self.assertEqual(page.evaluate(place), [line + 1, column, top + 1])

    def test_points_between_changed_methods(self):
        path = self.data["path"] + "/Ext/Form/Module.bsl"
        source = (method("Первый", "А = 1;\n") + method("Второй", "Б = 2;\n") + method("Свернуть", "В = 3;\n")
                  + "&НаКлиенте\n" + method("Сумма", "Первый();\nИтог = 42;\n") + method("Последний", "Г = 4;\n"))
        write(self.main, path, source)
        changed = source.replace("А = 1;", "А = ПолучитьЗначениеПоУмолчанию();\n// Один\n// Два").replace("Г = 4;", "Г = 5;")
        with self.page() as first:
            second = first.context.new_page()
            second.goto(self.origin)
            second.wait_for_selector("#tree .row")
            for page in (first, second):
                self.open_module(page, path)
                page.evaluate("panelDock.show('dbgPoints')")
                for line in (12, 13):
                    if page == first:
                        page.evaluate("n => jumpLine(n)", line)
                        page.keyboard.press("F9")
                    page.wait_for_selector(f'#dbgPoints [data-point="{line}"]')
                page.evaluate("jumpLine(12, 4)")
                page.evaluate("editor.getAction('editor.fold').run({selectionLines:[6]})")
                page.wait_for_function("editor.getVisibleRanges().some(r => r.endLineNumber === 7)")
                page.evaluate("""() => {
                    [window.bookmark] = active.model.deltaDecorations([], [{
                        range: new monaco.Range(13, 3, 13, 3), options: {stickiness: 1}
                    }]);
                }""")
            first.evaluate(r"""editor.executeEdits('test', [{range:new monaco.Range(5, 1, 5, 1), text:'// Моя\n'}])""")
            first.evaluate("jumpLine(13, 4)")
            self.ask("write_module_source", "Учёт", modulePath=path, revision=self.revision("Учёт", path), source=changed)
            for page, extra in ((second, 0), (first, 1)):
                page.wait_for_function("editor.getValue().includes('Г = 5;')")
                points = page.locator("#dbgPoints [data-point]").evaluate_all("rows => rows.map(r => +r.dataset.point)")
                self.assertEqual(sorted(points), [14 + extra, 15 + extra])
                self.assertEqual(page.evaluate("active.model.getDecorationRange(bookmark).startLineNumber"), 15 + extra)
                self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 14 + extra)
                self.assertEqual(page.evaluate("editor.getPosition().column"), 4)
                self.assertEqual(page.evaluate("!!active.dirty"), bool(extra))
                self.assertEqual(page.evaluate("editor.getValue().includes('// Моя')"), bool(extra))
                page.wait_for_function("n => editor.getVisibleRanges().some(r => r.endLineNumber === n)", arg=9 + extra)
                page.wait_for_function("""n => active.model.getLineDecorations(n).some(
                    d => d.options.inlineClassName === 'serverCall')""", arg=14 + extra)
                page.evaluate("debugTools.flushed()")
            saved = first.request.get(self.origin + "/api/breakpoints").json()["points"]
            self.assertEqual(sorted((p["line"], p["code"]) for p in saved), [(14, "Первый();"), (15, "Итог = 42;")])
            self.assertEqual(self.text(self.main, path), changed)

    def follow(self):
        """The open modules of an extension and of an external object show what the agent writes."""
        extension = self.ws.state["projects"][-1]["id"]
        self.external()
        outer = self.ws.state["projects"][-1]["id"]
        with self.page() as page:
            for project, key, path in (("Дополнение", extension, COMMON), ("Обмен", outer, OUTER)):
                self.open_module(page, f"@{key}/{path}")
                for name in ("Первый", "Второй"):
                    self.ask("write_module_source", project, modulePath=path, revision=self.revision(project, path),
                             source=method(name))
                    page.wait_for_function("text => active.model.getValue(1) === text", arg=method(name), timeout=5000)

    def test_open_modules_follow_the_agent(self):
        self.follow()

    def test_open_modules_follow_the_agent_without_a_watcher(self):
        with patch("source_guard.watcher_command", return_value=None):
            self.follow()


if __name__ == "__main__":
    unittest.main()
