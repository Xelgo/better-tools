"""Общий Worker окна на двух независимых формах с одноимёнными картинками."""

from base64 import b64encode

from test_module_panel import Browser, descriptor, expect, write
from test_thumbnails import png


class PreviewWorker(Browser):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "Формы"
        self.colors = {"Первая": (227, 41, 55), "Вторая": (10, 170, 240)}
        forms = "".join(f"<CommonForm>{name}</CommonForm>" for name in self.colors)
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример", forms))
        for name, color in self.colors.items():
            path = "CommonForms/" + name
            write(self.root, path + ".xml", descriptor("CommonForm", name))
            write(self.root, path + "/Ext/Form.xml", f"""<Form version="2.20" xmlns:xr="xr"><ChildItems>
                <PictureDecoration name="Знак" id="1"><Picture><xr:Abs>Picture.png</xr:Abs>
                <xr:LoadTransparent>false</xr:LoadTransparent></Picture><PictureSize>RealSize</PictureSize>
                </PictureDecoration><InputField name="{name}" id="2"/></ChildItems></Form>""")
            picture = self.root / path / "Ext/Form/Items/Знак/Picture.png"
            picture.parent.mkdir(parents=True)
            picture.write_bytes(png(*color))

    def open(self, page, name):
        page.evaluate("path => openReference(path)", f"CommonForms/{name}.xml")
        page.wait_for_function("name => active?.ready && active.n.label === name", arg=name)

    def drawn(self, page, name, background=True):
        page.wait_for_function("""name => {
            const f = $("preview").firstElementChild;
            return f?.t === active && !f.request && f.drawn && f.root.querySelector('[data-name="' + name + '"]');
        }""", arg=name)
        self.assertEqual(page.evaluate('$("preview").firstElementChild.drawn.times.background'), background)

    def test_pictures_are_scoped_to_frame(self):
        with self.session() as page:
            workers = []
            page.on("worker", lambda w: workers.append(w) if w.url.endswith("formCoreWorker.js") else None)
            owners = []
            for name, color in self.colors.items():
                self.open(page, name)
                self.drawn(page, name)
                self.assertEqual(len(workers), 1)
                # Проверяем байты на стороне расчёта и пиксель в самом предпросмотре.
                owner, data = workers[0].evaluate("""() => {
                    self.forgotten = new Promise(done => self.addEventListener("message",
                        () => done(Object.keys(previous)), {once: true}));
                    return [currentOwner, previous["@item:Знак/Picture.png"]?.data];
                }""")
                owners.append(owner)
                self.assertEqual(data, b64encode(png(*color)).decode())
                image = page.frame_locator("#preview iframe").locator('[data-name="Знак"] img').first
                expect(image).to_be_visible()
                self.assertEqual(image.evaluate("""async img => {
                    await img.decode();
                    const ctx = document.createElement("canvas").getContext("2d");
                    ctx.drawImage(img, 0, 0);
                    return [...ctx.getImageData(1, 1, 1, 1).data];
                }"""), [*color, 255])
                page.evaluate("closeOwners(tabs.slice())")
                self.assertEqual(workers[0].evaluate("Promise.race([self.forgotten, new Promise(r => setTimeout(r, 2000))])"), [])
            self.assertNotEqual(*owners)

    def stall(self, page):
        # Блокируем только первый расчёт. Следующая форма использует настоящий движок.
        page.evaluate("""() => {
            const Native = window.Worker;
            window.Worker = class extends Native {
                constructor(url, options) {
                    super(url, options);
                    if (!String(url).endsWith("formCoreWorker.js")) return;
                    window.Worker = Native;
                    this.postMessage = data => { if (data.model) window.stalled = this; };
                }
                terminate() { window.stopped = true; super.terminate(); }
            };
        }""")
        self.open(page, "Первая")
        page.wait_for_function("!!window.stalled")

    def test_close_hung_form(self):
        with self.session() as page:
            self.stall(page)
            # Закрытие должно освобождать расчёт и без события от удалённого iframe.
            page.evaluate("""$("preview").firstElementChild.contentWindow.addEventListener("pagehide",
                e => e.stopImmediatePropagation(), {capture: true})""")
            page.click("#tabs .tabClose")
            expect(page.locator("#preview iframe")).to_have_count(0)
            self.assertTrue(page.evaluate("!!window.stopped"))
            self.open(page, "Вторая")
            self.drawn(page, "Вторая")

    def test_pagehide_stops_calculation(self):
        with self.session() as page:
            self.stall(page)
            page.evaluate("""() => {
                const view = $("preview").firstElementChild.contentWindow;
                view.dispatchEvent(new view.PageTransitionEvent("pagehide"));
            }""")
            self.assertTrue(page.evaluate("!!window.stopped"))
            self.assertIsNone(page.evaluate('$("preview").firstElementChild.request'))
            self.open(page, "Вторая")
            self.drawn(page, "Вторая")

    def test_switch_from_hung_form(self):
        with self.session() as page:
            self.stall(page)
            self.open(page, "Вторая")
            self.assertTrue(page.evaluate("!!window.stopped"))
            self.drawn(page, "Вторая")
            self.open(page, "Первая")
            self.drawn(page, "Первая")

    def test_worker_error(self):
        with self.session() as page:
            self.stall(page)
            page.evaluate("""stalled.dispatchEvent(new ErrorEvent("error", {message: "Расчёт прерван"}))""")
            self.drawn(page, "Первая", False)
            self.assertTrue(page.evaluate("window.stopped"))
            self.open(page, "Вторая")
            self.drawn(page, "Вторая")

    def test_layout_timeout(self):
        with self.session() as page:
            page.clock.install()
            self.stall(page)
            page.clock.fast_forward(15_000)
            self.assertFalse(page.evaluate("!!window.stopped"))
            page.clock.fast_forward(45_000)
            self.assertTrue(page.evaluate("!!window.stopped"))
            self.drawn(page, "Первая", False)
            self.open(page, "Вторая")
            self.drawn(page, "Вторая")
