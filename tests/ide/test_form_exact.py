"""Порядок измерений при быстром открытии формы, #478."""

from test_module_panel import Browser, expect, write
from check_forms import project


CAPTIONS = (
    "СведенияОЗаказе", "Контакты", "ДругиеУчастникиЗаказа", "ДополнительныеПараметры",
    "ЗатратыНаПеревозку", "УсловияДоставки", "ПроверкаНомера", "ДокументыОбОплате",
    "ТехническиеДанные",
)

BAR = """
<CommandBar name="Инструменты" id="10"><ChildItems>
  <ButtonGroup name="Действия" id="11"><CommandSource>Form</CommandSource><ChildItems>
    <ButtonGroup name="Группа" id="12"><ChildItems>
      <Button name="Обновить" id="13"><CommandName>Form.StandardCommand.Write</CommandName></Button>
      <Button name="Подсказка" id="14"><CommandName>Form.StandardCommand.Help</CommandName>
        <LocationInCommandBar>InCommandBar</LocationInCommandBar></Button>
    </ChildItems></ButtonGroup>
  </ChildItems></ButtonGroup>
</ChildItems></CommandBar>"""


def pages(names, inner="", start=100):
    parts = []
    for index, name in enumerate(names, 1):
        key = start + 10 * index
        field = f'<InputField name="Поле{key}" id="{key + 1}"><DataPath>{{main}}.Number</DataPath></InputField>'
        items = inner if inner and index == 2 else field
        parts.append(f'<Page name="{name}" id="{key}"><ChildItems>{items}</ChildItems></Page>')
    return f'<Pages name="Разделы{start}" id="{start}"><ChildItems>{"".join(parts)}</ChildItems></Pages>'


