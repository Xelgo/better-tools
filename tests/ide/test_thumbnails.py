"""Thumbnails of common pictures in the navigator, on a synthetic project."""

import re
import struct
import unittest
import zlib
from base64 import b64decode
from http.client import HTTPConnection
from io import BytesIO
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4
from zipfile import ZipFile

import test_reader
import pictures


def png(red, green, blue):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    pixels = zlib.compress((b"\0" + bytes((red, green, blue, 255)) * 8 + bytes(32)) * 16)
    header = struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def bmp():
    pixels = (bytes((0, 128, 0)) * 16) * 16
    return (b"BM" + struct.pack("<IHHI", 54 + len(pixels), 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 16, 16, 1, 24, 0, len(pixels), 0, 0, 0, 0) + pixels)


def ico():
    image = png(128, 0, 128)
    return struct.pack("<HHHBBBBHHII", 0, 1, 1, 16, 16, 0, 0, 1, 32, len(image), 22) + image


GIF = (b"GIF89a\1\0\1\0\x80\0\0\xff\x80\0\0\0\0,\0\0\0\0\1\0\1\0\0\2\2D\1\0;")
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" onload="parent.executed=1">'
       b'<script>window.executed=1</script><image href="http://external.invalid/a.png" width="1" height="1"/>'
       b'<circle cx="8" cy="8" r="7" fill="black"/></svg>')
# Only the signature matters to the server. The browser test makes a real JPEG on a canvas.
JPG = b"\xff\xd8\xff\xe0 synthetic"


def archive(**files):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as target:
        manifest = "".join(
            f'<PictureVariant name="{key}.png" screenDensity="{density}" interfaceVariant="{interface}"/>'
            for key, (density, interface, _) in files.items())
        target.writestr("manifest.xml", "<Picture>" + manifest + "</Picture>")
        for key, (_, _, data) in files.items():
            target.writestr(key + ".png", data)
    return buffer.getvalue()


VARIANTS = archive(big=("xdpi", "", png(1, 1, 1)), other=("ldpi", "version8_5", png(2, 2, 2)),
                   normal=("ldpi", "", png(0, 0, 255)))


