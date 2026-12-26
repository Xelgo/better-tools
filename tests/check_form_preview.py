"""Preview checks by metadata capability. No reference export is required."""
from base64 import b64decode
from html import escape
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from check_forms import open_document, descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch


def check_picture_archives(root):
    from metadata import Dump
    root.mkdir()
    dump = Dump(root)
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    for variant in ["100.png", name() + ".png"]:
        ref = name()
        folder = root / "CommonPictures" / ref / "Ext" / "Picture"
        folder.mkdir(parents=True)
        with ZipFile(folder / "Picture.zip", "w") as archive:
            if variant != "100.png":
                archive.writestr("manifest.xml", '<Manifest><PictureVariant screenDensity="hdpi" name="large.png"/>'
                                 f'<PictureVariant screenDensity="ldpi" name="{variant}"/></Manifest>')
                archive.writestr("large.png", b"other")
            archive.writestr(variant, b64decode(png))
        assert dump.preview_picture("CommonPicture." + ref) == "data:image/png;base64," + png


def controls(root):
    ids = count(20)
    def node(kind, props="", *children):
        body = "<ChildItems>" + "".join(children) + "</ChildItems>" if children else ""
        return f'<{kind} name="{name()}" id="{next(ids)}">{props}{body}</{kind}>'

    def title(text, formatted="false"):
        return f'<Title formatted="{formatted}"><item><lang>ru</lang><content>{escape(text)}</content></item></Title>'

    colors = [("#123456", "rgb(18, 52, 86)"), ("web:Coral", "rgb(255, 127, 80)"),
              ("style:AccentColor", "rgb(0, 150, 70)"), ("web:LightBlue", "rgb(166, 202, 240)")]
    extra = []
    items = []
    style_refs = {}
    for color, _ in colors:
        ref = name()
        style_refs[color] = ref
        extra.append(f"<StyleItem>{ref}</StyleItem>")
        write(root, f"StyleItems/{ref}.xml", descriptor("StyleItem", ref, properties=
              f"<Type>Color</Type><Value>{color}</Value>"))
        items.append(node("UsualGroup", f"<BackColor>style:{ref}</BackColor>",
                          node("InputField"), node("InputField", "<ReadOnly>true</ReadOnly>")))
    command, label = name(), name()
    extra.append(f"<CommonCommand>{command}</CommonCommand>")
    write(root, f"CommonCommands/{command}.xml", descriptor("CommonCommand", command, properties=
          f"<Synonym><item><lang>ru</lang><content>{label}</content></item></Synonym>"
          "<Picture><Ref>StdPicture.Print</Ref></Picture>"))
    rich = "<font Arial><fontsize 10><colorstyle ЦветаСтиля.ЦветАкцента><b>Text</></>\n<link example>Link</></></>"
    popup_title, rows, amount, direct, explicit, amount_type = (name() for _ in range(6))
    write(root, f"DefinedTypes/{amount_type}.xml", descriptor("DefinedType", amount_type, properties=
          "<Type><Type>xs:decimal</Type><NumberQualifiers><Digits>19</Digits>"
          "<FractionDigits>2</FractionDigits></NumberQualifiers></Type>"))
    items.extend([
        node("UsualGroup", "<Behavior>PopUp</Behavior><Representation>None</Representation>" +
             "<GroupHorizontalAlign>Right</GroupHorizontalAlign><Width>25</Width>" + title(popup_title),
             node("Table", f"<DataPath>{rows}</DataPath><VerticalStretch>false</VerticalStretch>",
                  node("InputField", f"<DataPath>{rows}.{amount}</DataPath>"),
                  node("InputField", f"<DataPath>{rows}.{direct}</DataPath>"),
                  node("InputField", f"<DataPath>{rows}.{explicit}</DataPath><Width>7</Width>"),
                  *(node("InputField") for _ in range(6)))),
        node("Button", f"<CommandName>CommonCommand.{command}</CommandName>"),
        node("Button", "<CommandName>Form.Command.Help</CommandName>" + title("Custom")),
        node("LabelDecoration", title(rich, "true") + "<BackColor>style:FormBackColor</BackColor>"
             "<TitleTextColor>web:MediumGray</TitleTextColor>"), node("LabelDecoration", title(rich)),
        node("UsualGroup", "<BackColor>style:" + name() + "</BackColor>", node("InputField")),
        node("UsualGroup", "<Behavior>Collapsible</Behavior>" + title(name()), node("InputField")),
        node("RadioButtonField", "<ChoiceList><Item><Presentation>1</Presentation></Item>"
             "<Item><Presentation>2</Presentation></Item></ChoiceList>"),
        node("Pages", "<PagesRepresentation>None</PagesRepresentation>",
             node("Page", "", node("Table", "<Header>false</Header><CommandBarLocation>None</CommandBarLocation>"))),
        node("Table", "<ReadOnly>true</ReadOnly>" + node("AutoCommandBar"),
             node("ColumnGroup", "<ShowInHeader>true</ShowInHeader>", node("InputField"), node("InputField"))),
        node("Table", "<CommandSet><ExcludedCommand>MoveDown</ExcludedCommand></CommandSet>" +
             node("AutoCommandBar", "", node("Button", "<CommandName>Form.StandardCommand.MoveUp</CommandName>"))),
        node("CalendarField", "<Width>2</Width><Height>1</Height>"),
        node("SpreadSheetDocumentField", "<Height>15</Height>"),
        node("CommandBar", "", node("Button", "<LocationInCommandBar>InAdditionalSubmenu</LocationInCommandBar>")),
    ])
    template = name()
    extra.append(f"<CommonTemplate>{template}</CommonTemplate>")
    data = project(root, "".join(items), "".join(extra))
    data["template"] = f"CommonTemplates/{template}"
    write(root, data["template"] + ".xml", descriptor("CommonTemplate", template, properties=
          "<TemplateType>SpreadsheetDocument</TemplateType>"))
    write(root, data["template"] + "/Ext/Template.xml", f"""
        <document xmlns="http://v8.1c.ru/8.2/data/spreadsheet">
          <columns><size>2</size></columns>
          <rowsItem><index>0</index><row><c><i>1</i><c><f>1</f>
            <tl><item><lang>ru</lang><content>{name()}</content></item></tl>
          </c></c></row></rowsItem>
          <line width="1"><style>Solid</style></line>
          <format><backColor>style:ReportHeaderBackColor</backColor>
            <textColor>style:{style_refs["style:AccentColor"]}</textColor>
            <border>0</border><borderColor>web:MediumGreen</borderColor></format>
        </document>""")
    global_command, processor, declared, numeric = (name() for _ in range(4))
    config = (root/"Configuration.xml").read_text("utf-8-sig")
    write(root, "Configuration.xml", config.replace("</ChildObjects>",
          f"<DataProcessor>{processor}</DataProcessor></ChildObjects>"))
    write(root, f"DefinedTypes/{declared}.xml", descriptor("DefinedType", declared, properties=
          f'<Type><Type>cfg:DocumentRef.{data["doc"]}</Type></Type>'))
    write(root, f"DefinedTypes/{numeric}.xml", descriptor("DefinedType", numeric, properties=
          "<Type><Type>xs:decimal</Type></Type>"))
    write(root, f"DataProcessors/{processor}.xml", descriptor("DataProcessor", processor,
          f"<Command><Properties><Name>{global_command}</Name><Group>FormCommandBarImportant</Group>"
          f"<CommandParameterType><TypeSet>cfg:DefinedType.{declared}</TypeSet></CommandParameterType>"
          f"<Synonym>{global_command}</Synonym><Picture><Ref>StdPicture.Post</Ref></Picture>"
          "<Representation>Picture</Representation></Properties></Command>"))
    path = data["path"] + "/Ext/Form.xml"
    form = (root/path).read_text("utf-8-sig")
    at = name()
    form = form.replace("</ChildItems></AutoCommandBar>",
                        node("ButtonGroup", "<CommandSource>FormCommandPanelGlobalCommands</CommandSource>") +
                        "</ChildItems></AutoCommandBar>", 1)
    columns = "".join(f'<Column name="{key}" id="{i}"><Type>{t}</Type></Column>'
                      for i, (key, t) in enumerate([
                          (amount, f"<TypeSet>cfg:DefinedType.{amount_type}</TypeSet>"),
                          (direct, "<Type>xs:decimal</Type><NumberQualifiers><Digits>14</Digits></NumberQualifiers>"),
                          (explicit, f"<TypeSet>cfg:DefinedType.{amount_type}</TypeSet>")], 1))
    form = form.replace("</Attributes>", f'<Attribute name="{rows}" id="3"><Type><Type>v8:ValueTable</Type></Type>'
                        f'<Columns>{columns}</Columns></Attribute></Attributes>')
    form = form.replace("</Attributes>", f'<Attribute name="{at}" id="2"><Type><TypeSet>cfg:DefinedType.{numeric}</TypeSet></Type></Attribute></Attributes>')
    form = form.replace("</ChildItems>\n        <Attributes>", node("InputField",
                        f"<DataPath>{at}</DataPath><ReadOnly>true</ReadOnly>") +
                        node("InputField", f'<DataPath>{data["main"]}.{data["attr"]}</DataPath>') +
                        "</ChildItems>\n        <Attributes>")
    write(root, path, form)
    owner = "Documents/" + data["doc"] + ".xml"
    write(root, owner, (root/owner).read_text("utf-8-sig").replace("<Type><Type>xs:string", "<MultiLine>true</MultiLine><Type><Type>xs:string", 1))
    data["global"] = global_command
    return data, colors, label, rich, popup_title


