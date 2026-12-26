"""How often the editor reads an open form."""

from test_module_panel import Browser, COMMON, DOCUMENT, FORM, descriptor, open_module, write
from test_session_tabs import reads

BASE = f"Documents/{DOCUMENT}/Forms/{FORM}"
MODULE = BASE + "/Ext/Form/Module.bsl"
XML = BASE + "/Ext/Form.xml"


class FormReads(Browser):
    def forms(self):
        names = [FORM + str(i) for i in range(10)]
        doc = f"Documents/{DOCUMENT}.xml"
        body = (self.root / doc).read_text("utf-8-sig")
        write(self.root, doc, body.replace(f"<Form>{FORM}</Form>", "".join(f"<Form>{n}</Form>" for n in names)))
        form = (self.root / XML).read_text("utf-8-sig")
        paths = [f"Documents/{DOCUMENT}/Forms/{n}" for n in names]
        for name, path in zip(names, paths):
            write(self.root, path + ".xml", descriptor("Form", name))
            write(self.root, path + "/Ext/Form.xml", form)
            write(self.root, path + "/Ext/Form/Module.bsl", "// Строка\n" * 40)
        return paths

    def test_module_before_designer(self):
        with self.session() as page:
            open_module(page, MODULE)
            paths = reads(page)
            results = page.evaluate("""async () => {
                const suggest = async () => {
                    const result = await bslContext.complete(active.model, {lineNumber: 1, column: 1}, {}, {});
                    return result.suggestions.some(s => s.label === "Объект");
                };
                return [...await Promise.all([suggest(), suggest()]), await suggest()];
            }""")
            self.assertEqual(results, [True] * 3)
            page.click("#formDesign")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.assertEqual(paths.count(XML), 1)

    def test_expression_without_module_tab(self):
        with self.session() as page:
            result = page.evaluate("""async path => {
                const model = monaco.editor.createModel("", "bsl");
                bslContext.attachExpression(model, () => ({path, valid: () => true, locals: []}));
                const result = await bslContext.complete(model, {lineNumber: 1, column: 1}, {}, {});
                model.dispose();
                return [result.suggestions.some(s => s.label === "Объект"), tabs.length];
            }""", MODULE)
            self.assertEqual(result, [True, 0])

    def test_form_and_rights_notifications(self):
        forms = self.forms()
        with self.session() as page:
            page.evaluate("""async paths => {
                for (const path of paths) await show(await resolveFileNode(path + ".xml"), "form");
            }""", forms)
            self.assertEqual(page.evaluate("tabs.filter(t => t.mode === 'form' && t.ready).length"), 10)
            xml = forms[-1] + "/Ext/Form.xml"
            events = [xml, "Roles/Менеджер/Ext/Rights.xml"]
            paths = reads(page)
            batches = []

            def changes(route):
                response = route.fetch()
                data = response.json()
                batches.append([p for p in paths if p.endswith("/Ext/Form.xml")])
                paths.clear()
                data.update(paths=events[:1], roots=[], reset=False, polling=False)
                del events[:1]
                route.fulfill(response=response, json=data)

            page.route("**/api/source-changes?*", changes)
            # The next poll starts only when all reads in the preceding one have finished.
            with page.expect_response(lambda r: "/api/source-changes?" in r.url and len(batches) >= 3):
                pass
            self.assertEqual([len(batch) for batch in batches[1:3]], [1, 0])
            self.assertEqual(batches[1], [xml])

    def test_history_releases_closed_models(self):
        forms = self.forms()
        with self.session() as page:
            # Observe the places created by the jumps without exposing the history in the IDE.
            page.evaluate("""async paths => {
                window.places = new Set();
                for (const path of paths) {
                    await openReference(path + "/Ext/Form/Module.bsl");
                    const assign = Object.assign;
                    Object.assign = (place, ...args) => {
                        const result = assign(place, ...args);
                        if (place.model === active.model && place.id && place.line === 25) places.add(place);
                        return result;
                    };
                    try { jumpLine(25, 4); } finally { Object.assign = assign; }
                }
            }""", forms)
            self.assertEqual(page.evaluate("places.size"), 10)
            open_module(page, COMMON)
            page.evaluate("closeOwners(tabs.filter(t => t.mode === 'form'))")
            self.assertEqual(page.evaluate("[...places].filter(p => p.model || p.id).length"), 0)
            page.evaluate("codeHistory.go(-1)")
            page.wait_for_function("""path => active?.ready && active.path === path &&
                editor.getModel() === active.model && editor.getPosition().lineNumber === 25""",
                                   arg=forms[-1] + "/Ext/Form/Module.bsl")
            self.assertEqual(page.evaluate("editor.getPosition().column"), 4)