class Thumbnails(unittest.TestCase):
    api = test_reader.Reader.api

    def setUp(self):
        test_reader.Reader.setUp(self)
        self.keys = []
        self.api("workspace")

    def add(self, key, ext=None, data=None, root=None):
        root = root or self.root
        config = root / "Configuration.xml"
        config.write_text(config.read_text("utf-8-sig").replace(
            "</ChildObjects>", f"<CommonPicture>{key}</CommonPicture></ChildObjects>").replace(
            "<ChildObjects/>", f"<ChildObjects><CommonPicture>{key}</CommonPicture></ChildObjects>"), "utf-8-sig")
        (root / "CommonPictures").mkdir(exist_ok=True)
        (root / f"CommonPictures/{key}.xml").write_text(
            f'<MetaDataObject version="2.20"><CommonPicture uuid="{uuid4()}"><Properties><Name>{key}</Name>'
            "</Properties></CommonPicture></MetaDataObject>", "utf-8-sig")
        if ext:
            self.put(key, ext, data, root)
        self.keys.append(key)
        return f"CommonPictures/{key}.xml"

    def put(self, key, ext, data, root=None):
        folder = (root or self.root) / "CommonPictures" / key / "Ext"
        (folder / "Picture").mkdir(parents=True, exist_ok=True)
        path = folder / "Picture" / ("Picture." + ext)
        path.write_bytes(data)
        (folder / "Picture.xml").write_bytes(
            pictures.description(b'<MetaDataObject version="2.20"/>', path, None))

    def get(self, path, expected=200):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            client.request("GET", "/api/thumbnail?" + urlencode({"path": path}))
            response = client.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected, data[:500])
            return data, response.headers
        finally:
            client.close()

    def test_route_formats(self):
        files = dict(png=(png(255, 0, 0), "png"), jpg=(JPG, "jpeg"), gif=(GIF, "gif"), bmp=(bmp(), "bmp"),
                     ico=(ico(), "x-icon"), svg=(SVG, "svg+xml"))
        for ext, (data, mime) in files.items():
            with self.subTest(ext):
                body, headers = self.get(self.add("Формат_" + ext, ext, data))
                self.assertEqual(body, data)
                self.assertEqual(headers["Content-Type"], "image/" + mime)
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
                self.assertIn("sandbox", headers["Content-Security-Policy"])
        body, headers = self.get(self.add("Набор", "zip", VARIANTS))
        self.assertEqual((body, headers["Content-Type"]), (png(0, 0, 255), "image/png"))

    def test_route_fallbacks_and_paths(self):
        for key, ext, data in (("Мусор", "png", b"not a picture"), ("Архив", "zip", b"PK broken"),
                               ("Большая", "png", png(0, 0, 0) + bytes(pictures.THUMBNAIL_LIMIT)),
                               ("Пустая", None, None)):
            with self.subTest(key):
                self.assertEqual(self.get(self.add(key, ext, data), 204)[0], b"")
        self.get("CommonPictures/Отсутствует.xml", 204)
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "Picture.png").write_bytes(png(9, 9, 9))
        rel = self.add("Ссылка")
        folder = self.root / "CommonPictures/Ссылка/Ext"
        folder.mkdir(parents=True)
        try:
            (folder / "Picture").symlink_to(outside, target_is_directory=True)
        except OSError:
            pass  # Links need a privilege on Windows. The other cases still run.
        else:
            self.assertEqual(self.get(rel, 204)[0], b"")
        for path in ("../CommonPictures/Мусор.xml", "CommonPictures/../../outside.xml",
                     str(outside / "Picture.png"), "Configuration.xml", "CommonPictures/Мусор/Ext/Picture.xml"):
            with self.subTest(path):
                self.get(path, 400)

    def test_route_stamp_and_second_project(self):
        rel = self.add("Замена", "png", png(255, 0, 0))
        first = self.get(rel)[1]["ETag"]
        self.assertEqual(self.api("metadata-stamps", {"paths": [rel]})[rel], first[1:-1])
        self.put("Замена", "png", png(0, 255, 0) + b"\0")
        self.assertNotEqual(self.get(rel)[1]["ETag"], first)
        other = self.root.parent / "Расширение"
        other.mkdir()
        (other / "Configuration.xml").write_text(
            f'<MetaDataObject version="2.20"><Configuration uuid="{uuid4()}"><Properties><Name>Расширение</Name>'
            "<ConfigurationExtensionPurpose>AddOn</ConfigurationExtensionPurpose></Properties>"
            "<ChildObjects/></Configuration></MetaDataObject>", "utf-8-sig")
        rel = self.add("Своя", "gif", GIF, other)
        self.workspace.change(dict(op="project", path=str(other), kind="extension", owner="main",
                                   revision=self.workspace.state["revision"]))
        key = next(p["id"] for p in self.workspace.state["projects"] if p["id"] != "main")
        self.assertEqual(self.get(f"@{key}/{rel}")[0], GIF)

    def test_browser_navigator(self):
        from playwright.sync_api import expect, sync_playwright
        expect.set_options(timeout=15000)

        self.add("А_png", "png", png(255, 0, 0))
        self.add("А_jpg", "jpg", JPG)
        self.add("А_gif", "gif", GIF)
        self.add("А_bmp", "bmp", bmp())
        self.add("А_ico", "ico", ico())
        self.add("А_svg", "svg", SVG)
        self.add("А_zip", "zip", VARIANTS)
        self.add("Б_мусор", "png", b"not a picture")
        self.add("Б_обрезана", "png", png(1, 2, 3)[:30])
        self.add("Б_пустая")
        for index in range(60):
            self.add(f"В_{index:02}", "png", png(index * 4, 0, 0))
        origin = f"http://127.0.0.1:{self.server.server_port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})
                errors, requests, external = [], [], []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: m.type == "error" and errors.append(m.text))
                # Counted in the page: network events of the browser may arrive out of order.
                page.add_init_script("""(() => {
                    const real = window.fetch;
                    let running = 0;
                    window.thumbnailPeak = 0;
                    window.fetch = (url, options) => {
                        if (!String(url).startsWith('/api/thumbnail')) return real(url, options);
                        window.thumbnailPeak = Math.max(window.thumbnailPeak, ++running);
                        return real(url, options).finally(() => running--);
                    };
                })()""")
                page.on("request", lambda r: requests.append(r.url) if "/api/thumbnail" in r.url else
                        external.append(r.url) if r.url.startswith("http") and not r.url.startswith(origin) else None)
                page.goto(origin)
                jpg = page.evaluate("""() => {
                    const c = document.createElement('canvas'), x = c.getContext('2d');
                    c.width = c.height = 16; x.fillStyle = 'teal'; x.fillRect(0, 0, 16, 16);
                    return c.toDataURL('image/jpeg').split(',')[1];
                }""")
                self.put("А_jpg", "jpg", b64decode(jpg))
                row = lambda label: page.locator("#tree .row").filter(
                    has=page.locator(".label", has_text=label))
                for group in ("Общие", "Общие картинки"):
                    row(group).first.locator(".arrow").click()
                image = lambda key: row(key).locator("img.CommonPicture")

                def scroll_to(key):
                    page.evaluate("""key => {
                        const index = rows.findIndex(({ n }) => n.label === key);
                        if (index < 0) throw Error(`Picture row not found: ${key}`);
                        tree.scrollTop = index * rowHeight;
                    }""", key)
                    expect(image(key)).to_be_in_viewport()

                def settled():
                    # Every visible row that can have a thumbnail shows it.
                    page.wait_for_function("""() => {
                        const box = tree.getBoundingClientRect();
                        return [...tree.querySelectorAll('.row')].filter(r => {
                            const b = r.getBoundingClientRect(), name = r.querySelector('.label').textContent;
                            return /^[АВ]_/.test(name) && b.bottom > box.top + 1 && b.top < box.bottom - 1;
                        }).every(r => r.querySelector('img.CommonPicture')?.complete);
                    }""")

                scroll_to("А_png")
                settled()
                for key in ("А_png", "А_jpg", "А_gif", "А_bmp", "А_ico", "А_svg", "А_zip"):
                    expect(image(key)).to_have_count(1)
                for key in ("Б_мусор", "Б_обрезана", "Б_пустая"):
                    expect(row(key).locator("svg.CommonPicture")).to_have_count(1)
                visible = page.evaluate("""() => [...tree.querySelectorAll('.row')].filter(r =>
                    r.getBoundingClientRect().top < tree.getBoundingClientRect().bottom)
                    .map(r => r.querySelector('.label').textContent)""")
                asked = {parse_qs(urlsplit(url).query)["path"][0] for url in requests}
                self.assertLessEqual(asked, {f"CommonPictures/{key}.xml" for key in visible})
                self.assertLess(len(asked), len(self.keys))
                self.assertEqual(len(requests), len(set(requests)))
                # The same height and text position as a row with the icon.
                boxes = [(row(key).bounding_box()["height"], row(key).locator(".label").bounding_box()["x"])
                         for key in ("А_png", "Б_пустая")]
                self.assertEqual(boxes[0], boxes[1])
                self.assertIsNone(page.evaluate("window.executed"))
                row("А_png").click()
                expect(row("А_png")).to_have_class(re.compile("selected"))
                before = len(requests)
                scroll_to("В_59")
                settled()
                scrolled = len(requests)
                self.assertGreater(scrolled, before)
                scroll_to("А_png")
                settled()
                scroll_to("В_59")
                settled()
                scroll_to("А_png")
                settled()
                self.assertEqual(len(requests), scrolled)
                self.assertEqual(len(requests), len(set(requests)))
                self.assertIn(page.evaluate("window.thumbnailPeak"), range(1, 5))
                page.fill("#filter", "А_zip")
                expect(row("А_png")).to_have_count(0)
                expect(image("А_zip")).to_have_count(1)
                page.fill("#filter", "")
                expect(image("А_png")).to_have_count(1)
                self.assertEqual(len(requests), len(set(requests)))

                def replaced(color):
                    old = image("А_png").get_attribute("src")
                    self.put("А_png", "png", png(*color))
                    expect(image("А_png")).not_to_have_attribute("src", old, timeout=15000)

                # Without a native watcher the stamps are polled.
                replaced((0, 255, 0))
                self.put("А_png", "png", b"not a picture")
                expect(row("А_png").locator("svg.CommonPicture")).to_have_count(1, timeout=15000)
                self.put("А_png", "png", png(255, 255, 0))
                expect(image("А_png")).to_have_count(1, timeout=15000)
                # The native watcher of the running IDE names the changed files.
                self.workspace.start_guard()
                guard = self.workspace.sources.projects["main"]
                self.assertTrue(guard.initialized.wait(30))
                with page.expect_response(lambda r: "/api/source-changes" in r.url
                                          and not r.json()["polling"], timeout=15000):
                    pass
                replaced((0, 255, 255))
                self.assertEqual(errors, [])
                self.assertEqual(external, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
