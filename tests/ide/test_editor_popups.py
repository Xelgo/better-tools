"""Editor popups stay whole at the right and bottom edges of the editor."""

import unittest

from test_module_panel import Browser, expect, open_module, write
from clean_dump import OBJECT_MODULE

LONG = "ПолучитьОченьДлинноеОписаниеПредставленияПредметаСтрокой"
# The analyzer is off in CI, so the hover and the parameters come from the test.
PROVIDERS = """name => {
  const label = name + "(Предмет, ДополнительныеПараметры = Неопределено, ВыводитьПредупреждение = Ложь)";
  monaco.languages.registerHoverProvider("bsl", {provideHover: () => ({contents: [{value: label}, {value: label}]})});
  monaco.languages.registerSignatureHelpProvider("bsl", {
    signatureHelpTriggerCharacters: ["("],
    provideSignatureHelp: () => ({dispose() {}, value: {activeSignature: 0, activeParameter: 0,
      signatures: [{label, documentation: "Описание параметров. ".repeat(15),
                    parameters: [{label: "Предмет", documentation: "Текст сообщения."}]}]}}),
  });
}"""
# Put the end of the code into the corner of the visible text, two lines above its bottom.
CORNER = """([host, code]) => {
  const editor = window.corner = monaco.editor.getEditors().find(e => e.getDomNode()?.closest(host));
  const {contentWidth, height} = editor.getLayoutInfo();
  const width = editor.getOption(monaco.editor.EditorOption.fontInfo).typicalHalfwidthCharacterWidth;
  const line = 60, before = "А = 1;", size = Math.floor((contentWidth - 60) / width) - code.length - 1;
  const lines = Array(120).fill("");
  lines[line - 1] = before.padEnd(size) + code;
  editor.setValue(lines.join("\\n"));
  editor.setPosition({lineNumber: line, column: lines[line - 1].length + 1});
  editor.setScrollPosition({scrollLeft: 0, scrollTop: editor.getTopForLineNumber(line + 3) - height});
  editor.focus();
}"""
SETTLED = """host => {
  const editor = monaco.editor.getEditors().find(e => e.getDomNode()?.closest(host));
  const {width, height} = editor.getLayoutInfo(), box = editor.getContainerDomNode();
  return width === box.clientWidth && height === box.clientHeight;
}"""
# Points along the border of the popup that belong to something else, and the borders of the popup and its editor.
COVER = """popup => {
  const box = popup.getBoundingClientRect(), host = corner.getDomNode().getBoundingClientRect(), foreign = [];
  const top = (x, y) => {
    let node = document.elementFromPoint(x, y);
    for (let inner; node?.shadowRoot && (inner = node.shadowRoot.elementFromPoint(x, y)) && inner !== node;) node = inner;
    return node;
  };
  for (const x of [0.02, 0.25, 0.5, 0.75, 0.98]) for (const y of [0.06, 0.5, 0.94]) {
    const node = top(box.left + box.width * x, box.top + box.height * y);
    if (!popup.contains(node)) foreign.push([x, y, node?.id || node?.className || "outside the window"]);
  }
  return {foreign, right: box.right - host.right, bottom: box.bottom - host.bottom};
}"""