class ExactPreview(Browser):
    def prepare(self, controls):
        self.root = self.folder / "Формы"
        data = project(self.root, controls)
        path = data["path"]
        file = self.root / path / "Ext/Form.xml"
        xml = file.read_text("utf-8-sig").replace(controls, controls.format(**data))
        file.write_text(xml, "utf-8-sig")
        write(self.root, path + "/Ext/Help.xml", "<Help/>")
        return path + ".xml"

    def open_form(self, page, path):
        # Между созданием элементов и ответом воркера браузер успевает отрисовать кадр.
        page.evaluate("""() => {
            const send = Worker.prototype.postMessage;
            Worker.prototype.postMessage = function (...args) {
                if (!args[0]?.opening) return send.apply(this, args);
                window.measuredOpening = true;
                requestAnimationFrame(() => requestAnimationFrame(() =>
                    requestAnimationFrame(() => send.apply(this, args))));
            };
        }""")
        page.evaluate("path => openReference(path)", path)
        page.wait_for_function("""() => {
            const f = $("preview").firstElementChild;
            return active?.ready && !f?.request && f?.drawn && !f.drawn.doc.firstView;
        }""")
        self.assertTrue(page.evaluate('window.measuredOpening && $("preview").firstElementChild.drawn.times.background'))

    def render(self):
        path = self.prepare(BAR + pages(CAPTIONS))
        with self.session(width=1600) as page:
            self.open_form(page, path)
            return page.evaluate("""async () => {
                const frame = $("preview").firstElementChild;
                const tick = () => new Promise(done => requestAnimationFrame(done));
                const settle = async () => {
                    await frame.contentDocument.fonts.ready;
                    await tick();
                    await tick();
                };
                const tabs = () => Array.from(frame.root.querySelectorAll('.fp-pages-tab[role="tab"]'));
                const title = tab => tab.querySelector(".fp-page-tab-title");
                const widths = () => tabs().map(tab => [tab.getBoundingClientRect().width, title(tab).scrollWidth]);
                await settle();
                const help = Array.from(frame.root.querySelectorAll(".fp-help-item"), el => el.dataset.name);
                const spacing = tabs().map(tab => title(tab).style.letterSpacing);
                for (const tab of [...tabs().slice(1), tabs()[0]]) {
                    tab.click();
                    await settle();
                }
                const returned = widths();
                // Сравниваем с обычной отрисовкой уже открытой формы на том же экране.
                frame.drawn.settings = null;
                formCoreBridge.show(active, false, frame.drawn.look);
                while (frame.request || frame.resizeRequest) await tick();
                await settle();
                return { help, spacing, returned, widths: widths(),
                    finalSpacing: tabs().map(tab => title(tab).style.letterSpacing) };
            }""")

    def test_tab_widths_after_return(self):
        result = self.render()
        self.assertEqual(len(result["returned"]), len(CAPTIONS))
        self.assertEqual(result["returned"], result["widths"])

    def test_tab_letter_spacing(self):
        result = self.render()
        self.assertTrue(any(result["finalSpacing"]))
        self.assertEqual(result["spacing"], result["finalSpacing"])

    def test_standard_and_authored_help(self):
        self.assertEqual(self.render()["help"], ["_stdHelp", "Подсказка"])

    def test_collapsed_group_survives_edit_and_undo(self):
        path = self.prepare("""
          <UsualGroup name="Шапка" id="19">
            <Group>Vertical</Group><Representation>None</Representation><ShowTitle>false</ShowTitle>
            <ChildItems><UsualGroup name="Параметры" id="20">
            <Title><v8:item><v8:lang>ru</v8:lang><v8:content>Адрес</v8:content></v8:item></Title>
            <Group>Vertical</Group><Behavior>Collapsible</Behavior><ControlRepresentation>Picture</ControlRepresentation>
            <ChildItems>
              <InputField name="Номер" id="21"><DataPath>{main}.Number</DataPath></InputField>
            </ChildItems>
            </UsualGroup></ChildItems>
          </UsualGroup>""" + pages(CAPTIONS[:2]))
        with self.session() as page:
            self.open_form(page, path)
            preview = page.frame_locator("#preview iframe")
            toggle = preview.locator('[data-name="Параметры"] .fp-collapsible-title')
            number = preview.locator('[data-name="Номер"][data-control]')
            expect(number).to_be_visible()
            toggle.click()
            expect(number).to_be_hidden()
            page.locator("#outline .part").get_by_text("Параметры", exact=True).click()
            if not page.locator("#palette").is_visible():
                page.keyboard.press("F4")
            title = page.locator('#palette [data-key="Title"] :is(input,textarea)').first
            title.fill("Новый адрес")
            title.press("Tab")
            expect(toggle).to_contain_text("Новый адрес")
            expect(toggle).to_be_visible()
            expect(toggle).to_have_attribute("aria-expanded", "false")
            self.assertTrue(page.evaluate("active.dirty"))
            preview.locator('[data-page-source-name="Контакты"]').first.click()
            expect(preview.locator('[data-name="Поле120"][data-control]')).to_be_visible()
            toggle.click()
            expect(number).to_be_visible()
            toggle.click()
            expect(number).to_be_hidden()
            page.evaluate("historyStep(false)")
            expect(toggle).to_contain_text("Адрес")
            expect(toggle).to_be_visible()
            expect(toggle).to_have_attribute("aria-expanded", "false")
            self.assertFalse(page.evaluate("active.dirty"))
            toggle.click()
            expect(number).to_be_visible()

    def test_button_without_command_stays_dimmed(self):
        path = self.prepare("""
          <Button name="Действие" id="22"><CommandName>0</CommandName></Button>
          <Button name="СПодписью" id="23"><CommandName>0</CommandName><Title>Ввод</Title></Button>""")
        with self.session() as page:
            self.open_form(page, path)
            view = page.frame_locator("#preview iframe")
            expect(view.locator('[data-name="Действие"][data-control]')).to_have_css("opacity", "0.65")
            expect(view.locator('[data-name="СПодписью"][data-control]')).to_have_css("opacity", "1")
