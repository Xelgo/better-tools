"""Archive only the chosen managed form in a disposable linked workspace."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import expect, name, reader, sync_playwright, write
from clean_dump import launch
from check_extension_borrow import describe, descriptor, files
from extension_borrow import borrow
from metadata import Dump, xml
from object_removal import archive, ObjectTarget


def protected(dump, rel):
    data = dump.support
    raw = dump.path(rel).read_bytes()
    try:
        ObjectTarget(dump, rel, raw, {}, data, dump.permission(rel, raw, data)[0])
    except ValueError as error:
        assert "назначение формы" in str(error), error
    else:
        raise AssertionError("Assigned form is removable: " + rel)


def stale_review(dump, rel, picture):
    data = dump.support
    raw = dump.path(rel).read_bytes()
    item = ObjectTarget(dump, rel, raw, {}, data, dump.permission(rel, raw, data)[0])
    body = dict(path=rel, revision=sha256(raw).hexdigest(), confirmed=True, reviewToken=item.scan(dump)["token"])
    try:
        archive(dump, dict(body, confirmed=False), None, ValueError, lambda: None)
    except ValueError as error:
        assert "Требуется подтверждение" in str(error), error
    else:
        raise AssertionError("Unconfirmed deletion accepted")
    png = picture.read_bytes()
    picture.write_bytes(png + b"changed")
    before = files(dump.root)
    try:
        archive(dump, body, None, ValueError, lambda: None)
    except ValueError as error:
        assert "Повторите проверку" in str(error), error
    else:
        raise AssertionError("Stale confirmation accepted")
    assert files(dump.root) == before
    picture.write_bytes(png)


def rollback(dump, rel):
    before = files(dump.root)
    raw = dump.path(rel).read_bytes()
    item = ObjectTarget(dump, rel, raw, {}, dump.support, dump.permission(rel, raw)[0])
    body = dict(path=rel, revision=sha256(raw).hexdigest(), confirmed=True, reviewToken=item.scan(dump)["token"])

    def reject_commit(*args):
        assert not item.path.exists() and not item.folder.exists()
        raise OSError("write failed")

    try:
        archive(dump, body, reject_commit, ValueError, lambda: None)
    except OSError as error:
        assert str(error) == "write failed", error
    else:
        raise AssertionError("Expected a failed commit")
    assert files(dump.root) == before


def exercise(folder):
    source, target = folder / "base", folder / "extension"
    owner, adopted, sibling, own, common, button = (name() for _ in range(6))
    path = f"Catalogs/{owner}.xml"
    config = "Configuration.xml"
    def address(key):
        return f"CommonForms/{key}.xml" if key == common else f"Catalogs/{owner}/Forms/{key}.xml"

    describe(source, config, descriptor("Configuration", name(),
        f"<DefaultReportForm>CommonForm.{common}</DefaultReportForm>",
        f"<CommonForm>{common}</CommonForm><Catalog>{owner}</Catalog>"))
    describe(source, path, descriptor("Catalog", owner,
        f"<DefaultObjectForm>Catalog.{owner}.Form.{adopted}</DefaultObjectForm>",
        f"<Form>{adopted}</Form><Form>{sibling}</Form>"))
    describe(target, config, descriptor("Configuration", name(),
        "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
    base, ext = Dump(source), Dump(target)
    for key in (adopted, sibling, common, own):
        root = target if key == own else source
        kind = "CommonForm" if key == common else "Form"
        stem = address(key)[:-4]
        describe(root, stem + ".xml", descriptor(kind, key, "<FormType>Managed</FormType>"))
        write(root, stem + "/Ext/Form.xml", f"""<Form xmlns:xr="xr" version="2.21">
        <AutoCommandBar id="-1" name="{name()}"/><ChildItems>
        <Button name="{button}" id="1"><Picture><xr:Abs>Picture.png</xr:Abs></Picture></Button>
        </ChildItems><Attributes/></Form>""")
        write(root, stem + f"/Ext/Form/Items/{button}/Picture.png", name())
        if root == source:
            borrow(base, ext, address(key), dict(kind=kind, name=key))
        write(target, stem + "/Ext/Form/Module.bsl", "// " + name())
    owner_xml = (target / path).read_text("utf-8-sig")
    write(target, path, owner_xml.replace("</ChildObjects>", f"<Form>{own}</Form></ChildObjects>", 1))
    picture = address(adopted)[:-4] + f"/Ext/Form/Items/{button}/Picture.png"
    protected(base, address(adopted))
    protected(base, address(common))
    stale_review(ext, address(adopted), target / picture)
    original, initial = files(source), files(target)
    work = source / ".metadata/BetterTools/projects"

    with reader(source) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1570, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(7000)
        revision = page.request.get(url + "/api/workspace").json()["revision"]
        response = page.request.post(url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
            data=dict(op="project", path=str(target), kind="extension", owner="main", revision=revision))
        assert response.ok, response.text()
        extension = response.json()["projects"][-1]["id"]
        prefix = "@" + extension + "/"
        backup = work / next((source / ".BetterTools").glob("*/workspace.json")).parent.name / extension / "Removed"
        page.goto(url)
        expect(page.locator(".projectRow")).to_have_count(2)
        row = page.locator("#tree .row.selected .label")
        dialog = page.locator("#attributeReview")
        confirm = page.locator("#attributeConfirm")

        def select(key, project=prefix):
            page.evaluate("async path => locate(await resolveFileNode(path))", project + address(key))
            expect(row).to_have_text(key)
            assert page.evaluate("treeSelection().path") == project + address(key)

        def open_review(key, method):
            if method == "card":
                page.locator("#ownerForms [role=option]").filter(has_text=key).click(button="right")
                page.locator("#wsMenu button").filter(has_text="Удалить форму").click()
            else:
                select(key)
                if method == "delete":
                    page.locator("#tree").press("Delete")
                else:
                    row.click(button="right")
                    expect(page.locator("#context button").first).to_have_text("Открыть форму")
                    page.locator("#context button").filter(has_text="Удалить форму").click()
            expect(dialog).to_be_visible()
            expect(page.locator("#attributeName")).to_contain_text(key)
            expect(confirm).to_be_enabled()
            expect(page.locator("#attributeWarning")).to_contain_text("из расширения")
            if key != own:
                expect(page.locator("#attributeWarning")).to_contain_text("Оригинал в основной конфигурации")

        def remove(key, method):
            before = files(target)
            open_review(key, method)
            with page.expect_response("**/api/remove-object") as posted:
                confirm.click()
            result = posted.value
            assert result.ok, result.text()
            assert result.request.post_data_json["path"] == prefix + address(key)
            expect(dialog).not_to_be_visible()
            if method != "card":
                expect(page.locator("#tree")).to_be_focused()
            parent = Path(config if key == common else path)
            archived = target / result.json()["backup"]
            assert archived.parent == backup
            assert (archived / parent).read_bytes() == before[parent]
            desc = Path(address(key))
            removed = {p for p in before if p == desc or p.is_relative_to(desc.with_suffix(""))}
            assert len(removed) == 4
            for p in removed:
                assert (archived / p).read_bytes() == before[p] and not (target / p).exists()
            after = files(target)
            assert before.keys() - after.keys() == removed
            assert all(after[p] == before[p] for p in after if p != parent)
            assert key not in [e.text for e in xml(target / parent)[0].findall("ChildObjects/*")]
            assert files(source) == original

        open_review(adopted, "context")
        page.locator("#attributeCancel").click()
        assert files(target) == initial and not backup.exists()
        assert not page.evaluate("path => tabs.some(t => t.path === path)", prefix + path)
        remove(adopted, "context")
        expect(row).to_have_text(sibling)
        select(adopted, "")
        row.click(button="right")
        page.locator("#context button").filter(has_text="Добавить в расширение").click()
        page.wait_for_function("""id => active?.mode === 'form' && active.ready &&
            active.n.workspaceId === id && active.n === treeSelection()""", arg=extension)
        expect(row).to_have_text(adopted)
        assert (target / picture).read_bytes() == (source / picture).read_bytes()
        assert (target / (address(adopted)[:-4] + "/Ext/Form/Module.bsl")).read_text("utf-8-sig") == ""
        remove(common, "delete")
        page.evaluate("path => window.openReference(path)", prefix + path)
        page.locator("#objectTabs").get_by_text("Формы", exact=True).click()
        remove(own, "card")
        forms = page.locator("#ownerForms [role=option]")
        expect(forms.filter(has_text=own)).to_have_count(0)
        expect(forms.filter(has_text=adopted)).to_have_count(1)
        expect(forms.filter(has_text=sibling)).to_have_count(1)
        remove(sibling, "delete")
        select(adopted)
        page.evaluate("""async () => {
            const form = treeSelection();
            await show(form.children.find(n => n.kind === "bsl"));
            active.model.pushEditOperations([], [{range: active.model.getFullModelRange(), text: '// draft'}], () => []);
        }""")
        page.wait_for_function("active.mode === 'bsl' && active.dirty")
        before = files(target)
        select(adopted)
        page.locator("#tree").press("Delete")
        expect(page.locator("#status")).to_contain_text("Сохраните или отмените правки")
        expect(dialog).not_to_be_visible()
        assert files(target) == before and page.evaluate("active.model.getValue()") == "// draft"
        page.evaluate("active.model.undo()")
        page.wait_for_function("!active.dirty")
        remove(adopted, "delete")
        expect(row).to_have_text(owner)
        assert not page.evaluate("path => tabs.some(t => t.path.startsWith(path))", prefix + address(adopted)[:-4])
        assert not errors, errors
        browser.close()
    rollback(base, address(sibling))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory).resolve())
    print("OK: archive owned, borrowed and common forms, cancellation, protection and re-borrowing")