class EditorPopups(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, "CommonModules/ОбщегоНазначения/Ext/Module.bsl",
              "".join(f"Функция {LONG}{n}() Экспорт\nКонецФункции\n" for n in range(12)))

    def whole(self, page, selector, *beyond):
        """The popup is on top of everything at each point and goes beyond these edges of the editor."""
        popup = page.locator(selector).first
        expect(popup).to_be_visible()
        for _ in range(300):
            state = popup.evaluate(COVER)
            if not state["foreign"] and all(state[edge] > 0 for edge in beyond):
                return
            page.wait_for_timeout(50)
        self.fail(f"{selector}: {state}")

    def corner(self, page, host, code=LONG):
        # An opened panel resizes the editor in the next frame, and the corner would be somewhere else.
        page.wait_for_function(SETTLED, arg=host)
        page.evaluate(CORNER, [host, code])
        if host == "#moduleResult":
            # A new comparison scrolls the columns and would close the popup.
            expect(page.locator("#moduleCounter")).to_contain_text("из")

    def popups(self, page, host):
        self.corner(page, host)
        page.evaluate("corner.trigger('test', 'editor.action.showHover', {focus: 'noAutoFocus'})")
        self.whole(page, f"{host} .monaco-hover:visible", "right")

        self.corner(page, host)
        page.keyboard.type("(")
        self.whole(page, f"{host} .parameter-hints-widget.visible", "right")

        self.corner(page, host)
        page.evaluate("corner.trigger('test', 'editor.action.showContextMenu', {})")
        self.whole(page, ".monaco-menu")
        page.keyboard.press("Escape")
        expect(page.locator(".monaco-menu")).to_have_count(0)

    def simultaneous(self, page, host, resize=False):
        hint = page.locator(f"{host} .parameter-hints-widget.visible")
        suggestions = page.locator(f"{host} .suggest-widget.visible")
        page.keyboard.type("(")
        expect(hint).to_be_visible()
        page.keyboard.press("Control+Space")
        expect(suggestions).to_be_visible()
        page.wait_for_function("""host => {
          const rect = selector => document.querySelector(host + " ." + selector + ".visible")?.getBoundingClientRect();
          const h = rect("parameter-hints-widget"), s = rect("suggest-widget");
          return h?.height > 40 && s?.height > 40 && h.left >= 0 && h.right <= innerWidth &&
            h.top >= 0 && h.bottom <= innerHeight &&
            (h.right < s.left || s.right < h.left || h.bottom < s.top || s.bottom < h.top);
        }""", arg=host, timeout=3000)
        self.whole(page, f"{host} .parameter-hints-widget.visible")
        self.whole(page, f"{host} .suggest-widget.visible")
        if resize:
            page.set_viewport_size(dict(width=800, height=540))
            page.wait_for_function("""() => {
              const h = document.querySelector("#editor .parameter-hints-widget.visible");
              return h.scrollHeight > h.clientHeight && h.getBoundingClientRect().bottom <
                document.querySelector("#editor .suggest-widget.visible").getBoundingClientRect().top;
            }""", timeout=3000)
            hint.hover()
            page.mouse.wheel(0, 200)
            page.wait_for_function("() => document.querySelector('#editor .parameter-hints-widget').scrollTop > 0",
                                   timeout=3000)
            page.set_viewport_size(dict(width=1440, height=800))
            page.wait_for_function("""() => {
              const h = document.querySelector("#editor .parameter-hints-widget.visible");
              return h.clientHeight > 200 && h.getBoundingClientRect().left >
                document.querySelector("#editor .suggest-widget.visible").getBoundingClientRect().right;
            }""", timeout=3000)
        page.keyboard.press("Escape")
        expect(suggestions).to_have_count(0)
        expect(hint).to_be_visible()
        expect(hint).to_have_css("translate", "none")
        page.keyboard.press("Escape")

    def test_signature_with_completion(self):
        with self.session(1440) as page:
            open_module(page, OBJECT_MODULE)
            page.evaluate(PROVIDERS, LONG)
            for width, height in ((1440, 800), (990, 720), (800, 540)):
                page.set_viewport_size(dict(width=width, height=height))
                page.wait_for_function(SETTLED, arg="#editor")
                page.evaluate("""() => {
                  window.corner = editor;
                  editor.setValue("Сообщить");
                  editor.setPosition({lineNumber: 1, column: 9});
                  editor.focus();
                }""")
                self.simultaneous(page, "#editor", resize=width == 1440)
            page.set_viewport_size(dict(width=1200, height=800))
            self.corner(page, "#editor", "Сообщить")
            self.simultaneous(page, "#editor")

    def test_main_editor(self):
        for dark in (False, True):
            with self.subTest(dark=dark), self.session(1200) as page:
                open_module(page, OBJECT_MODULE)
                if dark:
                    page.emulate_media(color_scheme="dark")
                if page.locator("#problems").is_hidden():  # The second session keeps the panel open.
                    page.click("#toggleProblems")
                expect(page.locator("#problems")).to_be_visible()
                expect(page.locator("#inspector")).to_be_visible()
                page.evaluate(PROVIDERS, LONG)

                self.corner(page, "#editor", "ОбщегоНазначения")
                page.keyboard.type(".")
                rows = page.locator("#editor .suggest-widget.visible .monaco-list-row")
                expect(rows.filter(has_text=LONG).first).to_be_visible()
                self.whole(page, "#editor .suggest-widget.visible", "right", "bottom")
                self.popups(page, "#editor")

    def test_merge_result(self):
        with self.session() as page:
            open_module(page, OBJECT_MODULE)
            page.evaluate(PROVIDERS, LONG)
            page.evaluate("""() => window.openModuleMerge({pair: {left: "А = 1;", right: "А = 2;"}, source: "Источник",
                row: {path: ["Модуль"], kind: "change"}, mode: "manual", accept() {}})""")
            expect(page.locator("#moduleMerge .monaco-editor")).to_have_count(3)
            expect(page.locator("#moduleCounter")).to_contain_text("из")
            self.corner(page, "#moduleResult", "Справ")
            page.evaluate("corner.trigger('test', 'editor.action.triggerSuggest', {})")
            self.whole(page, "#moduleResult .suggest-widget.visible", "right")
            self.popups(page, "#moduleResult")
            self.corner(page, "#moduleResult", "Сообщить")
            self.simultaneous(page, "#moduleResult")


if __name__ == "__main__":
    unittest.main()
