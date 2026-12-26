"""Syntax help and common pictures for the MCP adapter, on a synthetic help file and pictures."""

import json
import os
import shutil
import struct
import subprocess
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

import test_reader
import test_thumbnails
from test_thumbnails import GIF, SVG, bmp, ico, png
import app
import platform_paths
from storage import root_key

# The tools themselves need the SDK, which the CI does not install. The rest of the way is real.
REQUEST = """const { api } = await import(process.argv[1]);
const { commonPicture, syntaxHelp } = await import(new URL("mcpReference.mjs", process.argv[1]));
const answers = [];
for (const [tool, args] of JSON.parse(process.argv[4])) {
  try {
    answers.push(tool === "help" ? await syntaxHelp(api, args)
      : commonPicture((await api("document", args.path)).picture, args.variant));
  } catch (error) {
    answers.push({ error: error.message });
  }
}
console.log(JSON.stringify(answers));"""
JPG = (b"\xff\xd8\xff\xe0\0\x04ab\xff\xff\xc4\0\x03t\xff\xc0\0\x0b\x08" + struct.pack(">HH", 20, 30)
       + b"\1\1\x11\0\xff\xd9")
METHOD = """<html><head><title>лишнее</title></head><body>
<h1 class="V8SH_pagetitle">Таблица.Добавить (Table.Add)</h1>
<p class="V8SH_title">Таблица (Table)</p><p class="V8SH_heading">Добавить (Add)</p>
<p class="V8SH_chapter">Синтаксис:</p><p>Добавить(&lt;Имя&gt;,
 &lt;Тип&gt;)</p><p class="V8SH_chapter">Параметры:</p>&lt;Имя&gt; (необязательный)<br>Тип: <a href="Table.html">Строка</a>.
<p class="V8SH_chapter">Возвращаемое значение:</p><ul><li>Строка &amp; &quot;прочее&quot;</li></ul>
<table><tr><td>А</td> <td>Б</td></tr></table>
<p class="V8SH_chapter">Доступность:</p><p>Сервер.</p>
<p class="V8SH_chapter">Пример:</p><pre>Если А Тогда
    Б = 1;
КонецЕсли;</pre>
<p class="V8SH_chapter">Использование в версии:</p><p>Доступен, начиная с версии 8.0.</p>
<hr>Подвал</body></html>"""
PLAIN = """# Таблица.Добавить (Table.Add)
## Синтаксис:
Добавить(<Имя>, <Тип>)
## Параметры:
<Имя> (необязательный)
Тип: Строка.
## Возвращаемое значение:
- Строка & "прочее"
А | Б
## Доступность:
Сервер.
## Пример:
Если А Тогда
    Б = 1;
КонецЕсли;
## Использование в версии:
Доступен, начиная с версии 8.0."""
LONG = "\n".join(f"Строка {i} длинной статьи" for i in range(900))
# Parent number, Russian and English names, page address and its text.
TOPICS = [
    (0, "Глобальный контекст", "Global context", "objects/Global context.html", "<body>Общее</body>"),
    (1, "Сообщить", "Message", "objects/Global context/methods/Message.html", "<body><h1>Сообщить (Message)</h1></body>"),
    (0, "Коллекции", "", "", None),
    (3, "Таблица", "Table", "objects/Table.html", "<body><h1>Таблица (Table)</h1></body>"),
    (4, "Методы", "Methods", "", None),
    (5, "Добавить", "Add", "objects/Table/methods/Add.html", METHOD),
    (5, "Сообщить", "Message", "objects/Table/methods/Message.html", "<body>Другое</body>"),
    (5, "Длинный", "Long", "objects/Table/methods/Long.html",
     "<body>" + "".join(f"<p>{line}</p>" for line in LONG.split("\n")) + "</body>"),
    (5, "Утраченный", "Lost", "objects/Table/methods/Lost.html", None),
    (3, "СправочникОбъект.<Имя справочника>", "CatalogObject.<Catalog name>", "objects/CatalogObject.html",
     "<body>Объект</body>"),
    (10, "Методы", "Methods", "", None),
    (11, "Записать", "Write", "objects/CatalogObject/methods/Write.html", "<body>Запись</body>"),
    (0, "Много", "", "", None),
    *((13, f"Пункт{i:02}", f"Item{i:02}", f"objects/Item{i}.html", "<body>Пункт</body>") for i in range(45)),
]