def check(page, url, data, colors, label, rich, popup_title):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(6000)
    page.goto(url)
    open_document(page, data)
    page.locator("#tabs .tab").filter(has_text=data["form"]).click()
    paper = page.locator("#preview .paper")
    groups = paper.locator(".tinted")
    expect(groups).to_have_count(len(colors) + 1)
    for i, (_, rgb) in enumerate(colors):
        group = groups.nth(i)
        expect(group).to_have_css("background-color", rgb)
        expect(group.locator(".input.readonly")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
        expect(group.locator(".input:not(.readonly)")).to_have_css("background-color", "rgb(255, 255, 255)")
    expect(groups.last).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    expect(paper.locator(f'[aria-label="{label}"] svg')).to_have_count(1)
    expect(paper.get_by_text("Custom", exact=True)).to_be_visible()
    expect(paper.locator(f'.commandbar [aria-label="{data["global"]}"] [data-picture="file-check"] svg')).to_be_visible()
    expect(paper.locator(".readonly .zero")).to_have_text("0")
    assert paper.locator(".field .input").last.bounding_box()["height"] > paper.locator(".field .input").first.bounding_box()["height"]
    caption = paper.locator(".formattedTitle")
    expect(caption).to_have_text("Text Link")
    expect(caption).to_have_css("background-color", "rgb(252, 250, 235)")
    expect(caption).to_have_css("color", "rgb(160, 160, 164)")
    expect(caption.get_by_text("Text", exact=True)).to_have_css("color", "rgb(0, 150, 70)")
    expect(caption.locator(".form-link")).to_have_css("text-decoration-line", "underline")
    expect(caption.locator("[href]")).to_have_count(0)
    assert caption.locator("span").first.evaluate("s=>getComputedStyle(s).fontFamily.includes('Arial')")
    expect(paper.get_by_text(rich, exact=True)).to_have_count(1)
    caption.locator(".form-link").click()
    expect(paper.locator(".controlSelected.formattedTitle")).to_have_count(1)
    swatch = page.locator('#palette [data-key="BackColor"] .colorSwatch')
    expect(swatch).to_have_css("background-color", "rgb(252, 250, 235)")
    expect(swatch).to_have_attribute("title", "Фон формы · #FCFAEB")
    expect(page.locator('#palette [data-key="BackColor"]')).to_contain_text("style:FormBackColor")
    assert not page.evaluate("active.dirty")
    trigger = paper.get_by_role("button", name=popup_title, exact=True)
    overlay = paper.get_by_role("dialog", name=popup_title)
    expect(trigger).to_be_visible()
    expect(overlay).to_have_count(0)
    before = paper.bounding_box()["height"]
    trigger.click()
    expect(overlay.locator(".grid")).to_be_visible()
    assert paper.bounding_box()["height"] == before
    group = trigger.evaluate("el=>el.closest('[data-control]').dataset.control")
    column = overlay.locator("th").first.get_attribute("data-control")
    cells = overlay.locator(".cells")
    assert cells.evaluate("e=>e.scrollWidth>e.clientWidth && e.scrollHeight<=e.clientHeight")
    grouped = paper.locator(".cells:has(th[scope=colgroup])")
    assert grouped.bounding_box()["height"] == cells.bounding_box()["height"]
    widths = overlay.locator("th").evaluate_all("cells=>cells.map(c=>c.offsetWidth)")
    assert widths[0] > widths[1] > widths[3] > widths[2], widths
    overlay.get_by_role("button", name="Закрыть").click()
    expect(overlay).to_have_count(0)
    page.locator(f'#outline [data-ref="{group}"]').click()
    expect(overlay).to_be_visible()
    page.keyboard.press("Escape")
    expect(overlay).to_have_count(0)
    page.locator(f'#outline [data-ref="{column}"]').click()
    expect(overlay.locator("th.controlSelected")).to_be_visible()
    trigger.click()
    expect(overlay).to_have_count(0)
    assert paper.bounding_box()["height"] == before and not page.evaluate("active.dirty")
    trigger.click()
    expect(overlay).to_be_visible()
    page.set_viewport_size({"width": 1400, "height": 840})
    page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
    assert overlay.evaluate("""e=>{
        const viewport = e.closest('#preview'), area = viewport.getBoundingClientRect(), box = e.getBoundingClientRect();
        return box.top >= area.top && box.left >= area.left && box.right <= area.left + viewport.clientWidth &&
               box.bottom <= area.top + viewport.clientHeight;
    }""")
    page.set_viewport_size({"width": 1800, "height": 2600})
    groups.first.locator(".input").first.click()
    expect(overlay).to_have_count(0)
    page.locator(f'#outline [data-ref="{group}"]').click()
    behavior = page.locator('#palette [data-key="Behavior"] select')
    expect(behavior).to_have_value("PopUp")
    behavior.select_option("Usual")
    expect(trigger).to_have_count(0)
    expect(paper.locator(f'th[data-control="{column}"]')).to_be_visible()
    page.click("#undoDraft")
    expect(trigger).to_be_visible()
    page.keyboard.press("Escape")
    expect(overlay).to_have_count(0)
    assert paper.bounding_box()["height"] == before and not page.evaluate("active.dirty")
    toggle = paper.locator(".sectionToggle")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    expect(paper.locator(".radio")).to_have_count(2)
    expect(paper.locator(".pagebar")).to_be_hidden()
    expect(paper.locator(".sheet thead")).to_be_hidden()
    expect(paper.locator('th[scope="colgroup"]')).to_have_attribute("colspan", "2")
    expect(paper.locator(".grid").nth(1).locator(".cmd:not(summary)")).to_have_count(0)
    expect(paper.locator(".grid").last.locator(".compact .cmd")).to_have_count(0)
    expect(paper.locator(".calendar .month")).to_have_count(2)
    sheet = paper.locator(".spreadsheet")
    height = sheet.bounding_box()["height"]
    assert height >= 375
    menu = paper.locator(".moreCommands").last
    menu.locator("summary").click()
    expect(menu.locator(".preview-options")).to_be_visible()
    assert sheet.bounding_box()["height"] == height
    page.evaluate("async p => choose(await resolveFileNode(p))", data["template"] + ".xml")
    cell = page.locator('#sheet [data-cell="0:1"]')
    expect(cell).to_have_css("background-color", "rgb(244, 236, 197)")
    expect(cell).to_have_css("color", "rgb(0, 150, 70)")
    expect(cell).to_have_css("border-top-color", "rgb(192, 220, 192)")
    assert not page.evaluate("active.dirty")
    assert not errors, errors
    print("Generated preview controls, styles and command sources OK")


def check_dynamic_list(browser, root):
    source, key, catalog, number_type, command, label, override, dataset = (name() for _ in range(8))
    target = name()
    data = project(root, extra=f"<Document>{source}</Document><Document>{target}</Document><CommonCommand>{command}</CommonCommand>")
    write(root, f"Documents/{target}.xml", descriptor("Document", target, properties=
          f'<BasedOn><xr:Item xsi:type="xr:MDObjectRef">Document.{source}</xr:Item></BasedOn>'))
    write(root, f"Documents/{source}.xml", descriptor("Document", source,
          f"<Attribute><Properties><Name>{key}</Name><Synonym>{label}</Synonym>"
          f"<Type><TypeSet>cfg:DefinedType.{number_type}</TypeSet></Type></Properties></Attribute>",
          "<UseStandardCommands>false</UseStandardCommands>"))
    write(root, f"DefinedTypes/{number_type}.xml", descriptor("DefinedType", number_type, properties=
          "<Type><Type>xs:decimal</Type><NumberQualifiers><Digits>17</Digits>"
          "<FractionDigits>2</FractionDigits></NumberQualifiers></Type>"))
    def catalog_metadata(length, code):
        write(root, f"Catalogs/{catalog}.xml", descriptor("Catalog", catalog, properties=
              f"<DescriptionLength>{length}</DescriptionLength><CodeLength>{code}</CodeLength>"
              f"<InputByString><Field>Catalog.{catalog}.StandardAttribute.Code</Field></InputByString>"))
    catalog_metadata(9, 5)
    write(root, f"CommonCommands/{command}.xml", descriptor("CommonCommand", command, properties=
          f"<Group>FormCommandBarImportant</Group><CommandParameterType><Type>cfg:DocumentRef.{source}</Type>"
          "</CommandParameterType><Picture><Ref>StdPicture.DataHistory</Ref></Picture><Representation>Picture</Representation>"))
    listing, ref, table = name(), name(), name()
    fields = "".join(f'<InputField name="{name()}" id="{i}"><TitleLocation>Top</TitleLocation>'
                     f'<DataPath>{ref}</DataPath><ClearButton>true</ClearButton>{props}</InputField>'
                     for i, props in enumerate([
                         '<Width>30</Width><HorizontalStretch>false</HorizontalStretch>',
                         '<Width>30</Width><HorizontalStretch>false</HorizontalStretch><DropListButton>false</DropListButton><ChoiceButton>true</ChoiceButton>',
                         '', '<HorizontalStretch>false</HorizontalStretch>'], 2))
    write(root, data["path"] + "/Ext/Form.xml", f"""<Form version="2.20">
      <ChildItems><UsualGroup name="{name()}" id="1"><Group>Horizontal</Group><ChildItems>{fields}</ChildItems></UsualGroup>
        <Table name="{table}" id="6"><DataPath>{listing}</DataPath><RowPictureDataPath>{listing}.DefaultPicture</RowPictureDataPath>
          <AutoCommandBar name="{name()}" id="7"><ChildItems><ButtonGroup name="{name()}" id="8">
            <CommandSource>FormCommandPanelGlobalCommands</CommandSource></ButtonGroup></ChildItems></AutoCommandBar>
          <SearchControlAddition name="{name()}" id="9"><AdditionSource><Item>{table}</Item><Type>SearchControl</Type></AdditionSource></SearchControlAddition>
          <ChildItems>
            <InputField name="{name()}" id="10"><DataPath>{listing}.Number</DataPath><Title>{override}</Title><Width>8</Width></InputField>
            <InputField name="{name()}" id="11"/>
            <InputField name="{name()}" id="12"><DataPath>{listing}.{key}</DataPath></InputField>
            <LabelField name="{name()}" id="13"><DataPath>{listing}.Ref</DataPath><UserVisible><Common>false</Common></UserVisible></LabelField>
            <LabelField name="{name()}" id="14"><DataPath>{listing}.Date</DataPath><Width>8</Width></LabelField>
            <LabelField name="{name()}" id="15"><DataPath>{listing}.{ref}</DataPath><Width>120</Width></LabelField>
          </ChildItems></Table></ChildItems>
      <Attributes><Attribute name="{listing}" id="1"><Type><Type>cfg:DynamicList</Type></Type><MainAttribute>true</MainAttribute>
        <Settings><MainTable>Document.{source}</MainTable><Field><dataPath>Date</dataPath><title>{dataset}</title></Field></Settings></Attribute>
        <Attribute name="{ref}" id="2"><Type><Type>cfg:CatalogRef.{catalog}</Type></Type></Attribute></Attributes></Form>""")
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1800, "height": 1100})
        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click(timeout=6000)
        paper = page.locator("#preview .paper")
        inputs = paper.locator(".horizontal > .stacked > .input")
        expect(inputs).to_have_count(4)
        for width in [1800, 1000]:
            page.set_viewport_size({"width": width, "height": 1000})
            boxes = [field.bounding_box() for field in inputs.all()]
            assert len({box["y"] for box in boxes}) == 1, boxes
            assert all(a["x"] + a["width"] < b["x"] for a, b in zip(boxes, boxes[1:])), boxes
            assert inputs.evaluate_all("els=>els.every(e=>e.scrollWidth<=e.clientWidth)")
            assert paper.locator(".fieldLabel").evaluate_all("els=>els.every(e=>e.offsetHeight<=parseFloat(getComputedStyle(e).lineHeight))")
        expect(inputs.nth(1).locator(".chooser").first).to_have_text("…")
        assert boxes[0]["width"] == boxes[1]["width"] > boxes[3]["width"]
        bar = paper.locator(".grid .commandbar")
        expect(bar.locator(f'[aria-label="{command}"] svg')).to_have_count(1)
        expect(bar.locator('[aria-label="Создать"] svg')).to_have_count(1)
        expect(bar.locator(".search-placeholder")).to_be_visible()
        expect(bar.locator('[aria-label="Управление поиском"]')).to_be_visible()
        expect(bar.get_by_text("Создать на основании ▾", exact=True)).to_be_visible()
        actions = [bar.locator('[aria-label="Создать"]'), bar.locator(f'[aria-label="{command}"]'),
                   bar.get_by_text("Создать на основании ▾", exact=True), bar.locator('[aria-label="Установить период"]'),
                   bar.locator(".search-placeholder"), bar.locator('[aria-label="Управление поиском"]')]
        positions = [action.bounding_box() for action in actions]
        assert all(a["x"] + a["width"] <= b["x"] for a, b in zip(positions, positions[1:])), positions
        headers = paper.locator(".cells th")
        expect(headers).to_have_text([override, label, dataset, ref])
        sizes = [cell.bounding_box()["width"] for cell in headers.all()]
        assert sizes[1] > sizes[0] > sizes[2], sizes
        cells = paper.locator(".cells")
        assert cells.evaluate("el=>el.scrollWidth>el.clientWidth && el.clientWidth<el.closest('.paper').clientWidth")
        nav = cells.locator(".listNavigation")
        right = nav.evaluate("el=>el.getBoundingClientRect().right")
        assert right <= cells.evaluate("el=>el.getBoundingClientRect().right")
        cells.evaluate("el=>el.scrollLeft=el.scrollWidth")
        assert abs(nav.evaluate("el=>el.getBoundingClientRect().right") - right) < 1
        before = cells.bounding_box()["height"]
        page.set_viewport_size({"width": 1800, "height": 1700})
        assert cells.bounding_box()["height"] > before
        page.close()
    catalog_metadata(12, 8)
    path = data["path"] + "/Ext/Form.xml"
    fixed = (root / path).read_text("utf-8-sig").replace("<RowPictureDataPath>",
        "<HeightControlVariant>UseHeightInTableRows</HeightControlVariant><HeightInTableRows>4</HeightInTableRows>"
        "<SearchControlLocation>None</SearchControlLocation><VerticalScrollBar>DontUse</VerticalScrollBar>"
        "<CommandSet><ExcludedCommand>Create</ExcludedCommand><ExcludedCommand>SetDateInterval</ExcludedCommand></CommandSet>"
        "<RowPictureDataPath>")
    write(root, path, fixed)
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1800, "height": 1500})
        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click(timeout=6000)
        paper = page.locator("#preview .paper")
        inputs = paper.locator(".horizontal > .stacked > .input")
        expect(inputs).to_have_count(4)
        assert inputs.nth(2).bounding_box()["width"] > boxes[2]["width"]
        assert inputs.nth(3).bounding_box()["width"] > boxes[3]["width"]
        expect(paper.locator('.listNavigation,[aria-label="Управление поиском"],[aria-label="Создать"],[aria-label="Установить период"]')).to_have_count(0)
        cells = paper.locator(".cells")
        height = cells.bounding_box()["height"]
        page.set_viewport_size({"width": 1800, "height": 1000})
        assert cells.bounding_box()["height"] == height < before
        page.close()
        print("Dynamic list filters, commands and bound columns OK")


