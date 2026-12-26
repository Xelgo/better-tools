"""Exercise the template wizard, file dialog and Monaco against a disposable Designer export."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from check_forms import descriptor, expect, name, reader, sync_playwright, write
from clean_dump import launch
from app import Conflict, revision
from creation import catalog, create as create_metadata
from metadata import Dump, xml


def exercise(base):
    root = base / "input"

    def platform(*args):
        result = subprocess.run([sys.argv[1], "infobase", *args, f"--db-path={base/'db'}", f"--data={base/'data'}"],
                                capture_output=True)
        log = result.stdout + result.stderr
        assert not result.returncode and b"[ERROR]" not in log and b"[WARN]" not in log, log.decode("utf8", "replace")

    if len(sys.argv) > 1:
        platform("create")
        platform("config", "export", root)
    else:
        write(root, "Configuration.xml", descriptor("Configuration", name()))
    keys = {}
    dump = Dump(root)
    report = create_metadata(dump, dict(kind="Report", name=name(), revision=catalog(dump)["revision"]), Conflict)
    nested = create_metadata(dump, dict(kind="Template", name=name(), path=report["item"]["path"],
                                        revision=revision(dump.path(report["item"]["path"]).read_bytes()),
                                        templateType="TextDocument"), Conflict)["item"]["path"]
    version = xml(root / "Configuration.xml").get("version")
    files = {
        "BinaryData": b"\0\xffbytes", "AddIn": b"PK\0\x80", "ActiveDocument": b"OLE\0",
        "GraphicalSchema": f'<GraphicalSchema xmlns="http://v8.1c.ru/8.3/xcf/scheme" version="{version}"/>'.encode(),
        "GeographicalSchema": b'<GeographicalSchema xmlns="http://v8.1c.ru/8.2/data/geo"/>',
    }
    with reader(root) as url, sync_playwright() as pw:
        browser = launch(pw)
        p = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(8000)

        def start():
            p.goto(url)
            p.wait_for_selector("#tree .projectRow")

        def upload(data):
            return dict(name="test.xml" if data.startswith(b"<") else "test.bin",
                        mimeType="application/octet-stream", buffer=data)

        def create(kind, attach=True):
            keys[kind] = key = name()
            p.click("#createObject")
            p.select_option("#metadataKind", "CommonTemplate")
            p.fill("#metadataName", key)
            p.select_option("#metadataTemplate", kind)
            if kind in files:
                expect(p.locator("#metadataTemplateFile")).to_be_visible()
                if attach:
                    p.set_input_files("#metadataTemplateFile", upload(files[kind]))
            else:
                expect(p.locator("#metadataTemplateFile")).to_be_hidden()
            p.click("#metadataDone")
            expect(p.locator("#metadataDialog")).to_be_hidden()
            return root / "CommonTemplates" / key / "Ext"

        def open_template(kind):
            p.evaluate("path=>openReference(path)", f"CommonTemplates/{keys[kind]}.xml")

        def export():
            with p.expect_download() as pending:
                p.click("#templateExport")
            return pending.value.path().read_bytes()

        start()
        p.evaluate("path=>openReference(path)", nested)
        assert p.evaluate("active.mode==='plaintext' && active.ready")
        p.evaluate('editor.trigger("keyboard", "paste", {text:"Отчёт"})')
        p.click("#save")
        p.wait_for_function("!active.saving && !active.dirty")
        assert (root / nested).with_suffix("").joinpath("Ext/Template.txt").read_bytes() == "Отчёт\r\n".encode("utf-8-sig")
        empty = create("GraphicalSchema", False) / "Template.xml"
        expect(p.locator("#templateExport")).to_be_disabled()
        p.set_input_files("#templateFile", upload(files["GeographicalSchema"]))
        p.click("#templateOK")
        expect(p.locator("#templateError")).to_contain_text("Нужен XML")
        assert not empty.exists()
        p.set_input_files("#templateFile", upload(files["GraphicalSchema"]))
        p.click("#templateOK")
        expect(p.locator("#templateDialog")).to_be_hidden()
        assert empty.read_bytes() == files["GraphicalSchema"]
        for kind, data in files.items():
            ext = create(kind)
            file = ext / ("Template.xml" if data.startswith(b"<") else "Template.bin")
            assert file.read_bytes() == data
            assert export() == data
            replacement = data + b" "
            p.set_input_files("#templateFile", upload(replacement))
            assert export() == replacement
            p.click("#templateCancel")
            expect(p.locator("#templateFile")).to_have_value("")
            assert file.read_bytes() == data
            open_template(kind)
            p.set_input_files("#templateFile", upload(replacement))
            p.click("#templateOK")
            expect(p.locator("#templateDialog")).to_be_hidden()
            assert file.read_bytes() == replacement
            open_template(kind)
            assert export() == replacement
            if kind == "BinaryData":
                file.write_bytes(data)
                p.set_input_files("#templateFile", upload(b"other"))
                p.click("#templateOK")
                expect(p.locator("#templateError")).to_contain_text("изменён")
                assert file.read_bytes() == data
            p.click("#templateCancel")
        create("DataCompositionAppearanceTemplate")
        p.wait_for_function("key=>active?.ready && active.n.label===key", arg=keys["DataCompositionAppearanceTemplate"])
        for kind, language, content in (("TextDocument", "plaintext", "Привет\nМир"),
                                        ("HTMLDocument", "html", "<b>Привет</b>\n<script>throw 0</script>")):
            ext = create(kind)
            file = ext / ("Template.txt" if language == "plaintext" else "Template/ru.html")
            p.wait_for_function("lang=>active?.ready && active.model?.getLanguageId()===lang", arg=language)
            p.evaluate("editor.focus()")
            p.keyboard.press("ControlOrMeta+a")
            p.evaluate('text=>editor.trigger("keyboard", "paste", {text})', content)
            assert p.evaluate("editor.getValue().replaceAll('\\r','')") == content
            expect(p.locator("#save")).to_be_enabled()
            p.click("#undoDraft")
            p.click("#redoDraft")
            p.keyboard.press("ControlOrMeta+s")
            p.wait_for_function("!active.saving && !active.dirty")
            assert file.read_text("utf-8-sig") == content and file.read_bytes().startswith(b"\xef\xbb\xbf")
            start()
            open_template(kind)
            assert p.evaluate("editor.getValue().replaceAll('\\r','')") == content
        page = file.with_name("en.html")
        page.write_bytes(b"<p>Second</p>")
        manifest = ext / "Template.xml"
        original = manifest.read_bytes()
        manifest.write_bytes(original.replace(b"</Help>", b"<Page>en</Page></Help>"))
        start()
        open_template("HTMLDocument")
        assert p.evaluate("active.path.endsWith('/ru.html')")
        p.evaluate("path=>openReference(path)", page.relative_to(root).as_posix())
        assert p.evaluate("editor.getValue()") == "<p>Second</p>"
        p.evaluate('editor.trigger("keyboard", "paste", {text:"X"})')
        p.click("#save")
        p.wait_for_function("!active.saving && !active.dirty")
        assert page.read_bytes() == b"X<p>Second</p>" and file.read_text("utf-8-sig") == content
        page.unlink()
        manifest.write_bytes(original)
        rules = "Ext/ParentConfigurations.bin"
        uid = xml(root / "Configuration.xml")[0].get("uuid")
        write(root, rules, f'{{6,1,1,{uid},1,{uid},"1.0","1С","{name()}",1,1,0,{uid},{uid},'
              '0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}')
        start()
        open_template("BinaryData")
        expect(p.locator("#templateLoad")).to_be_disabled()
        assert export() == files["BinaryData"]
        p.click("#templateCancel")
        open_template("TextDocument")
        assert p.evaluate("editor.getOption(monaco.editor.EditorOption.readOnly)")
        (root / rules).unlink()
        assert not errors, errors
        browser.close()
    if len(sys.argv) > 1:
        platform("config", "import", root)
        platform("config", "export", base / "output")
        for kind, key in keys.items():
            ext = Path("CommonTemplates", key, "Ext")
            for file in (root / ext).rglob("*"):
                if file.is_file():
                    out = base / "output" / file.relative_to(root)
                    assert out.is_file(), out
                    if file.suffix == ".bin":
                        assert file.read_bytes() == out.read_bytes()


with TemporaryDirectory() as folder:
    exercise(Path(folder))
print("Template editors OK")
