"""Exercise direct membership and hierarchical filters in an isolated Designer export."""
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from check_metadata_scenarios import TOP, expect, object_path, reader, sync_playwright, xml
from clean_dump import launch


def exercise(root, page):
    suffix = uuid4().hex[:6]
    names = {k: "Элемент" + k + suffix for k in TOP}
    parent, child = names["Subsystem"], "Раздел" + suffix
    catalog = "Catalog." + names["Catalog"]
    command = "CommonCommand." + names["CommonCommand"]
    inherited = "Document." + names["Document"]
    unknown = str(uuid4())

    def write(rel, kind, name, props="", children=""):
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            '<MetaDataObject version="2.20" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable" '
            'xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<{kind} uuid="{uuid4()}"><Properties><Name>{name}</Name>{props}</Properties>'
            f'<ChildObjects>{children}</ChildObjects></{kind}></MetaDataObject>', encoding="utf-8-sig")
        return dest

    write("Configuration.xml", "Configuration", "Проект" + suffix, children="".join(
        f"<{kind}>{name}</{kind}>" for kind, name in names.items()))
    for kind, name in names.items():
        if kind != "Subsystem":
            title = "Учёт &amp; контроль" if kind == "CommonCommand" else name
            write(object_path(kind, name), kind, name, f"<Synonym><v8:item><v8:lang>ru</v8:lang>"
                  f"<v8:content>{title}</v8:content></v8:item></Synonym>")
    rel = object_path("Subsystem", parent)
    file = write(rel, "Subsystem", parent, "<IncludeInCommandInterface>true</IncludeInCommandInterface>"
                 f'<Content><xr:Item xsi:type="xr:MDObjectRef">{unknown}</xr:Item></Content>',
                 f"<Subsystem>{child}</Subsystem>")
    nested = write(rel[:-4] + "/" + object_path("Subsystem", child), "Subsystem", child,
                   f'<Content><xr:Item xsi:type="xr:MDObjectRef">{inherited}</xr:Item></Content>')
    with reader(root) as url:
        check(page, url, names, file, rel, nested, child, catalog, command, unknown)


def check(page, url, names, file, rel, nested, child, catalog, command, unknown):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    parent = names["Subsystem"]
    original = file.read_bytes()
    page.set_default_timeout(8000)
    page.goto(url)
    page.fill("#filter", parent)
    page.locator("#tree .label").get_by_text(parent, exact=True).first.click()
    tab = page.locator("#objectTabs").get_by_text("Состав", exact=True)
    page.locator('#objectPage [data-key="IncludeInCommandInterface"] input').uncheck()
    tab.click()
    search = page.locator("#subsystemSearch")
    tree = page.locator("#subsystemAvailable")
    selected = page.locator("#subsystemSelected")
    expect(selected).to_contain_text(unknown)
    expect(selected).not_to_contain_text(names["Document"])
    kinds = set(TOP) - {"Subsystem", "Language", "PaletteColor", "Interface", "Sequence",
                        "DocumentNumerator", "WebSocketClient", "ExternalDataSource"}
    assert set(tree.locator("[data-kind]").evaluate_all("els=>els.map(e=>e.dataset.kind)")) == kinds
    assert tree.locator(":scope > details").count() == 17
    page.keyboard.press("Control+f")
    expect(search).to_be_focused()
    search.fill("уЧЕТ &конТроль")
    expect(tree.locator("input")).to_have_count(1)
    expect(tree).to_contain_text(names["CommonCommand"])
    tree.locator("input").check()
    search.fill(names["Catalog"].lower())
    tree.locator("input").check()
    search.fill("несуществующий")
    expect(tree.locator("input")).to_have_count(0)
    expect(selected).to_contain_text(names["CommonCommand"])
    expect(selected).to_contain_text(names["Catalog"])
    search.press("Escape")
    expect(search).to_have_value("")
    expect(tree.locator("details[open]")).to_have_count(0)
    selected.get_by_role("button", name="Исключить " + names["Catalog"]).click()
    expect(selected).not_to_contain_text(names["Catalog"])
    page.click("#undoDraft")
    expect(selected).to_contain_text(names["Catalog"])
    page.click("#redoDraft")
    expect(selected).not_to_contain_text(names["Catalog"])
    page.click("#undoDraft")
    assert file.read_bytes() == original
    old = page.evaluate("active.revision")
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    saved = file.read_bytes()
    assert [e.text for e in xml(file)[0].findall("Properties/Content/Item")] == [unknown, command, catalog]
    assert xml(file)[0].findtext("Properties/IncludeInCommandInterface") == "false"
    assert xml(file)[0].findtext("ChildObjects/Subsystem") == child
    rev = page.evaluate("active.revision")
    for revision, refs, code in [(old, [], 409), (rev, [catalog, catalog], 400), (rev, ["Catalog.X"], 400),
                                 (rev, ["Sequence." + names["Sequence"]], 400)]:
        r = page.request.post(url + "/api/save", headers={"Origin": url, "X-1C-Editor": "1"},
                              data=dict(path=rel, revision=revision, changes={}, structure=dict(subsystemContent=refs)))
        assert r.status == code, r.text()
        assert file.read_bytes() == saved
    page.reload()
    page.fill("#filter", parent)
    page.locator("#tree .label").get_by_text(parent, exact=True).first.click()
    tab.click()
    expect(selected).to_contain_text(names["CommonCommand"])
    tree.locator('details[data-kind="Catalog"] > summary').click()
    expect(tree.locator("input:visible")).to_be_checked()
    tree.locator("input:visible").uncheck()
    tree.locator("input:visible").check()
    expect(page.locator("#save")).to_be_disabled()
    search.fill("xyz")
    search.press("Escape")
    expect(tree.locator("input:visible")).to_be_checked()
    page.screenshot(path=".tools/subsystem-editor.png")
    page.fill("#filter", "")
    page.click("#subsystems")
    page.locator("#subList input").first.check()
    page.click("#applySub")
    page.wait_for_function("subsystemPaths.size === 3")
    tree.locator("input:visible").uncheck()
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving && subsystemPaths.size === 2")
    page.click("#clearSub")
    page.fill("#filter", child)
    page.locator("#tree .label").get_by_text(child, exact=True).first.click()
    tab.click()
    expect(selected).to_contain_text(names["Document"])
    selected.get_by_role("button", name="Исключить " + names["Document"]).click()
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    assert not xml(nested)[0].findall("Properties/Content/Item")
    page.set_viewport_size({"width": 1050, "height": 720})
    page.emulate_media(color_scheme="dark")
    search.fill("контроль")
    tree.locator("input").check()
    page.screenshot(path=".tools/subsystem-narrow.png")
    assert page.locator("#objectPage").evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    assert xml(nested)[0].findtext("Properties/Content/Item") == command
    assert not errors, errors
    print("Subsystem editor OK", len(kinds), "kinds, search, undo, validation, filter, nested save")


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "src"
        root.mkdir()
        browser = launch(pw)
        exercise(root, browser.new_page(viewport={"width": 1550, "height": 910}))
        browser.close()