def layout_elements():
    ids = count(30)

    def element(kind, props="", *children):
        body = "<ChildItems>" + "".join(children) + "</ChildItems>" if children else ""
        return f'<{kind} name="{name()}" id="{next(ids)}">{props}{body}</{kind}>'

    def field(label, props=""):
        return element("InputField", f"<Title>{label}</Title>" + props)

    return element, field


def check_page_layout(browser, root):
    element, field = layout_elements()
    row = "<Group>Horizontal</Group><ShowTitle>false</ShowTitle>"
    column = "<Group>Vertical</Group><ShowTitle>false</ShowTitle>"
    style = name()
    write(root, f"StyleItems/{style}.xml", descriptor("StyleItem", style, properties=
          "<Type>Color</Type><Value>#FFEAC0</Value>"))
    # MaxWidth alone leaves the automatic limit in force.
    caption = name()
    leading = element("UsualGroup", column,
                      element("UsualGroup", row, field("A", "<MaxWidth>7</MaxWidth>"), field("B", "<Width>9</Width>")),
                      field(caption, "<MaxWidth>21</MaxWidth>"))
    trailing = element("UsualGroup", column, field(caption, f"<BackColor>style:{style}</BackColor><ListChoiceMode>true</ListChoiceMode><MaxWidth>28</MaxWidth>"))
    link = element("Button", "<Type>Hyperlink</Type><Representation>PictureAndText</Representation>")
    text, time = name(), name()
    short = element("Page", "", element("UsualGroup", row, leading, trailing),
                    element("UsualGroup", row, element("LabelField", f"<DataPath>{text}</DataPath><TitleLocation>None</TitleLocation><MaxWidth>12</MaxWidth><Hiperlink>true</Hiperlink>"), link),
                    field("D", "<MultiLine>true</MultiLine><VerticalStretch>false</VerticalStretch>"))
    tall = element("Page", "", field(name(), "<DataPath>MAIN.Date</DataPath>"),
                   field(name(), f"<DataPath>{time}</DataPath>"),
                   field(name(), "<DataPath>MAIN.Date</DataPath><EditFormat>ДФ=dd/MM/yyyy</EditFormat>"),
                   field(name(), "<DataPath>MAIN.Number</DataPath>"),
                   element("UsualGroup", row + "<ChildItemsWidth>Equal</ChildItemsWidth>",
                           *(element("UsualGroup", column, field(name(), f"<MaxWidth>{width}</MaxWidth>"))
                             for width in (21, 28))),
                   *(field(name()) for _ in range(4)))
    hidden = element("Page", "<Visible>false</Visible>", field(name(), "<Height>40</Height>"))
    command = name()
    data = project(root, element("Pages", "", short, tall, hidden) + element("CheckBoxField"),
                   f"<StyleItem>{style}</StyleItem><CommonCommand>{command}</CommonCommand>")
    write(root, f"CommonCommands/{command}.xml", descriptor("CommonCommand", command, properties=
          f"<Group>FormCommandBarImportant</Group><CommandParameterType><Type>cfg:DocumentRef.{data['doc']}</Type>"
          "</CommandParameterType><Picture><Ref>StdPicture.DataHistory</Ref></Picture><Representation>Picture</Representation>"))
    path = data["path"] + "/Ext/Form.xml"
    form = (root / path).read_text("utf-8-sig")
    menu = element("Popup", "<Representation>Picture</Representation>", element("ButtonGroup"))
    attrs = (f'<Attribute name="{text}" id="2"><Type><Type>xs:string</Type><StringQualifiers>'
             '<Length>7</Length></StringQualifiers></Type></Attribute>'
             f'<Attribute name="{time}" id="3"><Type><Type>xs:dateTime</Type><DateQualifiers>'
             '<DateFractions>Time</DateFractions></DateQualifiers></Type></Attribute>')
    write(root, path, form.replace("<ButtonGroup ", menu + "<ButtonGroup ", 1)
          .replace("MAIN.", data["main"] + ".").replace("</Attributes>", attrs + "</Attributes>"))
    owner = f'Documents/{data["doc"]}.xml'
    write(root, owner, (root / owner).read_text("utf-8-sig").replace(
          "<Posting>", "<Autonumbering>true</Autonumbering><Posting>"))
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1800, "height": 1600})
        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click()
        paper = page.locator("#preview .paper")
        tabs = paper.locator(".pagebar button")
        expect(tabs).to_have_count(2)
        action = paper.locator(f'.commandbar [aria-label="{command}"]')
        expect(action).to_have_count(1)
        assert action.bounding_box()["x"] < paper.locator(".iconMenu").bounding_box()["x"]
        fields = paper.locator(".input")
        boxes = [f.bounding_box() for f in fields.all()]
        columns = paper.locator(".sheet > .horizontal > .vertical")
        assert columns.first.bounding_box()["width"] > columns.last.bounding_box()["width"], boxes
        assert boxes[0]["x"] == boxes[2]["x"] == boxes[4]["x"], boxes
        assert boxes[1]["x"] > boxes[0]["x"] + boxes[0]["width"]
        assert fields.first.evaluate("e=>Math.abs(e.getBoundingClientRect().right - e.parentElement.getBoundingClientRect().right)<1")
        assert boxes[4]["height"] > 2 * boxes[2]["height"]
        expect(fields.nth(3)).to_have_css("background-color", "rgb(255, 234, 192)")
        assert paper.locator(".valueOnly.form-link").bounding_box()["width"] == 70
        expect(paper.locator(".form-link .glyph")).to_have_count(0)
        footer = paper.locator(".check")
        top = footer.bounding_box()["y"]
        tabs.last.click()
        expect(fields).to_have_count(10)
        assert fields.nth(4).bounding_box()["width"] == fields.nth(5).bounding_box()["width"]
        masks = fields.evaluate_all("els=>els.slice(0,3).map(e=>e.firstChild.textContent.replaceAll(' ',''))")
        assert masks == ["..::", "::", "//"], masks
        expect(fields.nth(3)).to_have_class("input autoNumber")
        assert top == footer.bounding_box()["y"]
        last = fields.last.bounding_box()
        assert 0 < top - last["y"] - last["height"] < 40
        tabs.first.click()
        assert footer.bounding_box()["y"] == top and not page.evaluate("active.dirty")
        page.close()
        print("Page height, column alignment, label space and input colors OK")


