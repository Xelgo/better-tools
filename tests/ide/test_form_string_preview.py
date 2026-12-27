"""String field appearance in Taxi and the light and dark form interfaces."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_form_looks import item, preview, show, sync_playwright
from test_thumbnails import png
from metadata import Dump


class StringPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = sync_playwright().start()
        cls.addClassCleanup(tools.stop)
        browser = tools.chromium.launch(headless=True)
        cls.addClassCleanup(browser.close)
        cls.page = browser.new_page(viewport={"width": 1200, "height": 950})
        cls.page.set_default_timeout(1500)
        preview(cls.page)

    def draw(self, kind, look="taxi", **values):
        show(self.page, "Пример", [item(kind, "Реквизит", **values)], look=look)
        return self.page.locator('[data-control="Реквизит"]')

    def test_string_fields(self):
        control = self.draw("InputField", InputHint="Ввод")
        self.assertEqual(control.locator(".inputHint").inner_text(), "Ввод")
        control = self.draw("LabelField")
        self.assertEqual(control.inner_text(), "Реквизит:")
        self.assertEqual(control.locator(".input").count(), 0)
        for kind, width, height in (("PictureField", 122, 130), ("HTMLDocumentField", 500, 260),
                                    ("TextDocumentField", 500, 260)):
            with self.subTest(kind=kind):
                control = self.draw(kind)
                self.assertEqual(control.locator(".input,.chooser,iframe,object,img").count(), 0)
                label = control.locator(".fieldLabel")
                self.assertEqual(label.inner_text(), "Реквизит:")
                area = control.locator(".fieldArea")
                box = area.bounding_box()
                self.assertEqual((box["width"], box["height"]), (width, height))
                self.assertLess(label.bounding_box()["y"], box["y"])
                self.assertEqual(area.evaluate("e => getComputedStyle(e).borderTopWidth"), "1px")
                self.assertEqual(area.locator(".textMargin").count(), int(kind == "TextDocumentField"))

    def test_areas(self):
        text = '<img src="https://example.invalid/picture" onerror="alert(1)">'
        for kind in ("PictureField", "HTMLDocumentField", "TextDocumentField"):
            with self.subTest(kind=kind):
                control = self.draw(kind, Width="24", Height="7", AutoMaxHeight="false", MaxHeight="4",
                                    HorizontalStretch="false", VerticalStretch="false",
                                    TitleLocation="Left", BorderColor="web:Red", NonselectedPictureText=text)
                box = control.locator(".fieldArea")
                self.assertGreater(box.bounding_box()["x"], control.locator(".fieldLabel").bounding_box()["x"])
                self.assertEqual(box.bounding_box()["width"], 240)
                self.assertEqual(box.bounding_box()["height"], 104)
                self.assertEqual(box.evaluate("e => getComputedStyle(e).borderTopColor"), "rgb(255, 0, 0)")
                self.assertEqual(box.text_content(), text if kind == "PictureField" else "")
                self.assertEqual(box.locator("iframe,img,object,script").count(), 0)
                control = self.draw(kind, TitleLocation="None", AutoMaxWidth="false", MaxWidth="8")
                self.assertEqual(control.locator(".fieldLabel").count(), 0)
                self.assertEqual(control.locator(".fieldArea").bounding_box()["width"], 80)

    def test_images_and_border(self):
        control = self.draw("PictureField", ValuesPicture="StdPicture.Refresh", PictureSize="Proportionally",
                            Border="Double", NonselectedPictureText="Нет значения")
        area = control.locator(".fieldArea")
        self.assertEqual(area.locator(".glyph").count(), 1)
        self.assertEqual(area.evaluate("e => getComputedStyle(e).borderStyle"), "double")
        control = self.draw("PictureField", Border="WithoutBorder")
        self.assertEqual(control.locator(".fieldArea").evaluate("e => getComputedStyle(e).borderStyle"), "none")
        control = self.draw("LabelField", Border="Single", TitleLocation="Right")
        self.assertEqual(control.inner_text(), "Реквизит")
        self.assertEqual(control.evaluate("e => getComputedStyle(e).borderStyle"), "solid")
        control = self.draw("InputField", ChoiceButton="true", ChoiceButtonPicture="StdPicture.Refresh")
        self.assertEqual(control.locator(".chooser .glyph").count(), 1)

    def test_common_pictures_on_open(self):
        with TemporaryDirectory() as tmp:
            for name in ("Фото", "Выбор"):
                target = Path(tmp) / "CommonPictures" / name / "Ext/Picture/Picture.png"
                target.parent.mkdir(parents=True)
                target.write_bytes(png(12, 34, 56))
            raw = """<Form version="2.20" xmlns:xr="xr"><ChildItems>
              <PictureField name="Фото" id="1"><ValuesPicture><xr:Ref>CommonPicture.Фото</xr:Ref></ValuesPicture></PictureField>
              <InputField name="Ввод" id="2"><ChoiceButton>true</ChoiceButton>
                <ChoiceButtonPicture><xr:Ref>CommonPicture.Выбор</xr:Ref></ChoiceButtonPicture>
              </InputField>
              <PictureField name="Ссылка" id="3"><ValuesPicture><xr:Ref>https://example.invalid/</xr:Ref></ValuesPicture></PictureField>
            </ChildItems></Form>""".encode()
            layout = Dump(tmp).form("Form.xml", raw)
            self.assertEqual(set(layout["pictures"]), {"CommonPicture.Фото", "CommonPicture.Выбор"})
            show(self.page, "Тест", layout["children"], pictures=layout["pictures"])
            self.assertEqual(self.page.locator(".fieldArea img,.chooser img").count(), 2)
            self.assertTrue(self.page.locator("img").evaluate_all("els => els.every(e => e.src.startsWith('data:image/'))"))

    def test_external_toolbar(self):
        for auto in (True, False):
            form = item("Form", "Тест", item("PictureField", "Фото"), bar=[], barRef="bar", autofill=auto)
            self.page.evaluate("""root => {
                window.active = null;
                const pane = renderForm(root, {kind: "ExternalDataProcessor", label: "Обработка"});
                document.getElementById("preview").replaceChildren(pane);
                pane.fitPages();
            }""", form)
            self.assertEqual(self.page.locator(".moreCommands").count(), int(auto))
            self.assertEqual(self.page.locator(".autoHelp").count(), 0)

    def test_themes_and_resizing(self):
        for look in ("taxi", "light", "dark"):
            with self.subTest(look=look):
                show(self.page, "Пример", [item("TextDocumentField", "Текст", Height="3"),
                     item("HTMLDocumentField", "HTML", Width="20", HorizontalStretch="false")],
                     room=680, look=look)
                areas = self.page.locator(".fieldArea")
                self.assertEqual(areas.count(), 2)
                self.assertEqual(areas.first.bounding_box()["width"], 680)
                self.assertEqual(areas.last.bounding_box()["width"], 200 if look == "taxi" else 220)
                background = areas.first.evaluate("e => getComputedStyle(e).backgroundColor")
                self.assertEqual(background, "rgb(26, 26, 26)" if look == "dark" else "rgb(255, 255, 255)")
                self.page.evaluate("""() => {
                    const pane = document.querySelector(".paper");
                    pane.style.width = "480px";
                    pane.fitPages();
                }""")
                self.assertLess(areas.first.bounding_box()["width"], 480)

    def test_radio(self):
        for mode in ("Auto", "RadioButtons", "Tumbler"):
            with self.subTest(mode=mode):
                control = self.draw("RadioButtonField", RadioButtonType=mode)
                options = control.locator(".radio")
                self.assertEqual(options.all_text_contents(), [f"<Значение {i}>" for i in range(1, 4)])
                self.assertEqual(len(set(options.evaluate_all("els => els.map(e => e.offsetTop)"))), 1)
                self.assertEqual(control.locator(".tumbler").count(), int(mode == "Tumbler"))
                if mode == "Tumbler":
                    self.assertEqual(options.first.bounding_box()["height"], 25)
        control = self.draw("RadioButtonField", choices=["А", "Б", "В"], ColumnsCount="2")
        self.assertEqual(len(set(control.locator(".radio").evaluate_all("els => els.map(e => e.offsetTop)"))), 2)
