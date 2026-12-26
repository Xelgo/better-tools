"""Real Git history, editor drafts and cancellation of obsolete annotations."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from playwright.sync_api import TimeoutError as ClickTimeout

from test_git_window import SNAPSHOT
from test_module_panel import Browser, COMMON, DOCUMENT, FORM, MANAGER, ROOT, descriptor, expect, open_module, write
from test_tab_signs import connect
from clean_dump import dump

sys.path.insert(0, str(ROOT / "ZCode/packages/desktop/one-c"))
import git_workspace
from metadata import Dump
from projects import Workspace


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, "-c", "user.name=Автор & код",
                                    "-c", "user.email=editor@invalid", *args]).decode().strip()


def commit(root, subject):
    git(root, "add", ".", ":(exclude).metadata", ":(exclude).BetterTools")
    git(root, "commit", "-qm", subject)
    return git(root, "rev-parse", "HEAD")


class History(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        area = base / "workspace"
        area.mkdir()
        self.root = dump(base / "repo" / "src")
        self.file = self.root / COMMON
        self.file.write_bytes("// один\r\n// два\r\n// три\r\n".encode("utf-8-sig"))
        self.workspace = Workspace(Dump(area), base / "profile/workspaces/test.json")
        self.addCleanup(self.workspace.close)
        self.workspace.change(dict(op="project", revision=0, path=str(self.root)))
        git(self.root.parent, "init", "-q")
        git(self.root, "config", "core.autocrlf", "false")
        self.first = commit(self.root, "Начало")

    def blame(self, path=COMMON, **options):
        return git_workspace.execute(self.workspace, dict(op="blame", project="main", path=path, **options))

    def test_nested_project_rename_draft_and_ignore(self):
        path = "Переименован.bsl"
        self.file.rename(self.root / path)
        commit(self.root, "Переименование")
        text = "// один\n// два!\n// три\n"
        (self.root / path).write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))
        second = commit(self.root, "Правка")
        rows = self.blame(path, text=text.replace("два!", "два!\n// новое"))["ranges"]
        self.assertEqual(sorted(rows), [[1, 1, self.first], [2, 1, second], [3, 1, ""], [4, 1, self.first]])
        (self.root.parent / ".git-blame-ignore-revs").write_text(second + "\n", encoding="ascii")
        git(self.root, "config", "blame.ignoreRevsFile", ".git-blame-ignore-revs")
        self.assertEqual(set(self.blame(path, text=text)["commits"]), {self.first})
        self.assertFalse((self.root / ".metadata").exists())

    def test_line_endings(self):
        text = "// один\n// два\n// три\n"
        crlf, mixed = text.replace("\n", "\r\n"), "// один\r\n// два\n// три\r\n"
        for name, blob, disk, convert in (("CRLF", crlf, crlf, "true"), ("LF in Git", text, crlf, "true"),
                                          ("mixed", mixed, mixed, "false")):
            with self.subTest(name):
                git(self.root, "config", "core.autocrlf", "false")
                self.file.write_bytes(blob.encode("utf-8-sig"))
                # The first case is the state after setUp.
                if blob != crlf:
                    commit(self.root, name)
                self.file.write_bytes(disk.encode("utf-8-sig"))
                git(self.root, "config", "core.autocrlf", convert)
                self.assertNotIn("", [sha for *_, sha in self.blame(text=text)["ranges"]])
                rows = self.blame(text=text.replace("два", "два!"))["ranges"]
                self.assertTrue(any(start <= 2 < start + count for start, count, sha in rows if not sha))

    def test_messages_in_utf8(self):
        git(self.root, "config", "i18n.logOutputEncoding", "windows-1251")
        found = self.blame(text="// один\n// два\n// три\n")["commits"][self.first]
        self.assertEqual((found["name"], found["message"]), ("Автор & код", "Начало"))

    def test_cancel_running_command(self):
        with patch("git_workspace.subprocess.Popen") as popen, patch("git_command.read_settings") as settings:
            settings.return_value.drivers = ()
            child = popen.return_value.__enter__.return_value
            # The output comes only after Git is stopped.
            stopped = threading.Event()
            child.stdout.read.side_effect = lambda _: stopped.wait(10) and b""
            child.kill.side_effect = stopped.set
            with self.assertRaises(git_workspace.Cancelled):
                git_workspace.run(self.root, ["blame"], gone=lambda: True)
            child.kill.assert_called_once()

    def test_unavailable(self):
        write(self.root, "new.bsl", "// ещё нет")
        for path in ("new.bsl", "../bad.bsl", ".BetterTools/data.bsl", "other.txt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.blame(path, text="")
        with self.assertRaisesRegex(ValueError, "последнем коммите"):
            self.blame("new.bsl", text="")
        for raw in (b"\0", b"x" * (git_workspace.LIMIT + 1)):
            self.file.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.blame(text="")
        self.file.write_bytes(b"// ok")
        with patch("git_workspace.subprocess.Popen", side_effect=FileNotFoundError), self.assertRaises(ValueError):
            self.blame(text="")
        (self.root.parent / ".git/shallow").write_text(self.first + "\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "истори"):
            self.blame(text="// ok")


class Annotations(Browser):
    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q")
        self.first = commit(self.root, "Начало\n\nОписание <b>правки</b>")
        self.text = (self.root / COMMON).read_text("utf-8-sig").replace("// Служебные методы примера.", "// Заголовок")
        write(self.root, COMMON, self.text)
        commit(self.root, "Заголовок")

    def test_blocks_hover_and_panel(self):
        with self.session() as page:
            page.route("**/api/git", lambda route: route.fulfill(json=SNAPSHOT)
                       if route.request.post_data_json["op"] == "status" else route.continue_())
            open_module(page, COMMON)
            page.locator("#editor .view-line").first.click(button="right")
            command = page.get_by_role("menuitem", name="Кто менял строки")
            expect(command).to_be_visible()
            # Monaco ignores clicks just after the context menu opens.
            page.wait_for_timeout(200)
            command.click()
            gutter = page.locator("#blame")
            row = gutter.locator('[data-line="2"]')
            expect(row).to_contain_text("Автор & код")
            expect(gutter.locator('[data-line="3"]')).to_have_text("")
            expect(gutter).not_to_contain_text("@")
            page.evaluate("jumpLine(3)")
            expect(page.locator("#blameStatus")).to_contain_text("Начало")
            for theme, width in (("light", 1500), ("dark", 850)):
                page.emulate_media(color_scheme=theme)
                page.set_viewport_size(dict(width=width, height=720))
                page.wait_for_function("""() => $('blame').getBoundingClientRect().right <=
                    $('editor').getBoundingClientRect().left + 1 && editor.getLayoutInfo().contentWidth > 0""")
                page.wait_for_function("width => $('blame').clientWidth < 130 === (width < 1000)", arg=width)
                row.hover()
                tip = page.locator("#blameTip")
                for part in (self.first, "editor@invalid", "Описание <b>правки</b>"):
                    expect(tip).to_contain_text(part)
                expect(tip.locator("b")).to_have_count(0)

            def press(button):
                # A new drawing of the column closes the tip.
                for attempt in range(5):
                    page.mouse.move(0, 0)
                    row.hover()
                    try:
                        return tip.get_by_text(button).click(timeout=3000)
                    except ClickTimeout:
                        if attempt == 4:
                            raise

            page.evaluate("navigator.clipboard.writeText = async text => { window.copied = text; }")
            press("Скопировать хеш")
            self.assertEqual(page.evaluate("window.copied"), self.first)
            press("Открыть коммит")
            expect(page.locator(".gitHash")).to_have_text(self.first)

    def test_other_editors_and_folds(self):
        external = self.folder / "external"
        write(external, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        module = "Обмен/Ext/ObjectModule.bsl"
        write(external, module, self.text)
        git(external, "init", "-q")
        commit(external, "Обработка")
        command = "CommonCommands/Проверка/Ext/CommandModule.bsl"
        write(self.root, "CommonCommands/Проверка.xml", descriptor("CommonCommand", "Проверка"))
        write(self.root, command, self.text)
        config = (self.root / "Configuration.xml").read_text("utf-8-sig")
        write(self.root, "Configuration.xml", config.replace("</ChildObjects>",
              "<CommonCommand>Проверка</CommonCommand></ChildObjects>"))
        commit(self.root, "Команда")
        with self.session() as page:
            prefix = connect(page, external, "external", "Обмен")
            for path, subject in ((prefix + module, "Обработка"), (command, "Команда"),
                                  (f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl", "Начало")):
                open_module(page, path)
                page.evaluate('jumpLine(1); editor.getAction("one-c.blame").run()')
                expect(page.locator("#blameStatus")).to_contain_text(subject)
            page.evaluate('show(projects.nodes[0].cfg, "xml").then(() => true)')
            page.evaluate('jumpLine(1); editor.getAction("one-c.blame").run()')
            expect(page.locator("#blameStatus")).to_contain_text("Команда")
            open_module(page, COMMON)
            page.evaluate('jumpLine(3); editor.getAction("debug.toggle").run()')
            page.evaluate('editor.getAction("one-c.blame").run()')
            row = page.locator('#blame [data-line="3"]')
            expect(row).to_be_visible()
            expect(page.locator("#editor .dbgPlain")).to_be_visible()
            page.evaluate('jumpLine(2); editor.getAction("one-c.fold").run()')
            expect(row).to_have_count(0)
            page.evaluate('editor.getAction("one-c.unfold").run()')
            expect(row).to_be_visible()
            expect(page.locator("#editor .dbgPlain")).to_be_visible()

    def test_draft_save_commit_checkout_and_switch(self):
        with self.session() as page:
            operations = []
            page.on("request", lambda r: r.url.endswith("/api/git") and operations.append(r.post_data_json["op"]))
            open_module(page, COMMON)
            root = page.evaluate("""() => {
                const { project } = projects.nodes[0], root = project.gitRoot;
                project.gitRoot = "";
                editor.getAction("one-c.blame").run();
                project.gitRoot = root;
                return root;
            }""")
            self.assertTrue(root)
            expect(page.locator("#status")).to_contain_text("не подключён к Git")
            expect(page.locator("#blame")).to_be_hidden()
            page.evaluate('editor.getAction("one-c.blame").run()')
            status = page.locator("#blameStatus")
            page.evaluate("jumpLine(1)")
            expect(status).to_contain_text("Заголовок")
            page.evaluate('editor.executeEdits("", [{range:new monaco.Range(2,1,2,1),text:"// вставка\\n"}])')
            page.evaluate("jumpLine(2)")
            expect(status).to_have_text("Не зафиксировано")
            expect(page.locator('#blame [data-line="3"]')).to_contain_text("Автор")
            page.click("#save")
            page.wait_for_function("!active.dirty")
            expect(status).to_have_text("Не зафиксировано")
            commit(self.root, "Вставка")
            expect(status).to_contain_text("Вставка", timeout=12000)
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 2)
            # The watcher of the navigator reports the commit. The column stays until the new answer.
            self.assertEqual(set(operations), {"blame"})
            self.assertTrue(page.evaluate("gitBlame.sync({}), $('blame').childElementCount > 0"))
            git(self.root, "checkout", "-q", self.first)
            page.click("#reload")
            page.wait_for_function("editor.getModel().getLineContent(1).startsWith('// Служебные')")
            page.evaluate("jumpLine(1)")
            expect(status).to_contain_text("Начало", timeout=12000)
            open_module(page, MANAGER)
            expect(page.locator("#blame")).to_be_hidden()
            open_module(page, COMMON)
            expect(status).to_contain_text("Начало")
            page.evaluate('editor.getAction("one-c.blame").run()')
            expect(page.locator("#blame")).to_be_hidden()
            expect(status).to_be_hidden()

    def test_cancel_when_leaving(self):
        with self.session() as page:
            page.evaluate("""() => {
                const post = projects.post;
                window.reads = [];
                projects.post = (body, route, signal) => {
                    if (body.op !== "blame") return post(body, route, signal);
                    reads.push(signal);
                    return new Promise((resolve, reject) => signal.onabort = () => reject(signal.reason));
                };
            }""")
            open_module(page, COMMON)
            self.assertEqual(page.evaluate("reads.length"), 0)
            page.evaluate('void editor.getAction("one-c.blame").run()')
            page.wait_for_function("reads.length === 1")
            open_module(page, MANAGER)
            self.assertTrue(page.evaluate("reads[0].aborted"))
            open_module(page, COMMON)
            page.wait_for_function("reads.length === 2")
            page.evaluate('closeOwners([ownerTab(active)])')
            self.assertTrue(page.evaluate("reads[1].aborted"))
