"""Managed form acceptance on disposable metadata with fresh names on every run."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from check_metadata_scenarios import reader, sync_playwright, expect


def name():
    return "М" + uuid4().hex[:9]


def write(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8-sig")


def descriptor(kind, key, children="", properties=""):
    return (f'<MetaDataObject version="2.20" xmlns:xr="xr" xmlns:v8="v8" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xs="http://www.w3.org/2001/XMLSchema"><{kind} uuid="{uuid4()}"><Properties>'
            f'<Name>{key}</Name><Comment/>{properties}</Properties><ChildObjects>{children}</ChildObjects>'
            f'</{kind}></MetaDataObject>')


def project(root, controls="", extra="", column_count=3, *, autofill=False):
    doc, form, main, attr, table, command = (name() for _ in range(6))
    base = f"Documents/{doc}"
    path = f"{base}/Forms/{form}"
    write(root, "Configuration.xml", descriptor("Configuration", name(), f"<Document>{doc}</Document>{extra}"))

    def member(kind, key, children=""):
        return (f'<{kind} uuid="{uuid4()}"><Properties><Name>{key}</Name><Comment/>'
                '<Type><Type>xs:string</Type></Type></Properties>'
                f'<ChildObjects>{children}</ChildObjects></{kind}>')

    columns = [name() for _ in range(column_count)]
    children = (member("Attribute", attr) +
                member("TabularSection", table, "".join(member("Attribute", c) for c in columns)) +
                f'<Form>{form}</Form>')
    write(root, base + ".xml", descriptor("Document", doc, children,
          f"<Posting>Allow</Posting><DefaultObjectForm>Document.{doc}.Form.{form}</DefaultObjectForm>"))
    write(root, path + ".xml", descriptor("Form", form))
    module = f"Процедура {name()}() Экспорт\n    Возврат;\nКонецПроцедуры\n"
    for file in [base + "/Ext/ObjectModule.bsl", base + "/Ext/ManagerModule.bsl", path + "/Ext/Form/Module.bsl"]:
        write(root, file, module)
    if not controls:
        cells = f'<LabelField name="{name()}" id="16"><DataPath>{main}.{table}.LineNumber</DataPath></LabelField>'
        cells += "".join(f'<InputField name="{name()}" id="{20+i}"><DataPath>{main}.{table}.{c}</DataPath>'
                        '</InputField>' for i,c in enumerate(columns))
        controls = f"""
        <InputField name="{name()}" id="1"><DataPath>{main}.{attr}</DataPath></InputField>
        <Pages name="{name()}" id="2"><ChildItems>
          <Page name="{name()}" id="3"><ChildItems>
            <Table name="{name()}" id="4"><DataPath>{main}.{table}</DataPath><AutoCommandBar name="{name()}" id="8"/><ChildItems>{cells}</ChildItems></Table>
          </ChildItems></Page>
          <Page name="{name()}" id="5"><ChildItems>
            <InputField name="{name()}" id="6"><DataPath>{main}.Number</DataPath></InputField>
          </ChildItems></Page>
        </ChildItems></Pages>"""
    write(root, path + "/Ext/Form.xml", f"""<Form version="2.20" xmlns:v8="v8" xmlns:xr="xr">
        <AutoCommandBar name="{name()}" id="-1"><Autofill>{str(autofill).lower()}</Autofill><ChildItems>
        <ButtonGroup name="{name()}" id="7"><CommandSource>Form</CommandSource><ChildItems>
        <Button name="{name()}" id="9"><CommandName>Form.StandardCommand.Write</CommandName></Button>
        </ChildItems></ButtonGroup></ChildItems></AutoCommandBar>
        <ChildItems>{controls}</ChildItems>
        <Attributes><Attribute name="{main}" id="1"><Type><Type>cfg:DocumentObject.{doc}</Type></Type>
        <MainAttribute>true</MainAttribute></Attribute></Attributes>
        <Commands><Command name="{command}" id="1"/></Commands></Form>""")
    return dict(doc=doc, form=form, main=main, attr=attr, table=table, columns=columns, command=command, path=path)


def basis_project(root):
    target = name()
    data = project(root, extra=f"<Document>{target}</Document>", autofill=True)
    write(root, f"Documents/{target}.xml", descriptor("Document", target, properties=
          f'<BasedOn><xr:Item xsi:type="xr:MDObjectRef">Document.{data["doc"]}</xr:Item></BasedOn>'))
    return data


def open_document(page, data):
    """Open the two tabs used by the document and form scenarios."""
    from clean_dump import open_module
    open_module(page, f"Documents/{data['doc']}/Ext/ObjectModule.bsl")
    page.evaluate("""async path => {
        await show(await resolveFileNode(path), "form", true);
    }""", data["path"] + ".xml")


def inspect(page, url, data):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(20000)
    page.goto(url)
    open_document(page, data)
    page.locator("#tabs .tab").filter(has_text=data["form"]).click()
    left, right = page.locator("#outline"), page.locator("#formData")
    expect(right).to_contain_text("ДокументОбъект." + data["doc"])
    assert left.bounding_box()["x"] < right.bounding_box()["x"]
    assert page.locator("#preview").bounding_box()["y"] > right.bounding_box()["y"]
    expect(left).not_to_contain_text(data["main"])
    preview = page.frame_locator("#preview iframe")
    bar = preview.locator('[data-tag="AutoCommandBar"]')
    expect(bar.locator(".fp-button-default")).to_contain_text("Провести и закрыть")
    for action in ["Провести и закрыть", "Записать", "Провести", "Создать на основании ▾"]:
        expect(bar.get_by_text(action, exact=True)).to_have_count(1)
    for direction in ["вверх", "вниз"]:
        expect(preview.locator(f'[data-tag="Table"] [title="Переместить {direction}"]')).to_be_visible()
    expect(preview.locator("th")).to_have_count(len(data["columns"]) + 1)
    expect(preview.locator("th").first).to_have_text("N")
    page.locator("#dataTabs").get_by_text("Команды", exact=True).click()
    expect(right).to_contain_text(data["command"])
    for label in ["Параметры", "Реквизиты"]:
        page.locator("#dataTabs").get_by_text(label, exact=True).click()
    pages = preview.locator(".fp-pages-tab")
    pages.last.click()
    expect(preview.locator('[data-tag="Pages"] [data-tag="InputField"]:visible')).to_have_count(1)
    count = page.locator("#tabs .tab").count()
    page.click("#formModule")
    page.wait_for_selector("#editor .view-line")
    expect(page.locator("#structure")).to_be_hidden()
    page.click("#formDesign")
    expect(pages.last).to_have_attribute("aria-selected", "true")
    page.evaluate("p=>window.openReference(p)", data["path"] + "/Ext/Form/Module.bsl")
    expect(page.locator("#formModule")).to_have_attribute("aria-selected","true")
    expect(page.locator("#tabs .tab")).to_have_count(count)
    page.click("#formDesign")
    pages.first.click()
    page.set_viewport_size({"width":1440,"height":900})
    preview.locator('[data-tag="InputField"]').first.click()
    if not page.locator("#palette").is_visible():
        page.dispatch_event("#panelToggle", "click")
    page.locator('#palette [data-key="DataPath"]').get_by_role("button", name="Перейти к реквизиту").click()
    expect(page.locator("#subject")).to_contain_text(data["attr"])
    assert not errors, errors
    print("Generated document, tabs, fields and owner navigation OK")


if __name__ == "__main__":
    from clean_dump import launch
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "src"
        data = basis_project(root)
        with reader(root) as url:
            browser = launch(pw)
            inspect(browser.new_page(viewport={"width":1760,"height":1100}), url, data)
            browser.close()
