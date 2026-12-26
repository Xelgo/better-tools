"""Keyboard and mouse acceptance for metadata completion in the navigator."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch


def members(root, name):
    directory = root / "Catalogs" / name
    for kind, child, resource, data in [
        ("Form", "Экран", "Form.xml", '<Form version="2.20"><ChildItems/><Attributes/></Form>'),
        ("Template", "Печать", "Template.txt", "Текст макета"),
    ]:
        path = directory / (kind + "s") / (child + name)
        (path / "Ext").mkdir(parents=True)
        (path / "Ext" / resource).write_text(data, encoding="utf8")
        prop = "<TemplateType>TextDocument</TemplateType>" if kind == "Template" else "<FormType>Managed</FormType>"
        path.with_suffix(".xml").write_text(
            f'<MetaDataObject version="2.20"><{kind} uuid="{uuid4()}"><Properties><Name>{child}{name}</Name>'
            f'{prop}</Properties></{kind}></MetaDataObject>', encoding="utf8",
        )
    def attribute():
        return f'<Attribute uuid="{uuid4()}"><Properties><Name>Поле{name}</Name></Properties></Attribute>'

    return (
        f'{attribute()}<TabularSection uuid="{uuid4()}"><Properties><Name>Строки{name}</Name></Properties>'
        f'<ChildObjects>{attribute()}</ChildObjects></TabularSection><Form>Экран{name}</Form><Template>Печать{name}</Template>'
    )


def project(root, name):
    root.mkdir()
    objects = [
        ("Subsystem", "Справка" + name), ("Catalog", name + "Архив"),
        ("Catalog", name), ("InformationRegister", name),
    ]
    children = "".join(f"<{kind}>{label}</{kind}>" for kind, label in objects)
    for kind, label in [("Configuration", root.name), *objects]:
        file = root / ("Configuration.xml" if kind == "Configuration" else f"{kind}s/{label}.xml")
        file.parent.mkdir(exist_ok=True)
        content = f"<Content><Item>Catalog.{name}</Item></Content>" if kind == "Subsystem" else ""
        nested = members(root, label) if kind == "Catalog" else ""
        file.write_text(
            f'<MetaDataObject version="2.20"><{kind} uuid="{uuid4()}"><Properties><Name>{label}</Name>'
            f'<Comment>{root.name}</Comment>{content}</Properties><ChildObjects>'
            f'{children if kind == "Configuration" else nested}</ChildObjects></{kind}></MetaDataObject>',
            encoding="utf8",
        )


def nested_search(page, field, choices, name, count):
    owner = "Справочник." + name + "."
    form = "Экран" + name
    # Hold the first branch read across Escape. Releasing it must not open an editor or a popup.
    page.evaluate("""() => {
        const original = window.fetch;
        const gate = new Promise(resolve => window.releaseBranch = resolve);
        window.fetch = async (...args) => {
            const response = await original(...args);
            if (String(args[0]).startsWith('/api/branch?')) {
                window.waitingForBranch = true;
                await gate;
            }
            return response;
        };
    }""")
    field.fill("Справочник." + name + "Архив.Формы." + form + "Архив")
    field.press("Enter")
    page.wait_for_function("window.waitingForBranch")
    field.press("Escape")
    page.evaluate("window.releaseBranch()")
    page.wait_for_function("label => projects.nodes.every(p => projects.objects('Catalog', p)"
                           ".find(n => n.label === label).children)", arg=name + "Архив")
    expect(field).to_have_value("")
    expect(page.locator("#treeHints")).to_be_hidden()
    assert not page.evaluate("!!active")
    field.fill(owner + "Формы." + form)
    field.press("Enter")
    page.wait_for_function("label => active?.ready && active.mode === 'form' && active.n.label === label", arg=form)
    field.fill(owner)
    field.press("Control+Space")
    expect(choices).to_have_count(4 * count)
    choices.filter(has_text="Реквизиты").first.click()
    expect(field).to_have_value(owner + "Реквизиты.")
    expect(choices.first).to_contain_text("Поле" + name)
    field.press("Tab")
    expect(field).to_have_value(owner + "Реквизиты.Поле" + name)
    field.press("Enter")
    page.wait_for_function("() => active?.ready && active.ref === selected.ref && selected.kind === 'Attribute'")
    expect(page.locator("#tree .selected .label mark")).to_have_text("Поле" + name)
    field.fill(owner + "ТабличныеЧа")
    field.press("Control+Space")
    expect(choices.first).to_contain_text("ТабличныеЧасти")
    field.press("Tab")
    expect(field).to_have_value(owner + "ТабличныеЧасти.")
    field.press("Enter")
    page.wait_for_function("() => active?.ref === selected.ref && selected.kind === 'TabularSection'")
    section = owner + "ТабличныеЧасти.Строки" + name
    field.fill(section + ".Реквизиты.Поле" + name)
    field.press("Enter")
    page.wait_for_function("""() => active?.ref === selected.ref && selected.kind === 'Attribute'
        && selected.parent.parent.kind === 'TabularSection'""")
    expect(page.locator("#outline .picked")).to_have_text("Поле" + name)
    field.fill(owner + "Макеты.")
    expect(choices.first).to_contain_text("Печать" + name)
    choices.first.click()
    page.wait_for_function("() => active?.ready && active.mode === 'plaintext'")
    field.fill(owner + "Формы.Отсутствует")
    field.press("Enter")
    expect(page.locator("#tree")).to_have_text("Объекты не найдены")
    expect(page.locator("#treeHints")).to_be_hidden()
    field.press("Escape")


def exercise(browser, root, sources, name):
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root.parent / "profile"), ONEC_NO_LSP="1")
    reader = subprocess.Popen(
        [sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", str(root), "--port", "0"],
        env=env, stdout=subprocess.PIPE, text=True,
    )
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(8000)
    try:
        page.goto(reader.stdout.readline().strip())
        for source in sources:
            page.click("#addProject")
            page.fill("#wsPath", str(source))
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
        field = page.locator("#filter")
        choices = page.locator("#treeHints [role=option]")
        expect(field).to_be_enabled()
        nested_search(page, field, choices, name, len(sources) or 1)
        page.keyboard.press("Control+p")
        field.press("Control+Space")
        expect(choices.filter(has_text="Справочник")).to_have_count(1)
        field.fill("спра")
        field.press("Control+Space")
        field.press("Tab")
        expect(field).to_have_value("Справочник.")
        count = len(sources) or 1
        expect(choices).to_have_count(2 * count)
        field.press("ArrowDown")
        expect(choices.nth(1)).to_have_attribute("aria-selected", "true")
        field.press("ArrowUp")
        expect(choices.first).to_have_attribute("aria-selected", "true")
        field.press("Escape")
        expect(field).to_have_value("Справочник.")
        expect(page.locator("#treeHints")).to_be_hidden()
        field.press("Escape")
        expect(field).to_have_value("")
        field.fill("справочник . " + name.lower().replace("ё", "е"))
        expect(choices.first).to_be_visible()
        field.press("Escape")
        field.press("Enter")
        expect(page.locator("#tree .selected .label mark")).to_have_text(name)
        expect(page.locator("#tree .row:has(.InformationRegister)")).to_have_count(0)
        field.fill("РегистрСведений." + name[:4])
        expect(choices).to_have_count(count)
        choices.first.click()
        expect(field).to_have_value("РегистрСведений." + name)
        expect(page.locator("#tree .selected .InformationRegister")).to_be_visible()
        field.fill("Справочник." + name)
        field.press("Control+Space")
        if sources:
            expect(choices.locator("small").nth(1)).to_have_text(sources[-1].name)
            field.press("ArrowDown")
            expect(choices.nth(1)).to_have_attribute("aria-selected", "true")
            field.press("Tab")
            expect(page.locator("#treeHints")).to_be_hidden()
            field.press("Enter")
            expect(page.locator('#objectPage [data-key="Comment"] textarea')).to_have_value(sources[-1].name)
        else:
            field.press("Tab")
            expect(field).to_have_value("Справочник." + name)
            expect(field).to_be_focused()
            field.press("Enter")
        expect(page.locator("#tree .selected .label mark")).to_have_text(name)
        if sources:
            field.fill("Справочник." + name)
            expect(choices.locator("small").nth(1)).to_have_text(sources[-1].name)
            field.press("ArrowDown")
            expect(choices.nth(1)).to_have_attribute("aria-selected", "true")
            field.press("Tab")
            field.press_sequentially(".Формы.")
            expect(choices.locator("small")).to_have_text([source.name for source in sources])
            field.press("ArrowDown")
            expect(choices.nth(1)).to_have_attribute("aria-selected", "true")
            field.press("Tab")
            expect(page.locator("#treeHints")).to_be_hidden()
            field.press("Enter")
            page.wait_for_function("label => active?.mode === 'form' && active.ready && "
                                   "projects.forPath(active.path).label === label", arg=sources[-1].name)
            expect(page.locator("#tree .label mark")).to_have_text(["Экран" + name] * count)
        page.click("#subsystems")
        page.check("#subList input")
        page.click("#applySub")
        field.fill("Справочник.")
        expect(choices).to_have_count(1)
        expect(choices.locator("span")).to_have_text(name)
        field.press("Escape")
        expect(page.locator("#tree")).not_to_have_attribute("aria-busy", "true")
        expect(page.locator("#tree .row:has(.Catalog):not(.projectSection) .label")).to_have_text(name)
        page.click("#clearSub")
        field.press("Control+Space")
        expect(choices).to_have_count(2 * count)
        assert not errors, errors
        print("Completion OK", root.name)
    finally:
        page.close()
        reader.terminate()
        reader.wait()


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    base = Path(tmp)
    name = "Учёт" + uuid4().hex[:8]
    sources = [base / "Первый", base / "Второй"]
    for source in sources:
        project(source, name)
    workspace = base / "Область"
    workspace.mkdir()
    browser = launch(pw, headless=True)
    exercise(browser, workspace, sources, name)
    exercise(browser, sources[0], [], name)
    browser.close()
