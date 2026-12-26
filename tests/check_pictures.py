"""Common picture acceptance in a disposable Designer dump and optionally a temporary 1C database."""
from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile
import subprocess
import sys

from check_forms import descriptor, write, name, reader, sync_playwright, expect
from clean_dump import launch
from app import Conflict, Dump, commit, document, save
from creation import catalog, create, xml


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
    dump = Dump(root)
    key = name()
    rel = create(dump, dict(name=key, kind="CommonPicture", synonym=key, revision=catalog(dump)["revision"]), Conflict)["item"]["path"]
    ext = (root / rel).with_suffix("") / "Ext"
    pic = ext / "Picture"
    link = ext / "Picture.xml"
    with reader(root) as url, sync_playwright() as pw:
        browser = launch(pw)
        p = browser.new_page(viewport={"width": 1350, "height": 820})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(7000)

        def opened():
            p.goto(url)
            p.wait_for_selector("#tree .projectRow")
            p.evaluate("path=>openReference(path)", rel)
            expect(p.locator("#pictureChoose")).to_be_visible()

        def saved():
            p.keyboard.press("ControlOrMeta+s")
            expect(p.locator("#save")).to_be_disabled()
            p.wait_for_function("!active.saving && !active.dirty")

        opened()
        expect(p.locator("#objectPage [data-key=AvailabilityForAppearance] input")).to_be_disabled()
        png = b64decode(p.evaluate("""() => {
          const c = document.createElement('canvas'), ctx = c.getContext('2d');
          c.width=24; c.height=16; ctx.fillStyle='red'; ctx.fillRect(0,0,24,16);
          ctx.fillStyle='blue'; ctx.fillRect(0,0,6,16); return c.toDataURL().split(',')[1];
        }"""))
        file = dict(name="icon.png", mimeType="image/png", buffer=png)
        p.locator("#objectPage [data-key=Comment] textarea").fill("Проверка")
        p.locator("#objectPage [data-key=AvailabilityForChoice] input").check()
        p.locator("#objectPage [data-key=AvailabilityForAppearance] input").check()
        p.set_input_files("#pictureFile", file)
        expect(p.locator("#pictureInfo")).to_contain_text("24 × 16")
        with p.expect_download() as download:
            p.click("#pictureExport")
        assert download.value.path().read_bytes() == png
        p.click("#pictureTransparent")
        p.click("#picturePreview")
        expect(p.locator("#pictureOpaque")).to_be_enabled()
        p.wait_for_selector("canvas#picturePreview")
        assert p.eval_on_selector("#picturePreview", """c => {
            const ctx = c.getContext('2d');
            return [ctx.getImageData(1,1,1,1).data[3],ctx.getImageData(12,8,1,1).data[3]];
        }""") == [255, 0]
        assert not link.exists()
        saved()
        assert (pic / "Picture.png").read_bytes() == png
        assert xml(link).find("Picture/TransparentPixel") is not None
        assert xml(root / rel)[0].findtext("Properties/Comment") == "Проверка"
        if len(sys.argv) > 1:
            platform("config", "import", root)
            platform("config", "export", base / "single")
            transparent = xml(base / "single" / link.relative_to(root)).find("Picture/TransparentPixel")
            assert transparent is not None and int(transparent.get("x")) >= 6
        opened()
        expect(p.locator("#pictureOpaque")).to_be_enabled()
        p.click("#pictureOpaque")
        p.click("#pictureVariants")
        p.select_option("#pictureScale", "hdpi")
        p.set_input_files("#pictureAddFile", file)
        expect(p.locator(".pictureVariant")).to_have_count(2)
        p.click("#undoDraft")
        expect(p.locator(".pictureVariant")).to_have_count(1)
        p.click("#redoDraft")
        saved()
        assert not (pic / "Picture.png").exists()
        with ZipFile(pic / "Picture.zip") as z:
            assert {v.get("screenDensity") for v in xml(z.read("manifest.xml"))} == {"ldpi", "hdpi"}
        opened()
        expect(p.locator(".pictureVariant")).to_have_count(2)
        p.evaluate("document.body.classList.add('dark')")
        p.set_viewport_size({"width": 920, "height": 700})
        assert p.eval_on_selector("#objectPage", "el => el.scrollWidth <= el.clientWidth")
        p.locator(".pictureVariant").last.click()
        expect(p.locator("#pictureInfo")).to_contain_text("200 %")
        p.click("#pictureRemove")
        expect(p.locator(".pictureVariant")).to_have_count(1)
        p.click("#undoDraft")
        expect(p.locator(".pictureVariant")).to_have_count(2)
        assert not errors, errors
        if len(sys.argv) > 1:
            platform("config", "import", root)
            platform("config", "export", base / "out")
            assert (base / "out" / (pic / "Picture.zip").relative_to(root)).is_file()
        p.click("#pictureClear")
        p.click("#undoDraft")
        expect(p.locator("#pictureExport")).to_be_enabled()
        p.click("#redoDraft")
        saved()
        assert not link.exists() and not (pic / "Picture.zip").exists()
        opened()
        expect(p.locator("#pictureClear")).to_be_disabled()
        browser.close()

    # Two platform interfaces may share an image with different case in the manifest.
    archive = pic / "Picture.zip"
    with ZipFile(archive, "w") as z:
        z.writestr("manifest.xml", '<Picture><PictureVariant name="a.png" screenDensity="ldpi"/>'
                   '<PictureVariant name="a.png" screenDensity="ldpi" interfaceVariant="version8_2" glyphWidth="16"/></Picture>')
        z.writestr("a.PNG", png)
        z.writestr("extra.txt", "keep")
    doc = document(dump, rel, (root / rel).read_bytes())
    variants = doc["picture"]["variants"]
    assert len(variants) == 2
    variants.append(dict(data=variants[0]["data"], density="hdpi"))
    doc = save(dump, dict(path=rel, revision=doc["revision"], changes={}, picture=doc["picture"]))
    with ZipFile(archive) as z:
        assert z.read("extra.txt") == b"keep"
        assert xml(z.read("manifest.xml"))[1].get("glyphWidth") == "16"
    before = archive.read_bytes(), link.read_bytes(), (root / rel).read_bytes()
    comment = next(p["id"] for p in doc["nodes"][0]["props"] if p["key"] == "Comment")
    def fail_owner(d, address, *args, **kwargs):
        if address == rel:
            raise PermissionError("owner")
        commit(d, address, *args, **kwargs)

    with patch("app.commit", fail_owner):
        try:
            save(dump, dict(path=rel, revision=doc["revision"], changes={comment: name()},
                            picture=dict(doc["picture"], variants=[])))
        except PermissionError:
            pass
        else:
            raise AssertionError("Expected simulated write failure")
    assert before == (archive.read_bytes(), link.read_bytes(), (root / rel).read_bytes())
    write(ext, "Picture.xml", "<ExtPicture/>")
    try:
        save(dump, dict(path=rel, revision=doc["revision"], changes={}, picture=doc["picture"]))
    except Conflict:
        pass
    else:
        raise AssertionError("Stale resource accepted")


with TemporaryDirectory() as folder:
    exercise(Path(folder))
print("Common pictures OK")