def check_parallel_fields(browser, root):
    element, field = layout_elements()
    column = "<Group>Vertical</Group><ShowTitle>false</ShowTitle><United>false</United><Representation>None</Representation>"
    row = "<Group>Horizontal</Group><ShowTitle>false</ShowTitle>"
    date, ref, text = name(), name(), name()
    tip = "<ToolTipRepresentation>Button</ToolTipRepresentation>"
    left = element("UsualGroup", column, *(field(name(), f"<DataPath>{text}</DataPath>") for _ in range(3)),
                   field(name(), f"<DataPath>{ref}</DataPath><ReadOnly>true</ReadOnly>"))
    part = name()[:6]
    pair = element("UsualGroup", "<Group>HorizontalIfPossible</Group><ShowTitle>false</ShowTitle>",
                   field(part + "\n" + part, "<AutoMaxWidth>false</AutoMaxWidth><MaxWidth>9</MaxWidth>"),
                   field("  B", f"<DataPath>{date}</DataPath><AutoMaxWidth>false</AutoMaxWidth><MaxWidth>10</MaxWidth>"))
    right = element("UsualGroup", column,
                    element("UsualGroup", row, element("LabelDecoration"), element("CheckBoxField")),
                    element("UsualGroup", column, pair),
                    field(" ".join([part] * 4), f"<DataPath>{date}</DataPath><TitleHeight>2</TitleHeight>" + tip),
                    field(part, tip + "<AutoMaxWidth>false</AutoMaxWidth><MaxWidth>26</MaxWidth>"
                          f"<ExtendedTooltip><Title>{name()}</Title></ExtendedTooltip>"))
    independent = element("UsualGroup", row + "<ThroughAlign>DontUse</ThroughAlign>",
                          element("UsualGroup", column, field(part), field(part)),
                          element("UsualGroup", column, element("CheckBoxField"), field(part)))
    pages = element("Pages", "", element("Page", "", element("UsualGroup", row, left, right)),
                    element("Page", "", independent))
    data = project(root, pages)
    path = data["path"] + "/Ext/Form.xml"
    attrs = (f'<Attribute name="{date}" id="2"><Type><Type>xs:dateTime</Type><DateQualifiers>'
             '<DateFractions>Date</DateFractions></DateQualifiers></Type></Attribute>'
             f'<Attribute name="{ref}" id="3"><Type><Type>cfg:DocumentRef.{data["doc"]}</Type></Type></Attribute>'
             f'<Attribute name="{text}" id="4"><Type><Type>xs:string</Type><StringQualifiers>'
             '<Length>50</Length></StringQualifiers></Type></Attribute>')
    write(root, path, (root / path).read_text("utf-8-sig").replace("</Attributes>", attrs + "</Attributes>"))
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1800, "height": 1500})
        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click()
        paper = page.locator("#preview .paper")
        inputs = paper.locator(".input")
        expect(inputs).to_have_count(8)
        # The click opens the properties. The form follows the width of the preview, so measure after it.
        paper.locator(".pagebar button").first.click()
        page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
        boxes = [e.bounding_box() for e in inputs.all()]
        assert boxes[1]["y"] == boxes[4]["y"] == boxes[5]["y"], boxes
        assert boxes[2]["y"] == boxes[6]["y"] and boxes[3]["y"] == boxes[7]["y"], boxes
        assert boxes[5]["width"] == boxes[6]["width"]
        assert boxes[4]["x"] == boxes[6]["x"] == boxes[7]["x"]
        assert 71 <= boxes[7]["width"] <= 26 * 10 + 11, boxes
        for i in (4, 6):
            assert paper.locator(".fieldLabel").nth(i).bounding_box()["height"] > boxes[i]["height"]
        expect(paper.locator(".withTip")).to_have_count(1)
        expect(inputs.nth(3).locator(".chooser")).to_have_count(1)
        expect(inputs.nth(3).locator(".openRef")).to_have_count(1)
        assert paper.locator(".check").bounding_box()["x"] > paper.locator(".sheet > .horizontal > .vertical").last.bounding_box()["x"]
        tabs = paper.locator(".pagebar button")
        tabs.last.click()
        assert inputs.nth(1).bounding_box()["y"] > inputs.nth(2).bounding_box()["y"]
        tabs.first.click()
        assert [e.bounding_box() for e in inputs.all()] == boxes
        page.set_viewport_size({"width": 2200, "height": 1500})
        expect(inputs.nth(7)).to_have_css("width", f"{26 * 10 + 11}px")
        page.close()
        print("Parallel rows, authored caption breaks, TitleHeight and read-only references OK")


