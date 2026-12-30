"""BSL Analyzer in the starter: the command and the settings dialog."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE / "ZCode/packages/desktop/one-c"), str(BASE / "tests"), str(BASE / "tests/ide")]
from playwright.sync_api import expect, sync_playwright
import bsl_install
from clean_dump import launch
from metadata import Dump
from projects import Workspace
from starter import workspace
import test_starter_contract as contract

expect.set_options(timeout=15000)
DATA = b"analyzer" * 400_000
ASSET = bsl_install.Asset(bsl_install.current_target(), len(DATA), sha256(DATA).hexdigest())
CONFIG = (b"<MetaDataObject><Configuration><Properties><Name>Test</Name></Properties>"
          b"</Configuration></MetaDataObject>")


class Download(BytesIO):
    status = 200
    url = "https://example.org/file"


class Broken(Download):
    def read(self, size=-1):
        if self.tell():
            raise ConnectionResetError("Соединение разорвано")
        return super().read(size)


def files(folder):
    return {p.relative_to(folder): (p.stat().st_mtime_ns, p.stat().st_mode) for p in folder.rglob("*")}


class Command(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Рабочая область"
        self.root.mkdir()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.base / "profile"),
                                     LOCALAPPDATA=str(self.base / "empty"), ONEC_NO_LSP="", ONEC_BSL_ANALYZER=""))
        self.asset = self.enterContext(patch.object(bsl_install, "current_asset", return_value=ASSET))
        self.urlopen = self.enterContext(patch.object(bsl_install, "urlopen"))
        self.urlopen.side_effect = lambda *args, **kwargs: Download(DATA)
        self.runtime = self.root / ".metadata/BetterTools"
        self.home = self.base / "profile/one-c"
        self.target = self.home / "tools/bsl-analyzer/upstream" / f"v{bsl_install.VERSION}" / ASSET.target / ASSET.name

    def status(self, root=None):
        with patch.object(sys, "argv", ["workspace.py", "analyzer", str(root or self.root)]):
            return workspace.main()

    def install(self, root=None):
        output = StringIO()
        with patch.object(sys, "argv", ["workspace.py", "analyzer", str(root or self.root), "--install"]), \
                redirect_stdout(output):
            self.assertIsNone(workspace.main())
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def assert_clean(self):
        self.assertEqual(list((self.runtime / "tmp").iterdir()), [])

    def test_status_only_reads(self):
        before = files(self.base)
        self.assertEqual(self.status(), dict(state="missing", message="", version=bsl_install.VERSION, size=len(DATA)))
        self.assertEqual(files(self.base), before)
        self.install()
        before = files(self.base)
        with patch.object(bsl_install, "verify") as verify:
            self.assertEqual(self.status()["state"], "installed")
        verify.assert_not_called()
        self.assertEqual(files(self.base), before)
        self.assertEqual(self.urlopen.call_count, 1)

    def test_install_and_progress(self):
        *lines, result = self.install()
        self.assertEqual(result["state"], "installed")
        self.assertEqual(self.target.read_bytes(), DATA)
        steps = [line["progress"] for line in lines]
        self.assertEqual(list(dict.fromkeys(s["step"] for s in steps)),
                         ["Скачивание с GitHub", "Проверка SHA-256", "Установка для всех рабочих областей"])
        percents = [s["percent"] for s in steps if s["percent"] is not None]
        self.assertEqual(percents, sorted(set(percents)))
        self.assertGreater(len(percents), 2)
        self.assertEqual(percents[-1], 100)
        self.assertEqual((self.runtime / ".gitignore").read_text("ascii"), "*\n")
        self.assert_clean()
        self.assertEqual(self.install()[-1]["state"], "installed")
        self.assertEqual(self.urlopen.call_count, 1)

    @unittest.skipUnless(os.name == "nt", "Only in Windows a file takes the rights of its folder")
    def test_rights_of_the_profile(self):
        contract.share(self.root)
        self.install()
        self.assertFalse(contract.shared(self.target))

    def test_failed_download_and_retry(self):
        for response, message in ((Download(DATA[:-1] + b"?"), "SHA-256"), (Download(DATA[:-1]), "не полностью"),
                                  (Broken(DATA), "Соединение разорвано")):
            with self.subTest(message):
                self.urlopen.side_effect = [response]
                with self.assertRaisesRegex(ValueError, message):
                    self.install()
                self.assertFalse(self.target.exists())
                self.assert_clean()
                self.assertEqual(self.status()["state"], "missing")
        self.urlopen.side_effect = [Download(DATA)]
        self.assertEqual(self.install()[-1]["state"], "installed")

    def test_damaged_file_is_kept(self):
        self.install()
        self.target.write_bytes(b"other")
        status = self.status()
        self.assertEqual(status["state"], "damaged")
        self.assertIn("Переместите файл", status["message"])
        self.assertIn(str(self.target), status["message"])
        with self.assertRaisesRegex(ValueError, "Переместите файл"):
            self.install()
        self.assertEqual(self.target.read_bytes(), b"other")

    def test_unavailable(self):
        for state, env, asset in (("disabled", dict(ONEC_NO_LSP="1"), ASSET),
                                  ("override", dict(ONEC_BSL_ANALYZER="custom"), ASSET), ("unsupported", {}, None)):
            with self.subTest(state), patch.dict(os.environ, env):
                self.asset.return_value = asset
                status = self.status()
                self.assertEqual(status["state"], state)
                with self.assertRaises(ValueError) as error:
                    self.install()
                self.assertEqual(str(error.exception), status["message"])
        with self.assertRaisesRegex(ValueError, "Нет папки"):
            self.status(self.base / "нет")
        self.assertEqual(list(self.root.iterdir()), [])
        self.urlopen.assert_not_called()

    def reader(self, root):
        ws = Workspace(Dump(root))
        self.addCleanup(ws.close)
        return ws

    def test_reader_with_external_project(self):
        other = contract.other_disk(self.base)
        print("Another disk:", other != self.base)
        project = Path(self.enterContext(TemporaryDirectory(dir=other))).resolve() / "Проект"
        project.mkdir()
        (project / "Configuration.xml").write_bytes(CONFIG)
        self.install()
        ws = self.reader(self.root)
        ws.change(dict(op="project", path=str(project), kind="configuration", revision=ws.state["revision"]))
        self.assertEqual(ws.analyzer.select(), ("upstream", self.target))
        self.assertFalse((project / ".metadata").exists())
        self.assertEqual(self.urlopen.call_count, 1)

    def test_reader_opens_dump_directly(self):
        (self.root / "Configuration.xml").write_bytes(CONFIG)
        self.install()
        self.assertEqual(self.reader(self.root).analyzer.select(), ("upstream", self.target))
        self.assertEqual(self.status(self.base)["state"], "installed")
        self.assertEqual(self.install(self.base)[-1]["state"], "installed")
        self.assertEqual(self.reader(self.base).analyzer.select(), ("upstream", self.target))
        self.assertEqual(self.urlopen.call_count, 1)
        self.assertFalse((self.runtime / "tools").exists())

    def test_previous_install_from_another_workspace(self):
        old = self.runtime / self.target.relative_to(self.home)
        old.parent.mkdir(parents=True)
        old.write_bytes(DATA)
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "launcher.json").write_text(json.dumps([dict(path=str(self.root), name="Область")]), "utf8")
        other = self.base / "Другая"
        other.mkdir()
        before = files(self.base)
        self.assertEqual(self.status(other)["state"], "installed")
        self.assertEqual(files(self.base), before)
        self.assertEqual(self.reader(other).analyzer.select(), ("upstream", self.target))
        self.assertEqual(old.read_bytes(), DATA)
        old.write_bytes(b"changed")
        self.assertEqual(self.target.read_bytes(), DATA)
        self.urlopen.assert_not_called()

    def test_bad_previous_install_is_ignored(self):
        old = self.runtime / self.target.relative_to(self.home)
        old.parent.mkdir(parents=True)
        old.write_bytes(DATA[:-1] + b"?")
        self.assertEqual(self.status()["state"], "missing")
        self.install()
        self.assertEqual(self.urlopen.call_count, 1)
        self.assertEqual(self.target.read_bytes(), DATA)
        self.assertEqual(old.read_bytes(), DATA[:-1] + b"?")

    def test_parallel_install_in_another_workspace(self):
        other = self.base / "Другая"
        other.mkdir()

        def concurrent(*args, **kwargs):
            with self.assertRaisesRegex(ValueError, "уже выполняется"):
                self.install(other)
            return Download(DATA)

        self.urlopen.side_effect = concurrent
        self.install()
        self.assertEqual(self.status(other)["state"], "installed")
        self.assertEqual(self.urlopen.call_count, 1)


class Native(Command):
    """The starter after Python: the same files, answers and errors. Its own downloads are in test_proxy.py."""
    test_failed_download_and_retry = None

    @classmethod
    def setUpClass(cls):
        contract.Native.setUpClass()

    def setUp(self):
        super().setUp()
        self.home.mkdir(parents=True)
        (self.home / "starter-language.json").write_text('{"language":"ru"}', "utf8")
        # Nothing here may need the network.
        self.enterContext(patch.dict(os.environ, https_proxy="http://127.0.0.1:1", no_proxy=""))

    def starter(self, *args):
        asset = self.asset.return_value
        table = {asset.target: dict(size=asset.size, sha256=asset.sha256)} if asset else {}
        env = dict(os.environ, BT_TEST_ANALYZER=json.dumps(dict(version=bsl_install.VERSION, assets=table)))
        result = subprocess.run([contract.EXE, "--cli", "analyzer", *args], env=env, capture_output=True, encoding="utf8")
        if result.returncode:
            raise ValueError(result.stderr.strip())
        return json.loads(result.stdout)

    def status(self, root=None):
        status = self.starter(root or self.root)
        self.assertEqual(status, super().status(root))
        return status

    def install(self, root=None):
        try:
            lines = super().install(root)
        except ValueError as error:
            with self.assertRaisesRegex(ValueError, f"^{re.escape(str(error))}$"):
                self.starter(root or self.root, "--install")
            raise
        self.assertEqual(self.starter(root or self.root, "--install"), lines[-1])
        return lines

    def test_same_release(self):
        asset = bsl_install.ASSETS.get(ASSET.target)
        result = subprocess.run([contract.EXE, "--cli", "analyzer", self.root], capture_output=True, encoding="utf8")
        status = json.loads(result.stdout)
        self.assertEqual((status["version"], status["size"]), (bsl_install.VERSION, asset.size if asset else 0))

    def test_copy_of_a_previous_install(self):
        old = self.runtime / self.target.relative_to(self.home)
        old.parent.mkdir(parents=True)
        old.write_bytes(DATA)
        (self.home / "launcher.json").write_text(json.dumps([dict(path=str(self.root), name="Область")]), "utf8")
        other = self.base / "Другая"
        other.mkdir()
        self.assertEqual(self.starter(other, "--install")["state"], "installed")
        self.assertTrue(os.access(self.target, os.X_OK))
        old.write_bytes(b"changed")
        self.assertEqual(self.reader(other).analyzer.select(), ("upstream", self.target))
        self.assertEqual([p.name for p in self.target.parent.iterdir()], [self.target.name])

    def test_link_on_the_way(self):
        (self.root / ".metadata").mkdir()
        (self.base / "outside").mkdir()
        contract.link(self.runtime, self.base / "outside")
        with self.assertRaisesRegex(ValueError, "не должен содержать ссылок"):
            self.install()
        self.assertEqual(list((self.base / "outside").iterdir()), [])


class Terminal(unittest.TestCase):
    def test_documented_command(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        root = base / "Область"
        root.mkdir()
        env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="", ONEC_BSL_ANALYZER="",
                   https_proxy="http://127.0.0.1:1", no_proxy="")

        def run(*args):
            return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", BASE / "starter/workspace.py",
                                   "analyzer", root, *args], env=env, capture_output=True, encoding="utf8")

        status = run()
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(json.loads(status.stdout)["state"], "missing")
        self.assertEqual(list(root.iterdir()), [])
        failed = run("--install")
        self.assertEqual(failed.returncode, 1)
        self.assertRegex(failed.stderr, "^Не удалось скачать BSL Analyzer")


BRIDGE = (BASE / "starter/native/src/bridge.js").read_text("utf8")
AREAS = [dict(path=f"/areas/{n}", name=name, pinned=False, lastUsed=9 - n, ideVersion="")
         for n, name in enumerate(("Первая", "Вторая"))]
INFO = dict(versions=[], releases=[], resolved={}, paths={}, directory="/ide", source="", packaged=True,
            starterVersion="1.2.3", update=None)
MISSING = dict(state="missing", message="", version=bsl_install.VERSION, size=bsl_install.ASSETS["windows-amd64"].size)


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = launch(pw)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        # The real page and bridge of the native starter. Only the Rust side is replaced.
        self.page = self.browser.new_page(viewport=dict(width=620, height=600))
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.route("http://starter.test/**", lambda route: route.fulfill(
            path=BASE / route.request.url.removeprefix("http://starter.test/")))
        self.page.add_init_script("window.sent = []; window.ipc = {postMessage: s => sent.push(JSON.parse(s))};" + BRIDGE)
        self.page.goto("http://starter.test/starter/index.html")

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def request(self, action, path=None):
        self.page.wait_for_function("sent.length")
        sent = self.page.evaluate("sent.splice(0)")
        self.assertEqual([r["action"] for r in sent], [action])
        if path:
            self.assertEqual(sent[0]["data"]["path"], path)
        return sent[0]["id"]

    def reply(self, number, **result):
        self.page.evaluate("([id, result]) => starter.receive(id, result)", [number, result])

    def open(self, entries):
        self.reply(self.request("list"), entries=entries, info=INFO, separator="/")
        self.page.click("#manager")
        self.reply(self.request("manager"), info=INFO, manage=True)
        expect(self.page.locator("#versions")).to_be_visible()


class Dialog(Window):
    def test_repair_ibcmd_download(self):
        self.open(AREAS)
        tool = dict(state="damaged", version="0.0.15-alpha")
        self.reply(self.request("analyzer", "/areas/0"), analyzer=MISSING, ibcmdRs=tool)
        row = self.page.locator("#ibcmdRs")
        expect(row).to_contain_text("Файл повреждён")
        row.get_by_role("button", name="Скачать").click()
        self.reply(self.request("ibcmdInstall", "/areas/0"), ibcmdRs=dict(tool, state="installed"))
        expect(row).to_contain_text("Установлен")
        expect(row.locator("button")).to_have_count(0)

    def test_optional_ibcmd_download(self):
        self.open(AREAS)
        missing = dict(state="missing", version="0.0.15-alpha")
        self.reply(self.request("analyzer", "/areas/0"), analyzer=MISSING, ibcmdRs=missing)
        row = self.page.locator("#ibcmdRs")
        expect(row).to_contain_text("ibcmd-rs")
        row.get_by_role("button", name="Скачать").click()
        number = self.request("ibcmdInstall", "/areas/0")
        self.reply(0, progress=dict(step="Скачивание с GitHub", percent=25))
        expect(self.page.locator("#progress")).to_contain_text("ibcmd-rs")
        self.page.locator("#cancel").click()
        self.reply(self.request("cancel"))
        self.reply(number, error="Установка отменена.", cancelled=True)
        expect(self.page.locator("#versions .error")).to_be_empty()
        row.get_by_role("button", name="Скачать").click()
        self.reply(self.request("ibcmdInstall", "/areas/0"), error="Нет сети")
        row.get_by_role("button", name="Повторить").click()
        self.reply(self.request("ibcmdInstall", "/areas/0"), ibcmdRs=dict(missing, state="installed"))
        expect(row).to_contain_text("Установлен · 0.0.15-alpha")
        expect(row.locator("button")).to_have_count(0)
        expect(self.page.locator("#analyzer")).to_contain_text("BSL Analyzer")

    def test_download_error_and_retry(self):
        self.open(AREAS)
        self.reply(self.request("analyzer", "/areas/0"), analyzer=MISSING)
        row = self.page.locator("#analyzer")
        expect(row).to_contain_text("BSL Analyzer")
        expect(row).to_contain_text(f"Не установлен · {bsl_install.VERSION} · {round(MISSING['size'] / (1 << 20))} МБ")
        button = row.get_by_role("button", name="Скачать")
        bar = self.page.get_by_role("progressbar", name="BSL Analyzer · ")
        button.focus()
        self.page.keyboard.press("Enter")
        number = self.request("analyzerInstall", "/areas/0")
        expect(button).to_be_disabled()
        self.reply(0, progress=dict(step="Скачивание с GitHub", percent=37))
        expect(bar).to_have_js_property("value", 37)
        expect(self.page.locator("#progress")).to_have_text("BSL Analyzer · Скачивание с GitHub")
        if folder := os.environ.get("STARTER_SCREENSHOTS"):
            self.page.screenshot(path=Path(folder) / "progress.png")
        self.reply(0, progress=dict(step="Проверка SHA-256", percent=None))
        self.assertIsNone(bar.get_attribute("value"))
        self.reply(number, error="Не удалось скачать BSL Analyzer с GitHub.")
        expect(self.page.locator("#versions .error")).to_have_text("Не удалось скачать BSL Analyzer с GitHub.")
        expect(self.page.locator("#progress")).to_be_empty()
        button = row.get_by_role("button", name="Повторить")
        expect(button).to_be_focused()
        if folder:
            self.page.screenshot(path=Path(folder) / "error.png")
        self.page.keyboard.press("Enter")
        self.reply(self.request("analyzerInstall", "/areas/0"), analyzer=dict(MISSING, state="installed"))
        expect(row).to_contain_text(f"Установлен · {bsl_install.VERSION}")
        expect(button).to_have_count(0)
        expect(self.page.locator("#done")).to_be_focused()
        expect(self.page.locator("#versions .error")).to_be_empty()

    def start_install(self):
        """Presses the button near the new IDE. The clock of the page stands still."""
        self.page.clock.install()
        self.page.reload()
        self.reply(self.request("list"), entries=[], info=INFO, separator="/")
        info = dict(INFO, versions=["1.0.9"], paths={"1.0.9": "/ide"}, releases=[dict(kind="ide", version="1.0.11")])
        self.page.click("#manager")
        self.reply(self.request("manager"), info=info, manage=True)
        self.reply(self.request("analyzer"), analyzer=MISSING)
        self.page.click("#online")
        self.reply(self.request("online"), info=info, refreshed=True)
        self.page.get_by_role("button", name="Обновить").click()
        self.page.clock.pause_at(4_000_000_000_000)
        return self.request("install")

    def assert_numbers(self, *expected):
        text = self.page.locator("#updates .numbers").text_content()
        self.assertEqual(text.replace("\xa0", " "), " · ".join(expected))

    def test_numbers_of_a_download(self):
        self.start_install()
        page, step, size = self.page, "Скачиваем IDE 1.0.11…", 100 << 20
        self.reply(0, progress=dict(step="Соединяемся с GitHub…", done=0, total=0))
        expect(page.locator("#progress")).to_have_text("Соединяемся с GitHub…")
        self.assertIsNone(page.locator("#percent").get_attribute("value"))
        self.assert_numbers()
        self.reply(0, progress=dict(step=step, done=0, total=size))
        self.assert_numbers("0 %", "0 КБ из 100,0 МБ")
        for second in range(1, 41):
            # Every second event brings twice more, and the numbers must not jump.
            page.clock.run_for(250)
            self.reply(0, progress=dict(step=step, done=(second * 2 + second % 2) << 19, total=size))
        page.clock.run_for(250)
        # The numbers wait for their half of a second, the bar does not.
        self.assert_numbers("39 %", "39,5 МБ из 100,0 МБ", "4,0 МБ/с", "осталось 20 с")
        expect(page.locator("#percent")).to_have_js_property("value", 40)
        page.clock.run_for(6000)
        self.assert_numbers("40 %", "40,0 МБ из 100,0 МБ", "сервер не отвечает")
        self.reply(0, progress=dict(step="Проверяем и распаковываем пакет…", percent=7))
        self.assert_numbers("7 %")
        self.reply(0, progress=dict(step="Завершаем установку…", cancel=False))
        self.assert_numbers()
        expect(page.locator("#cancel")).to_be_disabled()

    def test_download_without_a_size(self):
        self.start_install()
        for part in range(9):
            self.reply(0, progress=dict(step="Скачиваем IDE 1.0.11…", done=part << 18, total=0))
            self.page.clock.run_for(500)
        self.assert_numbers("2,0 МБ", "512 КБ/с")
        self.assertIsNone(self.page.locator("#percent").get_attribute("value"))

    def test_cancel(self):
        number = self.start_install()
        cancel = self.page.get_by_role("button", name="Отменить")
        expect(cancel).to_have_count(0)
        self.reply(0, progress=dict(step="Скачиваем IDE 1.0.11…", done=5, total=10))
        cancel.click()
        self.reply(self.request("cancel"))
        expect(self.page.locator("#progress")).to_have_text("Отменяем…")
        expect(cancel).to_be_disabled()
        self.reply(number, error="Установка отменена.", cancelled=True)
        expect(self.page.locator("#progress")).to_have_text("Установка отменена.")
        expect(self.page.locator("#updates .error")).to_be_empty()
        expect(cancel).to_have_count(0)
        expect(self.page.locator("#percent")).to_be_hidden()
        expect(self.page.locator("#packages")).to_contain_text("IDE 1.0.9Установлена")
        expect(self.page.get_by_role("button", name="Обновить")).to_be_focused()

    def test_failed_status_and_retry(self):
        self.open(AREAS)
        self.reply(self.request("analyzer", "/areas/0"), error="Нет папки рабочей области")
        row = self.page.locator("#analyzer")
        expect(row).to_contain_text("BSL Analyzer")
        expect(row).to_contain_text("Не удалось проверить")
        expect(self.page.locator("#versions .error")).to_have_text("Нет папки рабочей области")
        self.assertEqual(self.page.evaluate("sent"), [])
        row.get_by_role("button", name="Повторить").click()
        self.reply(self.request("analyzer", "/areas/0"), analyzer=MISSING)
        expect(row.get_by_role("button", name="Скачать")).to_be_enabled()
        expect(self.page.locator("#versions .error")).to_be_empty()

    def open_proxy(self, **saved):
        self.open([])
        self.reply(self.request("analyzer"), analyzer=MISSING)
        self.page.click("#proxyOpen")
        self.reply(self.request("proxy"), proxy=saved)
        expect(self.page.locator("#proxy")).to_be_visible()

    def test_proxy_form(self):
        self.open_proxy(mode="system")
        page, error = self.page, self.page.locator("#proxy .error")
        expect(page.locator("#proxyFields")).to_be_hidden()
        expect(page.locator("#proxySystem")).to_contain_text("PAC")
        expect(page.locator("#proxyMode")).to_be_focused()
        page.select_option("#proxyMode", "manual")
        page.click("#proxySave")
        self.assertEqual(page.evaluate("sent"), [])
        for name, value in dict(Host="proxy.test", Port="3128", Login="user", Password="secret").items():
            page.fill("#proxy" + name, value)
        if folder := os.environ.get("STARTER_SCREENSHOTS"):
            page.screenshot(path=Path(folder) / "proxy.png")
        page.click("#proxyTest")
        page.wait_for_function("sent.length")
        self.assertEqual(page.evaluate("sent[0].data"), dict(mode="manual", type="http", host="proxy.test", port="3128",
                                                             login="user", password="secret"))
        # The answer is about these values, so they stay until it comes.
        for name in ("Save", "Mode", "Host"):
            expect(page.locator("#proxy" + name)).to_be_disabled()
        self.reply(self.request("proxyTest"), error="Прокси требует вход.")
        expect(error).to_have_text("Прокси требует вход.")
        expect(page.locator("#proxyTest")).to_be_focused()
        expect(page.locator("#proxyHost")).to_be_enabled()
        page.click("#proxyTest")
        self.reply(self.request("proxyTest"), proxy=dict(ok=True))
        expect(page.locator("#proxyNote")).to_have_text("GitHub доступен.")
        expect(error).to_be_empty()
        page.click("#proxySave")
        self.reply(self.request("proxySave"), proxy=dict(mode="system"))
        expect(page.locator("#proxy")).to_be_hidden()
        expect(page.locator("#versions")).to_be_visible()

    def test_proxy_password_is_not_shown(self):
        saved = dict(mode="manual", type="socks5", host="proxy.test", port="1080", login="user", secret=False, session=True)
        self.open_proxy(**dict(saved, secret=True, session=False))
        page, password = self.page, self.page.locator("#proxyPassword")
        expect(password).to_have_value("")
        expect(password).to_have_attribute("placeholder", "Сохранён")
        page.fill("#proxyHost", "other.test")
        expect(password).to_have_attribute("placeholder", "")
        page.fill("#proxyHost", "proxy.test")
        page.fill("#proxyPassword", "secret")
        page.click("#proxySave")
        self.reply(self.request("proxySave"), proxy=saved)
        # Without a protected storage the window stays open and explains it.
        expect(page.locator("#proxyNote")).to_contain_text("не записан на диск")
        expect(password).to_have_value("")
        page.click("#proxy .cancel")
        expect(page.locator("#proxy")).to_be_hidden()

    def test_proxy_password_is_lost(self):
        self.open_proxy(mode="manual", type="http", host="proxy.test", port="1", login="user", secret=False,
                        session=False, reenter=True)
        note, password = self.page.locator("#proxyNote"), self.page.locator("#proxyPassword")
        expect(note).to_contain_text("Введите его снова")
        expect(password).to_have_attribute("placeholder", "")
        password.fill("secret")
        expect(note).to_be_empty()

    def test_python(self):
        self.open([])
        self.reply(self.request("analyzer"), analyzer=MISSING)
        row, note = self.page.locator("#python"), self.page.locator("#pythonNote")
        expect(row).to_contain_text("Проверяем…")
        # The window does not wait: its other commands work before the answer.
        self.page.click("#online")
        number = self.request("online")
        self.reply(0, python=dict(state="error", status="Не найден Python 3.11 или новее.", note="Установите Python"))
        self.reply(number, info=INFO, refreshed=True)
        self.page.click("#done")
        expect(row).to_contain_text("Python для IDEНе найден Python 3.11 или новее.")
        expect(row).to_have_attribute("data-state", "error")
        expect(note).to_have_text("Установите Python")
        if folder := os.environ.get("STARTER_SCREENSHOTS"):
            self.page.screenshot(path=Path(folder) / "python.png")
        self.page.click("#done")
        self.page.click("#manager")
        self.reply(self.request("manager"), info=INFO, manage=True)
        self.reply(self.request("analyzer"), analyzer=MISSING)
        expect(row).to_contain_text("Проверяем…")
        expect(note).to_be_empty()
        self.reply(0, python=dict(state="installed", status="3.14.2", note="/usr/bin/python3"))
        expect(row).to_contain_text("3.14.2")
        expect(note).to_have_text("/usr/bin/python3")

    OFFER = dict(state="error", status="Не найден Python 3.11 или новее.", note="Установите Python",
                 install=dict(version="3.14.11", size=23_771_439))

    def screenshot(self, name):
        if folder := os.environ.get("STARTER_SCREENSHOTS"):
            self.page.screenshot(path=Path(folder) / name)

    def test_python_setup(self):
        self.open([])
        self.reply(self.request("analyzer"), analyzer=MISSING)
        page, dialog = self.page, self.page.locator("#pythonSetup")
        self.reply(0, python=self.OFFER)
        page.locator("#python").get_by_role("button", name="Установить…").click()
        expect(dialog).to_contain_text("Установить Python 3.14.11?")
        expect(dialog).to_contain_text("Astral с GitHub (23\xa0МБ)")
        expect(dialog).to_contain_text("в профиль Better Tools")
        expect(dialog).to_contain_text("Лицензия Python — PSF")
        expect(page.locator("#pythonNext")).to_be_hidden()
        self.screenshot("python-consent.png")
        page.click("#pythonCancel")
        expect(dialog).to_be_hidden()
        self.assertEqual(page.evaluate("sent"), [])

        page.locator("#python .install").click()
        page.click("#pythonInstall")
        number = self.request("pythonInstall")
        self.reply(0, progress=dict(step="Скачиваем", done=1, total=4))
        expect(page.locator("#pythonStep")).to_have_text("Скачиваем")
        expect(page.locator("#pythonPercent")).to_have_js_property("value", 25)
        expect(page.locator("#progress")).to_be_empty()
        self.screenshot("python-progress.png")
        for _ in range(4):
            page.keyboard.press("Escape")
        expect(dialog).to_be_visible()
        page.click("#pythonCancel")
        expect(page.locator("#pythonStep")).to_have_text("Отменяем…")
        self.reply(self.request("cancel"))
        expect(page.locator("#pythonStep")).to_have_text("Отменяем…")
        self.reply(number, error="Установка отменена.", cancelled=True)
        # The user wanted it, so it is not an error.
        expect(page.locator("#pythonStep")).to_have_text("Установка отменена.")
        expect(dialog.locator(".error")).to_be_empty()
        expect(page.locator("#pythonPercent")).to_be_hidden()
        self.screenshot("python-error.png")

        page.click("#pythonInstall")
        number = self.request("pythonInstall")
        expect(dialog.locator(".error")).to_be_empty()
        self.reply(0, progress=dict(step="Устанавливаем", cancel=False))
        self.assertIsNone(page.locator("#pythonPercent").get_attribute("value"))
        expect(page.locator("#pythonCancel")).to_be_disabled()
        self.reply(number, python=dict(state="installed", status="3.14.11", note="python.exe"))
        expect(dialog).to_be_hidden()
        expect(page.locator("#python")).to_contain_text("3.14.11")
        expect(page.locator("#python button")).to_have_count(0)
        self.assertEqual(page.evaluate("sent"), [])

    def test_python_update(self):
        self.open([])
        self.reply(self.request("analyzer"), analyzer=MISSING)
        self.reply(0, python=dict(self.OFFER, state="installed", status="3.13.1", note="/profile/python"))
        self.page.get_by_role("button", name="Обновить…").click()
        expect(self.page.locator("#pythonTitle")).to_have_text("Обновить Python до 3.14.11?")
        self.page.click("#pythonInstall")
        self.reply(self.request("pythonInstall"), error="Архив Python не прошёл проверку SHA-256.")
        expect(self.page.locator("#pythonSetup .error")).to_contain_text("SHA-256")
        self.page.click("#pythonInstall")
        self.reply(self.request("pythonInstall"), python=dict(state="installed", status="3.14.11", note="/new"))
        expect(self.page.locator("#pythonNote")).to_have_text("/new")

    def test_python_setup_waits_for_another_command(self):
        self.open(AREAS)
        number = self.request("analyzer", "/areas/0")
        self.reply(0, python=self.OFFER)
        button = self.page.locator("#python .install")
        expect(button).to_be_disabled()
        self.reply(number, analyzer=MISSING)
        button.click()
        expect(self.page.locator("#pythonSetup")).to_be_visible()

    def test_python_setup_before_launch(self):
        self.reply(self.request("list"), entries=AREAS, info=INFO, separator="/")
        self.page.click("#launch")
        self.reply(self.request("launch", "/areas/0"), entries=AREAS, info=INFO, selected="/areas/0", offer=self.OFFER)
        dialog = self.page.locator("#pythonSetup")
        expect(dialog).to_contain_text("После установки стартер попробует открыть IDE.")
        self.page.click("#pythonCancel")
        # The same offer when the starter is opened with a path.
        self.reply(0, entries=AREAS, info=INFO, selected="/areas/1", offer=self.OFFER)
        expect(dialog).to_be_visible()
        self.page.click("#pythonInstall")
        self.reply(self.request("pythonInstall", "/areas/1"), python=dict(state="installed", status="3.14.11", note=""))
        expect(dialog).to_be_hidden()
        self.request("launch", "/areas/1")

    def test_no_workspace(self):
        self.open([])
        self.reply(self.request("analyzer"), analyzer=MISSING)
        row = self.page.locator("#analyzer")
        expect(row).to_contain_text(f"Не установлен · {bsl_install.VERSION} · {round(MISSING['size'] / (1 << 20))} МБ")
        self.assertEqual(self.page.evaluate("sent"), [])
        row.get_by_role("button", name="Скачать").click()
        self.assertEqual(self.page.evaluate("sent[0].data"), {})
        number = self.request("analyzerInstall")
        expect(row).to_contain_text("Идёт установка")
        self.reply(0, progress=dict(step="Скачивание с GitHub", done=1, total=2))
        expect(self.page.locator("#percent")).to_have_js_property("value", 50)
        self.page.get_by_role("button", name="Остановить").click()
        self.reply(self.request("cancel"))
        self.reply(number, cancelled=True, error="Установка отменена.")
        expect(row.get_by_role("button", name="Скачать")).to_be_focused()
        row.locator("button").click()
        self.reply(self.request("analyzerInstall"), analyzer=dict(MISSING, state="installed"))
        expect(row).to_contain_text(f"Установлен · {bsl_install.VERSION}")
        expect(row.locator("button")).to_have_count(0)
        self.assertEqual(self.page.evaluate("sent"), [])

    def test_other_installer(self):
        self.open([])
        self.reply(self.request("analyzer"), analyzer=dict(MISSING, state="running"))
        row = self.page.locator("#analyzer")
        expect(row).to_contain_text("Идёт установка")
        row.get_by_role("button", name="Проверить").click()
        self.reply(self.request("analyzer"), analyzer=dict(MISSING, state="installed"))
        expect(row).to_contain_text(f"Установлен · {bsl_install.VERSION}")

    def test_late_status_of_another_workspace(self):
        self.open(AREAS)
        number = self.request("analyzer", "/areas/0")
        # A second start of the program selects another area while the first status is being read.
        self.reply(0, manage=True, info=INFO, entries=AREAS, selected="/areas/1")
        self.reply(number, analyzer=dict(MISSING, state="installed"))
        self.reply(self.request("analyzer", "/areas/1"), analyzer=MISSING)
        row = self.page.locator("#analyzer")
        expect(row).to_contain_text("BSL Analyzer")
        row.get_by_role("button", name="Скачать").click()
        self.request("analyzerInstall", "/areas/1")

    def test_unavailable(self):
        for state, label in (("disabled", "Отключён"), ("override", "Задан отдельный файл"),
                             ("unsupported", "Нет готовой сборки")):
            self.open(AREAS)
            self.reply(self.request("analyzer"), analyzer=dict(MISSING, state=state, message="Причина"))
            expect(self.page.locator("#analyzer")).to_contain_text(label)
            expect(self.page.locator("#analyzerNote")).to_have_text("Причина")
            expect(self.page.locator("#analyzer button")).to_have_count(0)
            self.page.click("#done")
            self.page.reload()


if __name__ == "__main__":
    unittest.main()
