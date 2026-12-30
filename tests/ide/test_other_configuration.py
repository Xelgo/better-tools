"""The base at the same address holds another configuration. The base is a folder of sources and 1C never starts."""

import re
import threading
import unittest
from shutil import copytree
from unittest.mock import patch

import test_snapshot_owner as owner
import app
from check_forms import descriptor as metadata, expect, sync_playwright, write
from infobase_sync import Update
from storage import root_key

COMPARE = Update.compare_only
MODULE, NEW = owner.MODULE, "Catalogs/Контрагенты/Ext/ObjectModule.bsl"
TEXT = 'В базе другая конфигурация: "Розница" 3.0.5. В проекте "Основа" 1.0.1. Проект и база не изменены.'
FOREIGN = "Это описание из другой конфигурации."
ABSENT = "Добавить или удалить объект нельзя: его владелец из другой конфигурации."


def configuration(name, version, *catalogs):
    return metadata("Configuration", name, "".join(f"<Catalog>{item}</Catalog>" for item in catalogs),
                    f"<Version>{version}</Version>" if version else "")


class OtherConfiguration(unittest.TestCase):
    for name in ("workspace", "change", "base", "until", "sources", "bind", "finish", "update", "synchronized",
                 "database"):
        locals()[name] = getattr(owner.SnapshotOwner, name)
    del name

    def setUp(self):
        owner.SnapshotOwner.setUp(self)
        self.enterContext(patch.object(Update, "compare_only", COMPARE))
        write(self.root, "Configuration.xml", configuration("Основа", "1.0.1", "Товары", "Склады"))
        self.db.trees[""] = copytree(self.root, self.folder / "same")

    def replace(self, name="Розница", version="3.0.5"):
        """Another root, another catalog with the same name, one catalog more and one less."""
        tree = self.folder / f"foreign {name}"
        write(tree, "Configuration.xml", configuration(name, version, "Товары", "Контрагенты"))
        for item in ("Товары", "Контрагенты"):
            write(tree, f"Catalogs/{item}.xml", metadata("Catalog", item))
            write(tree, f"Catalogs/{item}/Ext/ObjectModule.bsl", "// 2")
        self.db.trees[""] = tree
        return self.files(tree)

    def files(self, root):
        return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*")
                if path.is_file() and not {".metadata", ".BetterTools"} & set(path.relative_to(root).parts)}

    def compare(self, ws, key):
        self.db.exports.clear()
        self.change(ws, op="run", command="update", syncMode="compare", id=key)
        self.assertEqual(self.finish(ws)["state"], "review")
        return ws.platform.review

    def check(self, review):
        view = review.view()
        self.assertEqual((view["other"]["text"], view["other"]["name"]), (TEXT, '"Розница" 3.0.5'))
        rows = {row["file"]: row for row in view["rows"]}
        self.assertEqual({rel: row["reason"] for rel, row in rows.items() if row["locked"] and rel.endswith(".xml")}, {
            "Configuration.xml": FOREIGN, "Catalogs/Товары.xml": FOREIGN,
            "Catalogs/Склады.xml": ABSENT, "Catalogs/Контрагенты.xml": ABSENT,
        })
        # Files of a closed object name its descriptor. Only the module of the common catalog is left.
        self.assertIn("Catalogs/Контрагенты.xml", rows[NEW]["reason"])
        self.assertEqual([rel for rel, row in rows.items() if not row["locked"]], [MODULE])
        return rows

    def test_update_and_full_comparison(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        there, here = self.replace(), self.files(self.root)
        self.assertEqual(self.update(ws, key), ("review", []))
        # The same single export as before: the root is read from it.
        self.assertEqual(self.db.exports, [""])
        self.check(ws.platform.review)
        self.change(ws, op="cancelMerge", token=ws.platform.review.token)
        rows = self.check(self.compare(ws, key))
        self.assertEqual(self.db.exports, [""])
        self.assertEqual((self.files(self.root), self.files(self.db.trees[""])), (here, there))
        # Everything that the window leaves open can really be taken.
        self.change(ws, op="merge", token=ws.platform.review.token, confirm=True, selected=[rows[MODULE]["id"]])
        self.assertEqual(self.finish(ws)["state"], "done")
        self.assertEqual(self.files(self.root), here | {MODULE: there[MODULE]})

    def test_first_update(self):
        ws = self.workspace(self.outside)
        self.replace()
        self.assertEqual(self.update(ws, self.bind(ws)), ("review", []))
        self.check(ws.platform.review)

    def test_same_name_and_no_version(self):
        write(self.root, "Configuration.xml", configuration("Основа", "", "Товары", "Склады"))
        ws = self.workspace(self.outside)
        self.replace("Основа", "")
        self.update(ws, self.bind(ws))
        self.assertEqual(ws.platform.review.other["text"],
                         'В базе другая конфигурация: "Основа". В проекте "Основа". '
                         "Имя и версия совпадают, но идентификаторы разные. Проект и база не изменены.")

    def test_new_release_is_the_same_configuration(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        file = self.db.trees[""] / "Configuration.xml"
        text = file.read_text("utf-8-sig").replace("Основа", "ОсноваПРОФ").replace("1.0.1", "2.0.1")
        write(self.db.trees[""], "Configuration.xml", text)
        self.assertEqual(self.update(ws, key), ("review", []))
        self.assertIsNone(ws.platform.review.view()["other"])
        self.assertFalse(any(row["locked"] for row in ws.platform.review.rows))
        self.change(ws, op="cancelMerge", token=ws.platform.review.token)
        self.assertIsNone(self.compare(ws, key).view()["other"])

    def test_empty_base(self):
        ws = self.workspace(self.outside)
        key = self.bind(ws)
        tree = self.folder / "empty"
        write(tree, "Configuration.xml", configuration("Конфигурация", ""))
        self.db.trees[""] = tree
        self.db.index = lambda name: "<ConfigDumpInfo><ConfigVersions/></ConfigDumpInfo>"
        self.assertEqual(self.compare(ws, key).view()["other"], dict(
            name="", text="Конфигурация в базе пуста. Проект и база не изменены.", application=key))

    def test_extension_with_another_uuid_is_taken_as_before(self):
        ws = self.workspace(self.outside)
        self.change(ws, op="project", kind="extension", path=str(self.addon), owner="main")
        key, = self.synchronized(ws)
        write(self.db.trees[owner.ADDON], "Configuration.xml", metadata(
            "Configuration", owner.ADDON, "<Catalog>Товары</Catalog><Catalog>Склады</Catalog>", owner.EXTENSION))
        self.assertEqual(self.update(ws, key), ("review", []))
        self.assertIsNone(ws.platform.review.view()["other"])
        self.assertFalse(any(row["locked"] for row in ws.platform.review.rows))

    def test_mcp(self):
        ws = self.workspace(self.outside)
        key, = self.synchronized(ws)
        self.replace()
        project = ws.state["projects"][0]
        call = dict(op="databaseUpdate", projectName=project["label"], projectId=project["id"])
        job = ws.change(dict(call, action="start", confirm=True, applicationId=key))
        self.finish(ws)
        job = ws.change(dict(call, action="status", operationId=job["operationId"]))
        alert, = job["alerts"]
        self.assertTrue(alert.startswith(TEXT), alert)
        for words in ("Выгрузить конфигурацию/расширение в XML…", "Импортировать конфигурацию/расширение в проект…",
                      "Решение update заменит"):
            self.assertIn(words, alert)
        self.assertEqual({row["reason"] for row in job["diffs"] if row["file"] == "Configuration.xml"}, {FOREIGN})
        groups = job["groups"]
        self.assertTrue(groups)
        for row in job["diffs"]:
            self.assertNotIn("linked", row)
            if "group" in row:
                self.assertIn(row["id"], groups[row["group"]]["members"])
        pages = [ws.change(dict(call, action="status", operationId=job["operationId"], offset=i, limit=1))
                 for i in range(job["diffCount"])]
        self.assertEqual(sum(len(p["groups"]) for p in pages), len(groups))

    def test_window(self):
        ws = self.workspace(self.outside)
        self.synchronized(ws)
        # 测试目录没有 ibcmd，使用不需要快速导出选项的版本，确保能进入读取分支。
        ws.platform.versions = {"8.3.1": self.folder}
        there, here = self.replace(), self.files(self.root)
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.outside), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(8000)
                page.goto(f"http://127.0.0.1:{server.server_port}")
                page.locator(".projectRow").first.click()
                self.window(page)
                self.assertEqual(errors, [])
            finally:
                browser.close()
        self.assertEqual((self.files(self.root), self.files(self.db.trees[""])), (here, there))

    def window(self, page):
        merge, other, dialog = (page.locator(f"#{name}") for name in ("mergeDialog", "mergeOther", "wsDialog"))

        def update():
            page.keyboard.press("F7")
            expect(merge).to_be_visible()
            expect(other).to_contain_text(TEXT)

        update()
        root = page.locator('.mergeRow.leaf button[title$="Configuration.xml"]')
        expect(root).to_have_count(3)
        root.filter(has_text="Описание").click()
        expect(page.locator("#mergeMessage")).to_have_text(FOREIGN)
        page.click("#mergeResume")
        question = page.locator("dialog.question")
        expect(question).to_contain_text('Конфигурация "Розница" 3.0.5 в базе будет заменена')
        page.keyboard.press("Escape")
        expect(question).to_have_count(0)

        # Each command opens for the base of the comparison, which is closed. Marks are not lost without a question.
        page.locator(".mergeRow.leaf input:enabled").check()
        other.get_by_role("button", name="Выгрузить конфигурацию в XML…").click()
        expect(question).to_contain_text("Отметки не сохранятся.")
        question.get_by_role("button", name="Остаться").click()
        expect(question).to_have_count(0)
        expect(merge).to_be_visible()
        expect(dialog).to_be_hidden()
        # The first Escape closes the open view. Then the comparison of an update asks before the update is cancelled.
        page.keyboard.press("Escape")
        expect(page.locator("#mergePreview")).to_be_hidden()
        expect(question).to_have_count(0)
        page.keyboard.press("Escape")
        question.get_by_role("button", name="Остаться").click()
        expect(merge).to_be_visible()
        other.get_by_role("button", name="Выгрузить конфигурацию в XML…").click()
        question.get_by_role("button", name="Закрыть").click()
        expect(merge).to_be_hidden()
        expect(dialog).to_contain_text("Выгрузка конфигурации и расширений в XML")
        expect(dialog.locator(".wsExportBase")).to_contain_text("Первое")
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        update()
        # The window reads the extension list by itself, and this test never starts 1C.
        with patch("projects.list_extensions", return_value=[]) as read:
            other.get_by_role("button", name="Импортировать конфигурацию в проект…").click()
            expect(merge).to_be_hidden()
            expect(dialog).to_contain_text("Импорт конфигурации и расширений")
            expect(page.locator("#wsBase")).to_have_value(re.compile("Первое"))
            expect(page.locator("#wsExtensions")).to_have_text("Расширений нет")
            read.assert_called_once()
            self.assertEqual(read.call_args.args[1]["name"], "Первое")
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()

        # The full comparison from the menu of the base says the same.
        page.locator(".wsApp").first.click(button="right")
        page.get_by_role("menuitem", name="Полное сравнение с базой").click()
        expect(merge).to_be_visible()
        expect(other).to_contain_text(TEXT)
        expect(page.locator("#mergeResume")).to_be_hidden()
        page.click("#mergeCancel")
        expect(merge).to_be_hidden()


if __name__ == "__main__":
    unittest.main()