def check_group_metrics(browser, root):
    element, field = layout_elements()

    def group(axis, props, *kids):
        return element("UsualGroup", f"<Group>{axis}</Group><ShowTitle>false</ShowTitle>"
                       "<Representation>None</Representation>" + props, *kids)

    def fixed():
        return field(name(), "<TitleLocation>None</TitleLocation><Width>8</Width><HorizontalStretch>false</HorizontalStretch>")

    def elastic(width, minimum, maximum):
        return field(name(), f"<TitleLocation>None</TitleLocation><Width>{width}</Width><MinWidth>{minimum}</MinWidth>"
                     f"<MaxWidth>{maximum}</MaxWidth><AutoMaxWidth>false</AutoMaxWidth><HorizontalStretch>true</HorizontalStretch>")

    def parallel(united):
        prop = f"<United>{united}</United>"
        return group("Horizontal", "", group("Vertical", prop + "<VerticalSpacing>Double</VerticalSpacing>", fixed(), fixed()),
                     group("Vertical", prop + "<VerticalSpacing>Half</VerticalSpacing>", element("CheckBoxField"), fixed()))

    row = "<HorizontalSpacing>Half</HorizontalSpacing><VerticalSpacing>OneAndHalf</VerticalSpacing>"
    groups = [
        group("HorizontalIfPossible", row + f"<Width>{width}</Width>", fixed(), fixed(), fixed())
        for width in (22, 32)
    ]
    groups += [group("AlwaysHorizontal", "<Width>22</Width>", fixed(), fixed(), fixed()),
               parallel("false"), parallel("true")]
    groups += [group("Horizontal", f"<Width>{width}</Width>", elastic(12, 8, 16), elastic(24, 10, 45))
               for width in (60, 30)]
    groups += [group("HorizontalIfPossible", f"<Width>{width}</Width>",
                     group("Horizontal", "<Width>17</Width><HorizontalStretch>true</HorizontalStretch>",
                           elastic(12, 8, 16), elastic(24, 10, 45)), fixed(), fixed())
               for width in (32, 50)]
    groups.append(element("Pages", "", element("Page", "<Group>Horizontal</Group><HorizontalSpacing>Double</HorizontalSpacing>",
                                               fixed(), fixed())))
    data = project(root, "".join(groups))
    path = data["path"] + "/Ext/Form.xml"
    write(root, path, (root / path).read_text("utf-8-sig").replace(
        "<AutoCommandBar ", "<VerticalSpacing>None</VerticalSpacing><AutoCommandBar ", 1))
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1700, "height": 1600})
        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click()
        paper = page.locator("#preview .paper")
        rows = paper.locator(":scope > .horizontal")
        expect(rows).to_have_count(len(groups) - 1)

        def boxes(i):
            return [e.bounding_box() for e in rows.nth(i).locator(".input").all()]

        narrow, wide = boxes(0), boxes(1)
        assert len({r["y"] for r in narrow}) == 1, narrow
        assert rows.first.evaluate("e => getComputedStyle(e).rowGap") == "14px"
        assert wide[0]["y"] == wide[-1]["y"] == narrow[-1]["y"] + narrow[-1]["height"]
        assert wide[1]["x"] - wide[0]["x"] - wide[0]["width"] == 5
        assert len({r["y"] for r in boxes(2)}) == 1
        assert boxes(3)[1]["y"] == boxes(3)[2]["y"]
        assert boxes(4)[1]["y"] > boxes(4)[2]["y"]
        assert [round(r["width"]) for r in boxes(5)] == [171, 419], boxes(5)
        compressed = boxes(6)
        assert abs(compressed[0]["width"] - 99) <= 1 and abs(compressed[1]["width"] - 191) <= 1, compressed
        for i, width in ((7, 152), (8, 298)):
            nested = boxes(i)
            assert len({r["y"] for r in nested}) == 1, nested
            parent = rows.nth(i).locator(":scope > .horizontal").bounding_box()
            assert abs(parent["width"] - width) <= 1, parent
            assert abs(nested[1]["x"] + nested[1]["width"] - parent["x"] - parent["width"]) < 1, (parent, nested)
        one, two = [e.bounding_box() for e in paper.locator(".sheet .input").all()]
        assert one["y"] == two["y"] and two["x"] - one["x"] - one["width"] == 20
        before = [boxes(i) for i in range(rows.count())]
        paper.evaluate("el=>{el.fitPages();el.fitPages()}")
        assert before == [boxes(i) for i in range(rows.count())]
        rows.first.evaluate("""el=>{
          const node=active.byId.get(el.dataset.control);
          active.changes[node.props.find(p=>p.key==='Width').id]='32';
          active.changes[node.props.find(p=>p.key==='HorizontalSpacing').id]='None';
          paintForm(active);
        }""")
        updated = boxes(0)
        assert updated[0]["y"] == updated[-1]["y"] and updated[1]["x"] == updated[0]["x"] + updated[0]["width"]
        page.close()
        print("Group spacing, shared tracks, intrinsic widths, stacking and repeated layout OK")


