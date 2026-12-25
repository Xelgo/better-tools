"""The code map of the main editor is off by default, is switched in the IDE settings and stays there."""

import unittest

from test_module_panel import Browser, COMMON, MANAGER, expect, open_module, write

# Widths of the maps in all editors except the main one.
OTHERS = """monaco.editor.getEditors().filter(e => e !== editor).map(e => e.getLayoutInfo().minimap.minimapWidth)"""
EDGES = """() => {
  const box = selector => document.querySelector("#editor " + selector).getBoundingClientRect();
  // The width of the text includes the place of the scroll bar.
  const {contentLeft, contentWidth, verticalScrollbarWidth} = editor.getLayoutInfo();
  return {text: box(".monaco-editor").left + contentLeft + contentWidth - verticalScrollbarWidth, left: box(".minimap").left,
    right: box(".minimap").right, ruler: box(".decorationsOverviewRuler").left,
    bar: box(".monaco-scrollable-element > .scrollbar.vertical").left};
}"""

# The lightest and the darkest opaque point of the region name in the first lines of the map.
NAME = """() => {
  const canvas = document.querySelector("#editor .minimap-decorations-layer");
  const {data} = canvas.getContext("2d").getImageData(0, 0, canvas.width, 16), light = [];
  for (let i = 0; i < data.length; i += 4) if (data[i + 3] > 230) light.push((data[i] + data[i + 1] + data[i + 2]) / 3);
  return [Math.max(...light), Math.min(...light)];
}"""


class CodeMap(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, COMMON, "#Область ПрограммныйИнтерфейс\n" + "".join(
            f"Процедура Проба{n}() Экспорт\n    Сообщить({n});\nКонецПроцедуры\n" for n in range(200))
            + "#КонецОбласти\n")

    def switch(self, page, on):
        page.click("#ideSettings")
        page.click('[data-section="interface"]')
        flag = page.get_by_label("Показывать карту кода")
        expect(flag).to_be_checked(checked=not on)
        flag.set_checked(on)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()

    def shown(self, page, on):
        page.wait_for_function("on => (editor.getLayoutInfo().minimap.minimapWidth > 0) === on", arg=on)
        code_map = page.locator("#editor .minimap")
        if on:
            expect(code_map).to_be_visible()
        else:
            expect(code_map).to_be_hidden()

    def settings(self, page, **data):
        url = page.url.rstrip("/") + "/api/ide-settings"
        if not data:
            return page.request.get(url).json()
        return page.request.post(url, data={"settings": data}, headers={
            "Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})

    def test_switch_is_applied_and_remembered(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.shown(page, False)
            old = self.settings(page)
            self.assertNotIn("minimap", old)
            self.assertEqual(self.settings(page, **old, minimap=1).status, 400)
            self.switch(page, True)
            self.shown(page, True)
            # The names of the regions are painted over the map.
            page.wait_for_function("""() => editor.getModel().getAllDecorations().some(
                d => d.options.minimap?.sectionHeaderText === "ПрограммныйИнтерфейс")""")
            edges = page.evaluate(EDGES)
            self.assertLessEqual(edges["text"], edges["left"] + 1)
            self.assertLessEqual(edges["right"], min(edges["ruler"], edges["bar"]) + 1)
            page.wait_for_function(f"() => ({NAME})()[1] < 100")
            page.emulate_media(color_scheme="dark")
            page.wait_for_function(f"() => ({NAME})()[0] > 150")
            page.emulate_media(color_scheme="light")
            page.wait_for_function(f"() => ({NAME})()[1] < 100")
            page.reload()
            page.wait_for_function("() => typeof active === 'object' && active?.ready")
            open_module(page, MANAGER)
            self.shown(page, True)
        with self.session() as page:
            open_module(page, COMMON)
            self.shown(page, True)
            self.switch(page, False)
            self.shown(page, False)
            # Versions without the map refuse unknown settings.
            self.assertNotIn("minimap", self.settings(page))
        with self.session() as page:
            open_module(page, COMMON)
            self.shown(page, False)

    def test_comparisons_have_no_map(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.switch(page, True)
            self.shown(page, True)
            page.evaluate("""() => {
                const host = document.createElement("div");
                host.style.cssText = "position: fixed; inset: 0";
                document.body.append(host);
                window.createReadOnlyDiff(host).setModel({original: monaco.editor.createModel("А = 1;", "bsl"),
                    modified: monaco.editor.createModel("А = 2;", "bsl")});
                window.openModuleMerge({pair: {left: "А = 1;", right: "А = 2;"}, source: "Источник",
                    row: {path: ["Модуль"], kind: "change"}, mode: "manual", accept() {}});
            }""")
            expect(page.locator("#moduleCounter")).to_contain_text("из")
            # Two editors of the comparison, three of the merge and the new watch expression of the debugger.
            self.assertEqual(page.evaluate(OTHERS), [0] * 6)


if __name__ == "__main__":
    unittest.main()