def packed(**files):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name.replace("|", "/"), "\ufeff" + text)
    return buffer.getvalue()


def container(records):
    """The file layout that syntax_help.block and syntax_help.record read."""
    def block(data):
        return b"\r\n%08x %08x %08x \r\n" % (len(data), len(data), 0x7fffffff) + data

    body, table = b"", b""
    start = 16 + 31 + 12 * len(records)
    for name, data in records.items():
        header = start + len(body)
        body += block(bytes(20) + (name + "\0").encode("utf-16-le"))
        table += struct.pack("<III", header, start + len(body), 0x7fffffff)
        body += block(data)
    return bytes(16) + block(table) + body


def help_file(topics=TOPICS):
    rows = []
    for number, (parent, title, english, page, _) in enumerate(topics, 1):
        children = [str(i) for i, topic in enumerate(topics, 1) if topic[0] == number]
        names = f'{{2,0,{{"ru","{title}"}},{{"en","{english}"}}}}'
        rows.append("{" + ",".join((str(number), str(parent), str(len(children)), *children,
                                    f'{{0,0,{names},"{"/" + page if page else ""}"}}')) + "}")
    return container({
        "Book": '\ufeff{1,"shcntx_ru"}'.encode(),
        "PackBlock": packed(toc="{" + ",\r\n".join((str(len(rows)), *rows)) + "}"),
        "FileStorage": packed(**{page.replace("/", "|"): text for _, _, _, page, text in topics if text}),
    })