def check_document_layout(browser, root):
    key, qty, heading, action = (name() for _ in range(4))
    data = project(root, extra=f"<CommonCommand>{action}</CommonCommand>")
    owner = f"Documents/{data['doc']}.xml"
    listing = name()
    write(root, owner, (root / owner).read_text("utf-8-sig").replace("<Posting>",
          f"<DefaultListForm>Document.{data['doc']}.Form.{listing}</DefaultListForm><Posting>"))
    write(root, f"CommonCommands/{action}.xml", descriptor("CommonCommand", action, properties=
          f"<Group>FormCommandBarImportant</Group><CommandParameterType><Type>cfg:DocumentRef.{data['doc']}</Type>"
          "</CommandParameterType><Picture><Ref>StdPicture.DataHistory</Ref></Picture>"))
    ids = count(40)

    def item(kind, props="", *kids):
        body = "<ChildItems>" + "".join(kids) + "</ChildItems>" if kids else ""
        return f'<{kind} name="{name()}" id="{next(ids)}">{props}{body}</{kind}>'

    attrs = (f'<Attribute name="{key}" id="2"><Type><Type>xs:string</Type>'
             '<StringQualifiers><Length>13</Length></StringQualifiers></Type><FillCheck>ShowError</FillCheck></Attribute>'
             f'<Attribute name="{qty}" id="3"><Type><Type>xs:decimal</Type>'
             '<NumberQualifiers><Digits>4</Digits><FractionDigits>0</FractionDigits></NumberQualifiers></Type></Attribute>')
    low, high = name(), name()
    bar = item("AutoCommandBar", "",
               item("Button", f"<Title>{low}</Title><ButtonImportance>Supplementary</ButtonImportance>"),
               *(item("Button", f"<Title>{name()}</Title>") for _ in range(8)),
               item("Button", f"<Title>{high}</Title><ButtonImportance>Main</ButtonImportance>"))
    group = item("UsualGroup", f"<Group>Vertical</Group><Title>{heading}</Title><Representation>None</Representation>",
                 item("InputField", f"<DataPath>{key}</DataPath><HorizontalStretch>false</HorizontalStretch><SpinButton>true</SpinButton>"),
                 item("InputField", f"<DataPath>{qty}</DataPath>"),
                 item("Button", '<Type>UsualButton</Type><Font height="12"/><Height>1</Height>'))
    shared = item("ColumnGroup", "<ShowInHeader>true</ShowInHeader><Group>Horizontal</Group>",
                  *(item("InputField", "<ShowInHeader>false</ShowInHeader><HorizontalStretch>false</HorizontalStretch><Width>8</Width>") for _ in range(2)))
    custom = name()
    table_bar = item("AutoCommandBar", "", item("Button", f"<Title>{custom}</Title>"))
    grid = item("Table", "<AutoMarkIncomplete>true</AutoMarkIncomplete>" + table_bar,
                *(item("InputField", "<Width>20</Width>") for _ in range(4)), shared)
    path = data["path"] + "/Ext/Form.xml"
    template = (root / path).read_text("utf-8-sig")
    write(root, path, template[:template.index("<AutoCommandBar")] + bar +
          f"<ChildItems>{group}{grid}</ChildItems>" +
          template[template.index("<Attributes>"):].replace("</Attributes>", attrs + "</Attributes>"))
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1500, "height": 1100})
        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click()
        paper = page.locator("#preview .paper")
        expect(paper.locator(".legend")).to_have_text(heading)
        inputs = paper.locator(".field > .input")
        expect(inputs.first.locator(".zero")).to_have_count(0)
        expect(inputs.last.locator(".zero")).to_have_text("0")
        expect(paper.locator(".input.required")).to_have_count(1)
        assert inputs.first.bounding_box()["width"] == 13 * 10 + 11 + 21
        assert inputs.last.bounding_box()["width"] == 4 * 10 + 11 + 21
        assert paper.locator(".vertical>.cmd").bounding_box()["height"] > 26
        expect(paper.locator(".cells.required")).to_have_count(1)
        row_bar = paper.locator(".grid .commandbar")
        buttons = [row_bar.get_by_text("Добавить", exact=True),
                   row_bar.locator('[aria-label="Вверх"]'), row_bar.locator('[aria-label="Вниз"]'),
                   row_bar.get_by_text(custom, exact=True)]
        positions = [button.bounding_box()["x"] for button in buttons]
        assert positions == sorted(positions), positions
        expect(row_bar.locator(".compact .moveArrow")).to_have_count(2)
        pair = row_bar.locator(".compact").bounding_box()
        assert pair["width"] == 60 and pair["height"] == 26
        assert buttons[1].bounding_box()["y"] == buttons[-1].bounding_box()["y"]
        expect(row_bar.locator(".moveArrow.arrow-down")).to_have_count(1)
        expect(row_bar.locator(".moveArrow.arrow-up")).to_have_count(1)
        assert paper.locator(".cells").evaluate("e=>e.scrollWidth<=e.clientWidth")
        assert abs(paper.locator("th").last.bounding_box()["width"] - 2 * (8 * 10 + 17)) <= 1
        tools = paper.locator(".commandbar").first
        expect(tools.locator(f'[aria-label="{action}"]')).to_be_visible()
        expect(tools.locator('[aria-label="Показать в списке"]')).to_have_count(1)
        expect(tools.locator(":scope > .autoHelp")).to_have_text("?")
        expect(tools.locator(f':scope > [aria-label="{high}"]')).to_be_visible()
        expect(tools.locator(f'.moreCommands [aria-label="{low}"]')).to_have_count(1)
        assert tools.bounding_box()["height"] == tools.locator(".primary").bounding_box()["height"]
        hidden = tools.locator(".moreCommands .cmd[data-control]").first
        ref = hidden.get_attribute("data-control")
        page.evaluate("ref=>selectItem(active,ref,true)", ref)
        expect(hidden).to_be_visible()
        page.add_style_tag(content="#preview .paper {width:450px}")
        page.evaluate("""() => {
          active.doc.layout.excluded = ['ShowInList'];
          active.doc.layout.children.find(n => n.kind === 'Table').excluded = ['Add'];
          paintForm(active);
        }""")
        expect(tools.locator('[aria-label="Показать в списке"]')).to_have_count(0)
        expect(tools.locator(".moreCommands .autoHelp")).to_have_text("Справка")
        expect(buttons[0]).to_have_count(0)
        assert buttons[1].bounding_box()["x"] < buttons[2].bounding_box()["x"] < buttons[3].bounding_box()["x"]
        assert not page.evaluate("active.dirty")
        page.close()
        print("Document attribute sizing, title, shared columns and command overflow OK")


def check_bound_sections(browser, root):
    data = project(root)
    owner = f"Documents/{data['doc']}.xml"
    xml = (root / owner).read_text("utf-8-sig")
    for key, digits, scale, sign in zip(data["columns"], (4, 15, 12), (0, 2, 0), ("Any", "Any", "Nonnegative")):
        prefix = f"<Name>{key}</Name><Comment/><Type>"
        xml = xml.replace(prefix + "<Type>xs:string</Type>", prefix + "<Type>xs:decimal</Type>"
                          f"<NumberQualifiers><Digits>{digits}</Digits><FractionDigits>{scale}</FractionDigits>"
                          f"<AllowedSign>{sign}</AllowedSign></NumberQualifiers>")
    write(root, owner, xml)
    path = data["path"] + "/Ext/Form.xml"
    xml = (root / path).read_text("utf-8-sig")
    ids = count(50)

    def item(kind, props="", *kids):
        content = "<ChildItems>" + "".join(kids) + "</ChildItems>" if kids else ""
        return f'<{kind} name="{name()}" id="{next(ids)}">{props}{content}</{kind}>'

    row = "<Group>Horizontal</Group><ShowTitle>false</ShowTitle>"
    col = "<Group>Vertical</Group><ShowTitle>false</ShowTitle>"
    spacer = item("UsualGroup", row, item("LabelDecoration", f"<Title>{name()}</Title>"),
                  item("LabelDecoration", "<HorizontalStretch>true</HorizontalStretch>"), item("Button"))
    strings = [name() for _ in range(3)]
    attrs = "".join(f'<Attribute name="{key}" id="{i}"><Type><Type>xs:string</Type>'
                    f'<StringQualifiers><Length>{length}</Length></StringQualifiers></Type></Attribute>'
                    for i, (key, length) in enumerate(zip(strings, (28, 14, 4)), 2))
    xml = xml.replace("</Attributes>", attrs + "</Attributes>")
    lead = item("UsualGroup", col, item("InputField", f"<DataPath>{strings[0]}</DataPath><Width>16</Width>"),
                item("InputField", f"<DataPath>{strings[0]}</DataPath>"))
    middle = item("UsualGroup", col, *(item("InputField", f"<DataPath>{key}</DataPath>") for key in strings[1:]))
    fixed = item("UsualGroup", col, item("InputField", "<Width>8</Width><HorizontalStretch>false</HorizontalStretch>"))
    extra = item("Table", "<SearchControlLocation>CommandBar</SearchControlLocation>" +
                 "<VerticalStretch>false</VerticalStretch><HeightInTableRows>5</HeightInTableRows>" + item("AutoCommandBar"), item("InputField"))
    xml = xml.replace("<Pages ", spacer + item("UsualGroup", row, lead, middle, fixed) + "<Pages ", 1)
    xml = xml.replace("<DataPath>" + data["main"] + "." + data["table"] + ".LineNumber",
                      "<Width>110</Width><HorizontalStretch>false</HorizontalStretch><DataPath>" +
                      data["main"] + "." + data["table"] + ".LineNumber")
    xml = xml.replace(f"<DataPath>{data['main']}.{data['table']}</DataPath>",
                      f"<DataPath>{data['main']}.{data['table']}</DataPath><VerticalStretch>false</VerticalStretch><HeightInTableRows>3</HeightInTableRows>")
    write(root, path, xml.replace("</Pages>", "</Pages>" + extra))
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1700, "height": 1400})
        page.goto(url)
        open_document(page, data)
        page.locator("#tabs .tab").filter(has_text=data["form"]).click()
        paper = page.locator("#preview .paper")
        gap = paper.locator(".emptyDecoration")
        expect(gap).to_be_visible()
        assert gap.bounding_box()["width"] > gap.locator("..").bounding_box()["width"] / 2
        columns = paper.locator(".horizontal>.vertical")
        first, center, last = [c.bounding_box() for c in columns.all()]
        assert first["y"] == center["y"] == last["y"]
        assert min(first["width"], center["width"]) > last["width"], (first, center, last)
        inputs = columns.locator(".input").evaluate_all("els=>els.map(e=>e.offsetWidth)")
        assert inputs == [411, 411, 411, 4 * 10 + 11, 8 * 10 + 11], inputs
        grids = paper.locator(".grid")
        expect(grids.first.locator(".search-placeholder")).to_be_visible()
        expect(grids.first.locator('[aria-label="Управление поиском"]')).to_have_count(0)
        expect(grids.last.locator('[aria-label="Управление поиском"]')).to_be_visible()
        widths = page.evaluate("active.doc.layout.columnWidths")
        assert [widths[f"{data['main']}.{data['table']}.{key}"] for key in data["columns"]] == [5, 17, 12]
        boxes = paper.locator(".cells")
        assert boxes.first.evaluate("""box=>{
          const strip = box.querySelector('.rowScroll');
          const before = strip.getBoundingClientRect().right;
          box.scrollLeft = box.scrollWidth;
          return box.scrollLeft > 0 && Math.abs(before - strip.getBoundingClientRect().right) < 1;
        }""")
        heights = boxes.evaluate_all("els=>els.map(e=>e.offsetHeight)")
        row_height = boxes.first.locator("tbody td").first.evaluate("e=>e.offsetHeight")
        assert heights[1] - heights[0] == 2 * row_height, heights
        tabs = paper.locator(".pagebar button")
        tabs.last.click()
        tabs.first.click()
        assert heights == boxes.evaluate_all("els=>els.map(e=>e.offsetHeight)")
        assert not page.evaluate("active.dirty")
        page.close()
        print("Object section widths, automatic search, spacers and column sizing OK")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "src"
        check_picture_archives(Path(tmp) / "pictures")
        args = controls(root)
        with reader(root) as url:
            browser = launch(pw)
            check_bound_sections(browser, Path(tmp) / "sections" / "src")
            check_document_layout(browser, Path(tmp) / "document" / "src")
            check_page_layout(browser, Path(tmp) / "layout" / "src")
            check_parallel_fields(browser, Path(tmp) / "parallel" / "src")
            check_group_metrics(browser, Path(tmp) / "metrics" / "src")
            check_dynamic_list(browser, Path(tmp) / "dynamic" / "src")
            check(browser.new_page(viewport={"width":1800, "height":2600}), url, *args)
            browser.close()