@unittest.skipUnless(shutil.which("node"), "The MCP adapter needs Node.js")
class McpReference(unittest.TestCase):
    api = test_reader.Reader.api
    add = test_thumbnails.Thumbnails.add
    put = test_thumbnails.Thumbnails.put

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.programs = Path(temp.name).resolve() / "Платформа 1С"
        roots = patch("platform_paths.roots", return_value=[self.programs])
        roots.start()
        self.addCleanup(roots.stop)
        self.keys = []

    def install(self, version, data=None):
        folder = self.programs / version / ("bin" if os.name == "nt" else "")
        folder.mkdir(parents=True)
        (folder / platform_paths.program("1cv8")).touch(mode=0o700)
        if data:
            (folder / "shcntx_ru.hbk").write_bytes(data)

    def start(self):
        test_reader.Reader.setUp(self)
        self.api("workspace")
        self.server.workspace_key, self.server.mcp_enabled = root_key(self.root), True

    def ask(self, *calls):
        result = subprocess.run(
            ["node", "--input-type=module", "-e", REQUEST, (app.WEB.parent / "mcpReader.mjs").as_uri(),
             f"http://127.0.0.1:{self.server.server_port}", self.server.workspace_key, json.dumps(calls)],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def help(self, *calls):
        return self.ask(*(("help", args) for args in calls))

    def test_exact_names(self):
        self.install("8.3.27.1000", help_file())
        self.start()
        names = ("Таблица.Добавить", "table.ADD", "Добавить")
        for name, answer in zip(names, self.help(*({"query": n} for n in names)), strict=True):
            with self.subTest(name):
                self.assertEqual(answer["text"], PLAIN)
                self.assertEqual((answer["version"], answer["title"], answer["english"], answer["path"]),
                                 ("8.3.27.1000", "Добавить", "Add", "Коллекции / Таблица / Методы"))
                self.assertIsNone(answer["nextOffset"])
        names = ("СправочникОбъект.Записать", "CatalogObject.<Catalog name>.Write", "СправочникОбъект")
        self.assertEqual([a["text"] for a in self.help(*({"query": n} for n in names))],
                         ["Запись", "Запись", "Объект"])

    def test_lists_and_missing_names(self):
        self.install("8.3.27.1000", help_file())
        self.start()
        several, first, last, section, none, lost, neither, unknown = self.help(
            {"query": "Сообщить"}, {"query": "Пункт"}, {"query": "Пункт", "offset": 40}, {"query": "Коллекции"},
            {"query": "Таблица.Нет"}, {"query": "Lost"}, {}, {"id": 999})
        self.assertEqual([t["path"] for t in several["topics"]], ["Глобальный контекст", "Коллекции / Таблица / Методы"])
        self.assertEqual((several["total"], several["nextOffset"]), (2, None))
        article, = self.help({"id": several["topics"][0]["id"], "version": several["version"]})
        self.assertEqual(article["text"], "# Сообщить (Message)")
        self.assertEqual((first["total"], len(first["topics"]), first["nextOffset"]), (45, 20, 20))
        self.assertEqual((len(last["topics"]), last["nextOffset"]), (5, None))
        self.assertEqual([t["title"] for t in section["topics"]], ["Таблица", "СправочникОбъект.<Имя справочника>"])
        self.assertIn("ничего не найдено", none["error"])
        self.assertIn("отсутствует", lost["error"])
        self.assertIn("query или id", neither["error"])
        self.assertIn("нет статьи 999", unknown["error"])

    def test_long_article(self):
        self.install("8.3.27.1000", help_file())
        self.start()
        parts, offset = [], 0
        while offset is not None:
            answer, = self.help({"query": "Таблица.Длинный", "offset": offset})
            self.assertLessEqual(len(answer["text"]), 8001)
            parts.append(answer["text"])
            offset = answer["nextOffset"]
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(part.endswith("\n") for part in parts[:-1]))
        self.assertEqual("".join(parts), LONG)

    def test_versions(self):
        self.install("8.3.27.1000", help_file())
        self.install("8.5.1.2000", help_file())
        self.install("8.5.1.3000")
        self.install("8.5.1.4000", b"damaged")
        self.start()
        self.workspace.state["projects"][0]["version"] = "8.3"
        query = {"query": "Добавить"}
        project, explicit, absent, empty, damaged = self.help(
            query, *({**query, "version": v} for v in ("8.5.1.2000", "8.2", "8.5.1.3000", "8.5.1.4000")))
        self.assertEqual((project["version"], explicit["version"]), ("8.3.27.1000", "8.5.1.2000"))
        self.assertIn("Платформа 8.2 не установлена", absent["error"])
        self.assertIn("8.3.27.1000", absent["error"])
        self.assertIn("shcntx_ru.hbk", empty["error"])
        self.assertIn("Не удалось прочитать", damaged["error"])

    def test_no_platform(self):
        self.start()
        answer, = self.help({"query": "Добавить"})
        self.assertIn("не найдена платформа 1С", answer["error"])

    def test_desktop_search(self):
        from playwright.sync_api import expect, sync_playwright
        expect.set_options(timeout=15000)

        self.install("8.3.27.1000", help_file())
        self.start()
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(f"http://127.0.0.1:{self.server.server_port}")
                page.wait_for_selector("#tree .row")
                page.evaluate("syntaxHelp.open('table.add')")
                article = page.locator("#syntaxArticle")
                expect(article).to_contain_text("Table.Add")
                expect(page.locator("#syntaxCount")).to_have_text("Найдено 1")
                page.fill("#syntaxQuery", "Сообщить")
                expect(article).to_contain_text("Уточните тип")
                page.evaluate("syntaxHelp.open('Сообщить', undefined, 'global')")
                expect(article).to_contain_text("Сообщить (Message)")
                page.fill("#syntaxQuery", "СправочникОбъект.Записать")
                expect(article).to_have_text("Запись")
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def test_picture_formats(self):
        self.start()
        files = dict(png=(png(255, 0, 0), 16, 16, "image/png"), jpg=(JPG, 30, 20, "image/jpeg"),
                     gif=(GIF, 1, 1, "image/gif"), bmp=(bmp(), 16, 16, None), ico=(ico(), 16, 16, None),
                     svg=(SVG, None, None, None))
        for ext, (data, width, height, mime) in files.items():
            with self.subTest(ext):
                path = self.add("Формат_" + ext, ext, data)
                listed, answer = self.ask(("picture", {"path": path}), ("picture", {"path": path, "variant": 0}))
                info, = listed["variants"]
                self.assertEqual((info["variant"], info["density"], info["format"], info["bytes"]),
                                 (0, "ldpi", ext, len(data)))
                self.assertEqual((info.get("width"), info.get("height")), (width, height))
                if mime:
                    image, = answer["imageContent"]
                    self.assertEqual((image["type"], image["mimeType"]), ("image", mime))
                    self.assertEqual(test_thumbnails.b64decode(image["data"]), data)
                elif ext == "svg":
                    self.assertEqual(answer["svg"], SVG.decode())
                    self.assertNotIn("imageContent", answer)
                else:
                    self.assertIn(f"Формат {ext.upper()} не передаётся", answer["error"])

    def test_picture_variants_and_errors(self):
        self.start()
        path = self.add("Набор", "zip", test_thumbnails.VARIANTS)
        listed, chosen, unknown = self.ask(
            ("picture", {"path": path}), ("picture", {"path": path, "variant": 1}), ("picture", {"path": path, "variant": 3}))
        self.assertEqual([(v["density"], v.get("interface")) for v in listed["variants"]],
                         [("xdpi", None), ("ldpi", "version8_5"), ("ldpi", None)])
        self.assertEqual(test_thumbnails.b64decode(chosen["imageContent"][0]["data"]), png(2, 2, 2))
        self.assertIn("Всего вариантов: 3", unknown["error"])
        wide = bytearray(png(0, 0, 0))
        wide[16:20] = struct.pack(">I", 9000)
        cases = dict(Мусор=("png", b"not a picture", "Не удалось открыть"), Обрезана=("png", png(1, 2, 3)[:30], "повреждён"),
                     ОбрезанаJpg=("jpg", JPG[:12], "повреждён"), Широкая=("png", bytes(wide), "8000 пикселей"),
                     Большая=("png", png(0, 0, 0) + bytes(1024 * 1024), "больше 1 МБ"),
                     БольшаяSvg=("svg", SVG.replace(b"</svg>", b" " * 20000 + b"</svg>"), "SVG больше"),
                     Пустая=(None, None, "нет файла"))
        for key, (ext, data, message) in cases.items():
            with self.subTest(key):
                answer, = self.ask(("picture", {"path": self.add(key, ext, data), "variant": 0}))
                self.assertIn(message, answer["error"])
        answer, = self.ask(("picture", {"path": "Configuration.xml"}))
        self.assertIn("Нужна общая картинка", answer["error"])

    def test_second_project(self):
        self.install("8.3.27.1000", help_file())
        self.install("8.5.1.2000", help_file())
        self.start()
        path = self.add("Общая", "png", png(1, 1, 1))
        other = self.root.parent / "Расширение"
        other.mkdir()
        (other / "Configuration.xml").write_text(
            f'<MetaDataObject version="2.20"><Configuration uuid="{uuid4()}"><Properties><Name>Расширение</Name>'
            "<ConfigurationExtensionPurpose>AddOn</ConfigurationExtensionPurpose></Properties>"
            "<ChildObjects/></Configuration></MetaDataObject>", "utf-8-sig")
        self.add("Общая", "gif", GIF, other)
        self.workspace.change(dict(op="project", path=str(other), kind="extension", owner="main",
                                   revision=self.workspace.state["revision"]))
        for project in self.workspace.state["projects"]:
            project["version"] = "8.3" if project["id"] == "main" else "8.5"
        picture, article = self.ask(("picture", {"path": path, "variant": 0}), ("help", {"query": "Добавить"}))
        self.assertEqual(picture["format"], "png")
        self.assertEqual(article["version"], "8.3.27.1000")


if __name__ == "__main__":
    unittest.main()
