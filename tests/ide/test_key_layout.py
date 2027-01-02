"""The keys of the native windows: WebKitGTK reports a key by the character of the active layout,
neither WebKitGTK nor the WKWebView of the Rust window undoes the typing of a text field, and the
window of a detached panel has no menu of the application.

Chromium does all that itself, so the tests send events with the key codes that WebKitGTK gives and
put the page into the Linux or the Mac window as the shell does.
"""

import sys
import unittest

from test_module_panel import Browser, COMMON, DOCUMENT, descriptor, expect, open_module, write
from test_copy_attributes import BRIDGE, edit
from test_sheet_borders import SAMPLES, open_sheet, select, write_sheet

GTK = """() => {
    Object.defineProperty(window, "btDesktop", {value: {clipboardKeys: [],
        linuxEditorClipboard(key) { this.clipboardKeys.push(key); }}});
    Object.defineProperty(navigator, "platform", {get: () => "Linux x86_64"});
}"""
MAC = """() => {
    Object.defineProperty(window, "btDesktop", {value: {calls: [],
        menuKey(id, letter) { this.calls.push(id + ":" + letter); }}});
    Object.defineProperty(navigator, "platform", {get: () => "MacIntel"});
}"""
# WebKitGTK has no key code for a Cyrillic letter.
FIRE = """([code, key, keyCode, init]) => {
    const event = new KeyboardEvent("keydown", {code, key, ctrlKey: true, bubbles: true, cancelable: true, ...init});
    for (const name of ["keyCode", "which"]) Object.defineProperty(event, name, {configurable: true, value: keyCode});
    const allowed = document.activeElement.dispatchEvent(event);
    return [event.keyCode, event.which, allowed];
}"""
# The shortcut of a Mac is Cmd, not Ctrl.
META = """([code, key, init]) => {
    const event = new KeyboardEvent("keydown", {code, key, metaKey: true, bubbles: true, cancelable: true, ...init});
    return document.activeElement.dispatchEvent(event);
}"""
# A key of the window, on the body or on an element: returns whether the page prevented it.
PRESS = """([code, key, init, target]) => {
    const event = new KeyboardEvent("keydown", {code, key, bubbles: true, cancelable: true, ...init});
    (target && document.querySelector(target) || document.body).dispatchEvent(event);
    return event.defaultPrevented;
}"""
SELECT = """() => {
    const range = document.createRange();
    range.selectNode(document.body);
    getSelection().removeAllRanges();
    getSelection().addRange(range);
}"""
# The keys of the system menu that the page of a panel hands to the shell.
KEYS = (("KeyA", "a"), ("KeyC", "c"), ("KeyX", "x"), ("KeyV", "v"),
        ("KeyH", "h"), ("KeyM", "m"), ("KeyQ", "q"))


class KeyLayout(Browser):
    def native(self, page, script):
        """The page in the window of the shell: Linux with WebKitGTK or the Mac with the menu."""
        page.add_init_script(f"({script})()")
        page.reload()
        page.wait_for_selector("#tree .row")

    def window(self, page, gtk=True):
        if gtk:
            self.native(page, GTK)
        open_module(page, COMMON)
        page.evaluate("""() => {
            editor.getModel().setValue("А = 1;");
            editor.setPosition({lineNumber: 1, column: 7});
            editor.focus();
        }""")

    def fire(self, page, code, key, key_code=0, **init):
        return page.evaluate(FIRE, [code, key, key_code, init])

    def text(self, page):
        return page.evaluate("editor.getValue()")

    @unittest.skipIf(sys.platform == "darwin", "Monaco takes Cmd instead of Ctrl there")
    def test_editor_in_the_russian_layout(self):
        with self.session() as page:
            self.window(page)
            # The first key after the start is a sign: no letter has shown the layout yet.
            self.assertEqual(self.fire(page, "Slash", ".", 190), [191, 191, False])
            self.assertEqual(self.text(page), "// А = 1;")
            self.assertEqual(self.fire(page, "KeyZ", "я")[0], 90)
            self.assertEqual(self.text(page), "А = 1;")
            self.fire(page, "KeyY", "н")
            self.assertEqual(self.text(page), "// А = 1;")
            self.fire(page, "KeyF", "а")
            expect(page.locator("#editor .find-widget.visible")).to_be_visible()

    @unittest.skipIf(sys.platform == "darwin", "Monaco takes Cmd instead of Ctrl there")
    def test_russian_ctrl_alt_opens_query_builder(self):
        with self.session() as page:
            self.window(page)
            page.evaluate('editor.getModel().setValue("")')
            self.fire(page, "KeyQ", "й", altKey=True)
            expect(page.locator("#queryDialog")).to_be_visible()

    @unittest.skipIf(sys.platform == "darwin", "Monaco takes Cmd instead of Ctrl there")
    def test_first_sign_with_the_english_interface(self):
        with self.session() as page:
            self.window(page)
            page.evaluate("document.documentElement.lang = 'en'")
            # Other signs say nothing about the layout before the first letter.
            self.assertEqual(self.fire(page, "Minus", "/", 191)[0], 191)
            page.evaluate("editor.getModel().setValue('А = 1;')")
            self.assertEqual(self.fire(page, "Slash", ".", 190), [191, 191, False])
            self.assertEqual(self.text(page), "// А = 1;")
            # A Latin letter has shown the layout: there the sign stays as it is.
            self.fire(page, "KeyQ", "q", 81)
            self.assertEqual(self.fire(page, "Slash", ".", 190)[0], 190)

    def test_keys_that_need_no_help(self):
        with self.session() as page:
            self.window(page)
            for code, key, key_code, init in (
                ("KeyA", "q", 81, {}),  # AZERTY
                ("Digit2", "é", 50, {}),
                ("Slash", "-", 189, {}),  # German, after a Latin letter
                ("KeyZ", "я", 0, {"altKey": True, "ctrlKey": False}),
                ("KeyZ", "я", 0, {"altKey": True, "modifierAltGraph": True}),
                ("KeyE", "€", 0, {"altKey": True}),
                ("KeyZ", "я", 229, {"altKey": True}),
                ("KeyZ", "я", 0, {"altKey": True, "isComposing": True}),
                ("KeyZ", "я", 229, {}),
                ("KeyZ", "я", 0, {"isComposing": True}),
            ):
                with self.subTest(code=code, key=key):
                    self.assertEqual(self.fire(page, code, key, key_code, **init)[0], key_code)
            self.assertEqual(self.text(page), "А = 1;")

    def test_linux_ctrl_alt_letters(self):
        with self.session() as page:
            self.window(page)
            page.locator("#filter").focus()
            for latin, key in zip("MLQFEZ", "ьдйауя", strict=True):
                for shift in (False, True):
                    with self.subTest(key=key, shift=shift):
                        result = self.fire(page, "Key" + latin, key.upper() if shift else key,
                                           altKey=True, shiftKey=shift)
                        self.assertEqual(result, [ord(latin), ord(latin), True])
            page.evaluate("editor.focus()")
            self.fire(page, "KeyV", "м", altKey=True)
            self.assertEqual(page.evaluate("btDesktop.clipboardKeys"), [])

    def test_other_engines_are_left_alone(self):
        with self.session() as page:
            self.window(page, gtk=False)
            self.assertEqual(self.fire(page, "KeyZ", "я")[0], 0)
            page.evaluate('formatEditor.open("")')
            page.locator("#formatText").focus()
            self.assertTrue(self.fire(page, "KeyZ", "z", 90)[2])

    def test_linux_editor_clipboard_uses_physical_keys_for_cyrillic(self):
        with self.session() as page:
            self.window(page)
            for code, cyrillic, latin in (("KeyC", "с", "c"), ("KeyX", "ч", "x"), ("KeyV", "м", "v")):
                self.fire(page, code, latin, ord(latin.upper()))
                self.fire(page, code, cyrillic, shiftKey=True)
                self.assertFalse(self.fire(page, code, cyrillic)[2])
            page.locator("#filter").focus()
            self.fire(page, "KeyV", "м")
            self.assertEqual(page.evaluate("window.btDesktop.clipboardKeys"), ["c", "x", "v"])

    def check_search_escape(self, page, dialog, selector, rows):
        # A synthetic key has no browser default: neither clearing the search nor cancelling the dialog.
        field = page.locator(selector)
        expect(field).to_be_focused()
        expect(field).to_have_value("")
        page.locator(dialog).evaluate("""d => {
            window.cancels = 0;
            d.addEventListener("cancel", e => { if (++cancels === 1) e.preventDefault(); });
        }""")
        self.assertTrue(self.press(page, "Escape", "Escape", selector))
        self.assertEqual(page.evaluate("cancels"), 1)
        expect(page.locator(dialog)).to_be_visible()
        items = page.locator(rows)
        expect(items.first).to_be_attached()
        count = items.count()
        field.fill("zzzNoSuchEntry")
        expect(items).to_have_count(0)
        self.assertTrue(self.press(page, "Escape", "Escape", selector))
        expect(field).to_have_value("")
        expect(items).to_have_count(count)
        expect(field).to_be_focused()
        self.assertEqual(page.evaluate("cancels"), 1)
        self.assertTrue(self.press(page, "Escape", "Escape", selector))
        self.assertEqual(page.evaluate("cancels"), 2)
        expect(page.locator(dialog)).to_be_hidden()

    def test_module_event_search_escape(self):
        with self.session() as page:
            self.native(page, GTK)
            open_module(page)
            page.evaluate('editor.getAction("one-c.module-event").run()')
            self.check_search_escape(page, "#wsDialog", "#moduleEventSearch", "#moduleEventList option")

    def test_criterion_search_escape(self):
        config = self.root / "Configuration.xml"
        write(self.root, config.name, config.read_text("utf-8-sig").replace(
            "</ChildObjects>", "<FilterCriterion>Отбор</FilterCriterion></ChildObjects>"))
        write(self.root, "FilterCriteria/Отбор.xml", descriptor("FilterCriterion", "Отбор", properties=(
            "<Type><v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>50</v8:Length>"
            "<v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers></Type><Content/>")))
        with self.session() as page:
            self.native(page, GTK)
            page.evaluate('async () => { await show(await resolveFileNode("FilterCriteria/Отбор.xml"), "object"); }')
            page.click("#objectPage .criterionChoice")
            self.check_search_escape(page, "#criterionDialog", "#criterionSearch", "#criterionTree input[type=checkbox]")

    def test_search_escape_respects_key_handlers(self):
        with self.session() as page:
            self.native(page, GTK)
            page.evaluate("""() => {
                const dialog = $("criterionDialog");
                dialog.showModal();
                $("criterionSearch").focus();
                document.addEventListener("keydown", e => e.preventDefault(), {once: true});
            }""")
            for init in ({}, {"isComposing": True}, {"repeat": True}):
                self.assertTrue(self.press(page, "Escape", "Escape", "#criterionSearch", **init))
                expect(page.locator("#criterionDialog")).to_be_visible()
            self.assertTrue(self.press(page, "Escape", "Escape", "#criterionSearch"))
            expect(page.locator("#criterionDialog")).to_be_hidden()

    def test_nested_search_escape(self):
        with self.session() as page:
            self.native(page, MAC)
            page.evaluate('queryEditor.openProject(projects.nodes.find(n => n.workspaceId === "main"))')
            expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
            page.fill("#querySearch", DOCUMENT)
            page.locator("#queryCatalog .qsource").dblclick()
            page.locator("#queryFields").get_by_text("Товары", exact=True).dblclick()
            search = "#querySub input[type=search]"
            expect(page.locator(search)).to_be_focused()
            self.assertTrue(self.press(page, "Escape", "Escape", search))
            expect(page.locator("#querySub")).to_be_hidden()
            expect(page.locator("#queryDialog")).to_be_visible()
            self.assertTrue(self.press(page, "Escape", "Escape", "#queryDialog :focus", repeat=True))
            expect(page.locator("#queryDialog")).to_be_visible()
            page.locator("#queryFieldSearch").focus()
            self.assertTrue(self.press(page, "Escape", "Escape", "#queryFieldSearch"))
            expect(page.locator("#queryDialog")).to_be_hidden()

    def test_held_escape_in_field_expression(self):
        for shell in (GTK, None, GTK.replace("Linux x86_64", "Win32")):
            with self.subTest(shell=shell), self.session() as page:
                if shell:
                    self.native(page, shell)
                for control in ("textarea", ".qbar:last-child button"):
                    page.evaluate('queryEditor.openProject(projects.nodes.find(n => n.workspaceId === "main"))')
                    expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
                    page.fill("#querySearch", DOCUMENT)
                    page.locator("#queryCatalog .qsource").dblclick()
                    page.locator("#queryFields").get_by_text("Номер", exact=True).dblclick()
                    draft = page.input_value("#queryText")
                    self.assertIn(".Номер", draft)
                    page.click("#queryEditField")
                    page.locator("#querySub " + control).first.focus()
                    page.keyboard.down("Escape")
                    expect(page.locator("#querySub")).to_be_hidden()
                    page.keyboard.down("Escape")
                    page.keyboard.up("Escape")
                    expect(page.locator("#queryDialog")).to_be_visible()
                    expect(page.locator("#queryText")).to_have_value(draft)
                    page.keyboard.press("Escape")
                    expect(page.locator("#queryDialog")).to_be_hidden()

    def test_held_escape_after_refused_cancel(self):
        with self.session() as page:
            self.native(page, GTK)
            page.evaluate("""() => {
                const dialog = document.createElement("dialog");
                dialog.innerHTML = "<button>Draft</button>";
                document.body.append(dialog);
                window.cancels = 0;
                dialog.oncancel = e => {
                    if (++cancels !== 1) return;
                    e.preventDefault();
                    ask("Discard?", {title: "Draft", yes: "OK"});
                };
                dialog.showModal();
            }""")
            page.click("dialog[open] button")
            page.keyboard.down("Escape")
            question = page.locator("dialog.question")
            expect(question).to_be_visible()
            page.keyboard.down("Escape")
            page.keyboard.up("Escape")
            expect(question).to_be_visible()
            page.keyboard.press("Escape")
            expect(question).to_be_hidden()
            expect(page.locator("dialog[open]")).to_have_count(1)
            self.assertEqual(page.evaluate("cancels"), 1)
            page.keyboard.press("Escape")
            expect(page.locator("dialog[open]")).to_have_count(0)
            self.assertEqual(page.evaluate("cancels"), 2)
            self.assertFalse(self.press(page, "Escape", "Escape", repeat=True))

    def test_search_escape_without_fallback(self):
        with self.session() as page:
            self.window(page)
            page.locator("#filterProps").focus()
            self.assertFalse(self.press(page, "Escape", "Escape", "#filterProps"))
        for script in (None, GTK.replace("Linux x86_64", "Win32")):
            with self.subTest(script=script), self.session() as page:
                if script:
                    self.native(page, script)
                page.evaluate('() => { $("criterionDialog").showModal(); $("criterionSearch").focus(); }')
                self.assertFalse(self.press(page, "Escape", "Escape", "#criterionSearch"))
                expect(page.locator("#criterionDialog")).to_be_visible()

    def test_search_fields_undo_typing(self):
        with self.session() as page:
            self.window(page)
            expect(page.locator("#filterProps")).to_be_visible()
            page.evaluate("""() => {
                window.commands = [];
                document.execCommand = command => { commands.push(command); return true; };
            }""")
            for selector in ("#filter", "#filterProps"):
                for code, key, key_code, init, command in (
                    ("KeyZ", "z", 90, {}, "undo"), ("KeyZ", "я", 0, {}, "undo"),
                    ("KeyZ", "Я", 0, {"shiftKey": True}, "redo"),
                    ("KeyY", "н", 0, {}, "redo"),
                ):
                    with self.subTest(selector=selector, key=key, command=command):
                        page.evaluate("selector => { commands.length = 0; $(selector.slice(1)).focus(); }", selector)
                        self.assertFalse(self.fire(page, code, key, key_code, **init)[2])
                        self.assertEqual(page.evaluate("commands"), [command])

    def test_dialog_field_history(self):
        for selector in ("#queryText", "#querySub textarea", "#formatText"):
            with self.subTest(selector=selector), self.session() as page:
                self.native(page, GTK)
                if selector == "#formatText":
                    page.evaluate('formatEditor.open("")')
                else:
                    page.evaluate('queryEditor.openProject(projects.nodes.find(n => n.workspaceId === "main"))')
                    expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
                    page.click("#queryPreview" if selector == "#queryText" else "#queryNested")
                field = page.locator(selector).first
                field.focus()
                page.keyboard.insert_text("1")
                field.evaluate("f => f.setSelectionRange(0, 0)")
                before = field.input_value()
                page.keyboard.insert_text("zzz")
                self.assertEqual(field.input_value(), "zzz" + before)
                page.evaluate("""() => {
                    window.escapedKeys = [];
                    document.addEventListener("keydown", e => escapedKeys.push(e.code));
                }""")
                for code, key, shift in (("KeyZ", "Я", True), ("KeyY", "н", False)):
                    self.assertFalse(self.fire(page, "KeyZ", "я")[2])
                    self.assertEqual(field.input_value(), before)
                    self.assertFalse(self.fire(page, code, key, shiftKey=shift)[2])
                    self.assertEqual(field.input_value(), "zzz" + before)
                    expect(field).to_be_focused()
                self.assertEqual(page.evaluate("escapedKeys"), [])

    def test_mac_query_field_keys(self):
        with self.session() as page:
            self.native(page, MAC)
            page.evaluate('queryEditor.openProject(projects.nodes.find(n => n.workspaceId === "main"))')
            expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
            page.click("#queryPreview")
            field = page.locator("#queryText")
            field.focus()
            page.keyboard.insert_text("1")
            before = field.input_value()
            self.assertFalse(self.meta(page, "Home", "Home"))
            self.assertEqual(field.evaluate("f => [f.selectionStart, f.selectionEnd]"), [0, 0])
            page.keyboard.insert_text("zzz")
            self.assertEqual(field.input_value(), "zzz" + before)
            self.assertFalse(self.meta(page, "KeyZ", "z"))
            self.assertEqual(field.input_value(), before)
            self.assertFalse(self.meta(page, "KeyZ", "Z", shiftKey=True))
            self.assertEqual(field.input_value(), "zzz" + before)

    def test_field_history_stops_at_the_next_field(self):
        with self.session() as page:
            self.native(page, GTK)
            page.evaluate("""() => {
                const a = document.createElement("textarea"), b = document.createElement("input");
                b.value = "text";
                document.body.append(a, b);
                window.fields = [a, b];
                a.focus();
            }""")
            page.keyboard.insert_text("msg")
            page.evaluate("""() => {
                window.events = [];
                fields[0].oninput = e => events.push(e.inputType);
                fields[1].focus();
                fields[1].setSelectionRange(1, 3, "backward");
            }""")

            def state():
                return page.evaluate("""() => {
                    const [a, b] = fields;
                    return [a.value, b.value, document.activeElement === b,
                            b.selectionStart, b.selectionEnd, b.selectionDirection];
                }""")

            before = state()
            self.assertFalse(self.fire(page, "KeyZ", "я")[2])
            self.assertEqual(state(), before)
            page.keyboard.insert_text("abc")
            self.assertEqual(state()[:2], ["msg", "tabct"])
            page.evaluate("fields[1].setSelectionRange(0, 0)")
            page.keyboard.insert_text("1")
            self.assertEqual(state()[:2], ["msg", "1tabct"])
            self.assertFalse(self.fire(page, "KeyZ", "z")[2])
            self.assertEqual(state()[:3], ["msg", "tabct", True])
            self.assertFalse(self.fire(page, "KeyZ", "z")[2])
            self.assertEqual(state()[:3], ["msg", "text", True])
            before = state()
            for _ in range(2):
                self.assertFalse(self.fire(page, "KeyZ", "z")[2])
                self.assertEqual(state(), before)
            self.assertEqual(page.evaluate("events"), [])
            # Undo in the first field, then try to redo its step in the second one.
            page.evaluate("fields[0].focus()")
            self.assertFalse(self.fire(page, "KeyZ", "z")[2])
            self.assertEqual(state()[:2], ["", "text"])
            self.assertEqual(page.evaluate("events"), ["historyUndo"])
            page.evaluate("fields[1].focus()")
            before = state()
            self.assertFalse(self.fire(page, "KeyY", "y")[2])
            self.assertEqual(state(), before)
            page.evaluate("fields[0].focus()")
            self.assertFalse(self.fire(page, "KeyY", "y")[2])
            self.assertEqual(state()[:2], ["msg", "text"])
            self.assertEqual(page.evaluate("events"), ["historyUndo", "historyRedo"])
            self.assertFalse(self.fire(page, "KeyY", "y")[2])
            self.assertEqual(state()[:3], ["msg", "text", False])
            page.evaluate("fields[1].focus()")
            self.assertFalse(self.fire(page, "KeyY", "y")[2])
            self.assertEqual(state()[:3], ["msg", "tabct", True])
            self.assertFalse(self.fire(page, "KeyY", "y")[2])
            self.assertEqual(state()[:3], ["msg", "1tabct", True])

    def test_script_input_does_not_block_undo(self):
        with self.session() as page:
            self.window(page)
            search, other = page.locator("#filter"), page.locator("#filterProps")
            search.focus()
            page.keyboard.insert_text("abc")
            # A script can notify the filter without adding a step to the browser's history.
            other.evaluate("""el => {
                el.value = "xyz";
                el.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "insertText"}));
            }""")
            self.assertFalse(self.fire(page, "KeyZ", "z")[2])
            self.assertEqual(search.input_value(), "")
            self.assertEqual(other.input_value(), "xyz")

    def test_menu_fallback_respects_field_history(self):
        with self.session() as page:
            # WebView2 handles real keys itself. A synthetic menu key has no default action.
            self.native(page, GTK.replace("Linux x86_64", "Win32"))
            open_module(page, COMMON)
            page.add_script_tag(path=str(BRIDGE.with_name("menu.js")))
            page.evaluate('createApplicationMenu(() => {}, "test")')
            search, other = page.locator("#filter"), page.locator("#filterProps")
            search.focus()
            page.keyboard.insert_text("abc")
            other.focus()
            edit(page, "Undo")
            self.assertEqual(search.input_value(), "abc")
            expect(other).to_be_focused()
            page.evaluate("""() => {
                const box = document.createElement("div");
                box.contentEditable = "true";
                box.textContent = "text";
                document.body.append(box);
                box.focus();
                getSelection().setBaseAndExtent(box.firstChild, 3, box.firstChild, 1);
            }""")
            edit(page, "Undo")
            self.assertEqual(search.input_value(), "abc")
            self.assertEqual(page.evaluate("""() => {
                const s = getSelection();
                return [s.anchorNode.parentNode === document.activeElement, s.anchorOffset, s.focusOffset, s.toString()];
            }"""), [True, 3, 1, "ex"])
            # Monaco's find box uses native text history even though the editor does not.
            page.evaluate('editor.trigger("test", "actions.find", null)')
            find = page.locator("#editor .find-widget.visible :is(input, textarea):focus")
            expect(find).to_be_visible()
            edit(page, "Undo")
            self.assertEqual(search.input_value(), "abc")
            expect(find).to_be_visible()
            search.focus()
            edit(page, "Undo")
            self.assertEqual(search.input_value(), "")
            other.focus()
            edit(page, "Redo")
            self.assertEqual(search.input_value(), "")
            search.focus()
            edit(page, "Redo")
            self.assertEqual(search.input_value(), "abc")

    def test_panel_history_after_redraw(self):
        with self.session() as page:
            self.mac(page)
            panel = self.panel(page)
            panel.locator("#filter").focus()
            panel.keyboard.insert_text("abc")
            panel.evaluate("""() => {
                const input = document.createElement("input");
                input.id = "changing";
                document.body.append(input);
                input.focus();
            }""")
            panel.keyboard.insert_text("xyz")
            panel.evaluate("""() => {
                const old = document.querySelector("#changing"), next = old.cloneNode();
                old.replaceWith(next);
                next.focus();
            }""")
            self.assertFalse(self.meta(panel, "KeyZ", "z"))
            self.assertEqual(panel.locator("#filter").input_value(), "abc")
            expect(panel.locator("#changing")).to_be_focused()
            panel.locator("#filter").focus()
            self.assertFalse(self.meta(panel, "KeyZ", "z"))
            self.assertEqual(panel.locator("#filter").input_value(), "")

    def mac(self, page):
        self.native(page, MAC)
        open_module(page, COMMON)

    def linux(self, page):
        self.native(page, GTK)
        open_module(page, COMMON)

    def meta(self, page, code, key, **init):
        return page.evaluate(META, [code, key, init])

    def press(self, frame, code, key, target=None, **init):
        """A key of the window: returns whether the page prevented it."""
        return frame.evaluate(PRESS, [code, key, init, target])

    def calls(self, page):
        """The letters that the page handed to the shell."""
        calls = page.evaluate("window.btDesktop.calls")
        self.assertTrue(all(call.startswith("navigator:") for call in calls), calls)
        return [call.partition(":")[2] for call in calls]

    def select_all(self, frame):
        frame.evaluate(SELECT)

    def panel(self, page):
        """The navigator in a window of its own, as the shell opens it."""
        with page.expect_popup() as event:
            page.click("#navigator .panelDetach")
        window = event.value
        expect(window.locator("#navigator")).to_be_visible()
        return window

    def test_mac_fields_undo_typing(self):
        with self.session() as page:
            self.mac(page)
            expect(page.locator("#filterProps")).to_be_visible()
            page.evaluate("""() => {
                window.commands = [];
                document.execCommand = command => { commands.push(command); return true; };
            }""")
            # Cmd+Z and Shift+Cmd+Z undo and repeat the typing of a field. There is no Cmd+Y.
            for selector in ("#filter", "#filterProps"):
                for code, key, init, command in (
                    ("KeyZ", "z", {}, "undo"), ("KeyZ", "я", {}, "undo"),
                    ("KeyZ", "Z", {"shiftKey": True}, "redo"),
                ):
                    with self.subTest(selector=selector, key=key, command=command):
                        page.evaluate("selector => { commands.length = 0; $(selector.slice(1)).focus(); }", selector)
                        self.assertFalse(self.meta(page, code, key, **init))
                        self.assertEqual(page.evaluate("commands"), [command])
            # Ctrl is not the shortcut of a Mac, and Cmd+Y is not a repeat: the field is left alone.
            page.evaluate("() => { commands.length = 0; $('filter').focus(); }")
            for code, key, init in (("KeyY", "y", {}), ("KeyZ", "z", {"metaKey": False, "ctrlKey": True})):
                with self.subTest(key=key, init=init):
                    self.assertTrue(self.meta(page, code, key, **init))
                    self.assertEqual(page.evaluate("commands"), [])
            # Monaco keeps its own stack: the page does not undo the editor.
            page.evaluate("() => { commands.length = 0; editor.focus(); }")
            self.meta(page, "KeyZ", "z")
            self.assertEqual(page.evaluate("commands"), [])

    def test_mac_home_and_end_in_fields(self):
        with self.session() as page:
            self.mac(page)
            page.evaluate("""() => {
                const area = document.createElement("textarea");
                area.id = "lines";
                document.body.append(area);
            }""")
            selection = "field => [field.selectionStart, field.selectionEnd, field.selectionDirection]"
            for frame, selector, value in (
                (page, "#wsQuery", "abcdef"), (page, "#lines", "ab\ncd\nef"),
                (self.panel(page), "#filter", "abcdef"),
            ):
                with self.subTest(selector=selector):
                    field = frame.locator(selector)
                    field.evaluate("(field, text) => { field.value = text; field.setSelectionRange(4, 4); }", value)
                    for key, shift, expected in (
                        ("Home", True, [0, 4, "backward"]),
                        ("End", True, [4, len(value), "forward"]),
                        ("Home", True, [0, 4, "backward"]),
                        ("End", False, [len(value), len(value)]),
                        ("Home", False, [0, 0]),
                    ):
                        self.assertTrue(self.press(frame, key, key, selector, metaKey=True, shiftKey=shift))
                        self.assertEqual(field.evaluate(selection)[:len(expected)], expected)
                    self.assertEqual(field.input_value(), value)
            self.assertEqual(self.calls(page), [])

    def test_mac_home_and_end_scroll_the_field(self):
        with self.session() as page:
            self.mac(page)
            # Dispatch to unfocused fields so Chromium cannot reveal the selection for us.
            page.evaluate("""() => {
                for (const tag of ["input", "textarea"]) {
                    const field = document.createElement(tag);
                    field.id = "long-" + tag;
                    field.style.cssText = "position:fixed; top:0; width:120px; height:48px; white-space:pre";
                    if (tag === "textarea") field.wrap = "off";
                    document.body.append(field);
                }
            }""")
            for tag, value in (("input", "x" * 200), ("textarea", "a\n" * 50 + "x" * 200)):
                selector = "#long-" + tag
                field = page.locator(selector)
                right, bottom = field.evaluate("""(f, value) => {
                    f.value = value;
                    f.setSelectionRange(3, 3);
                    f.scrollLeft = f.scrollWidth;
                    f.scrollTop = f.scrollHeight;
                    const limits = [f.scrollLeft, f.scrollTop];
                    f.scrollLeft = f.scrollTop = 0;
                    return limits;
                }""", value)
                self.assertGreater(right, 0)
                if tag == "textarea":
                    self.assertGreater(bottom, 0)
                for shift in (False, True):
                    with self.subTest(tag=tag, shift=shift):
                        for key, left, top in (("End", right, bottom), ("Home", 0, 0)):
                            self.assertTrue(self.press(page, key, key, selector, metaKey=True, shiftKey=shift))
                            self.assertEqual(field.evaluate("f => [f.scrollLeft, f.scrollTop]"), [left, top])
            # The widest line may be above the caret.
            selector = "#long-textarea"
            field = page.locator(selector)
            field.evaluate(r"""f => { f.value += "\nend"; f.scrollLeft = f.scrollWidth; }""")
            self.assertGreater(field.evaluate("f => f.scrollLeft"), 0)
            self.assertTrue(self.press(page, "End", "End", selector, metaKey=True))
            self.assertEqual(field.evaluate("f => f.scrollLeft"), 0)

    def test_mac_home_and_end_leave_other_keys_and_monaco_alone(self):
        with self.session() as page:
            self.mac(page)
            page.evaluate("""() => {
                const box = document.createElement("div");
                box.className = "monaco-editor";
                box.innerHTML = '<textarea id="editorInput"></textarea>';
                document.body.append(box);
            }""")
            for key in ("Home", "End"):
                self.assertFalse(self.press(page, key, key, "#editorInput", metaKey=True))
                self.assertFalse(self.press(page, key, key, "#searchWord", metaKey=True))
                for extra in ({"metaKey": False}, {"ctrlKey": True}, {"altKey": True}, {"isComposing": True}):
                    self.assertFalse(self.press(page, key, key, "#filter", **({"metaKey": True} | extra)))

    def test_panel_menu_keys(self):
        """The window of a detached panel has no menu of its own: its keys go to the shell."""
        with self.session() as page:
            self.mac(page)
            window = self.panel(page)
            # A copy of the selected text is not the copy of nothing.
            self.select_all(window)
            for code, key in KEYS:
                with self.subTest(key=key):
                    self.assertTrue(self.press(window, code, key, metaKey=True))
            self.assertEqual(self.calls(page), [letter for _, letter in KEYS])
            # A key without a letter is not a key of the menu, and a held key hides the window once.
            self.assertFalse(self.press(window, "End", "End", metaKey=True))
            self.assertTrue(self.press(window, "KeyH", "h", metaKey=True, repeat=True))
            self.assertEqual(len(self.calls(page)), len(KEYS))
            # The Russian layout gives another letter for the same key.
            self.assertTrue(self.press(window, "KeyC", "с", metaKey=True))
            self.assertEqual(self.calls(page)[-1], "c")

    def test_panel_menu_keys_the_page_took(self):
        with self.session() as page:
            self.mac(page)
            window = self.panel(page)
            self.select_all(window)
            # The page prevented the key: the shell must not run the item.
            window.evaluate("""() => document.addEventListener("keydown",
                event => event.preventDefault(), {capture: true, once: true})""")
            self.assertTrue(self.press(window, "KeyC", "c", metaKey=True))
            # The page stopped the event: it never reaches the last listener of the bubbling phase.
            window.evaluate("""() => document.addEventListener("keydown",
                event => event.stopPropagation(), {capture: true, once: true})""")
            self.assertFalse(self.press(window, "KeyC", "c", metaKey=True))
            # Shift, Alt and Ctrl are not the keys of the menu.
            for init in ({"metaKey": True, "shiftKey": True}, {"metaKey": True, "altKey": True},
                         {"ctrlKey": True}):
                with self.subTest(init=init):
                    self.press(window, "KeyC", "c", **init)
            self.assertEqual(self.calls(page), [])

    def test_main_window_keeps_its_menu(self):
        """The main window has the menu of the application: the page does not hand keys to it."""
        with self.session() as page:
            self.mac(page)
            self.select_all(page)
            for code, key in KEYS:
                with self.subTest(key=key):
                    self.press(page, code, key, metaKey=True)
            self.assertEqual(self.calls(page), [])

    def test_sheet_shift_tab(self):
        write_sheet(self.root, SAMPLES["Новый"])
        with self.session() as page:
            self.native(page, GTK)
            open_sheet(page)
            select(page, 'cell="0:2"')
            for target, address in (("#sheetViewport", "R1C2"), (".mxInput", "R1C1")):
                if target == ".mxInput":
                    page.keyboard.press("F2")
                    page.keyboard.insert_text("abc")
                self.assertFalse(self.press(page, "Tab", "Unidentified", target, shiftKey=True, altKey=True))
                expect(page.locator(target)).to_be_focused()
                self.assertTrue(self.press(page, "Tab", "Unidentified", target, shiftKey=True))
                expect(page.locator("#sheetAddress")).to_have_text(address)
            expect(page.locator('[data-cell="0:1"]')).to_have_text("abc")

    def test_sheet_field_history(self):
        write_sheet(self.root, SAMPLES["Новый"])
        with self.session() as page:
            self.native(page, GTK)
            open_sheet(page)
            page.add_script_tag(path=str(BRIDGE.with_name("menu.js")))
            page.evaluate('createApplicationMenu(() => {}, "test")')
            select(page, 'cell="0:0"')
            inline = page.locator(".mxInput")
            page.keyboard.press("F2")
            page.keyboard.insert_text("old")
            inline.press("Enter")
            for start, finish in (("F2", "Enter"), ("a", "Tab")):
                page.keyboard.press(start)
                if start == "F2":
                    page.keyboard.insert_text("a")
                for redo in ("Control+Shift+z", "Control+y"):
                    page.keyboard.press("Control+z")
                    expect(inline).to_be_focused()
                    expect(inline).to_have_value("old")
                    page.keyboard.press(redo)
                    expect(inline).to_have_value("a")
                edit(page, "Undo")
                expect(inline).to_be_focused()
                expect(inline).to_have_value("old")
                edit(page, "Redo")
                expect(inline).to_have_value("a")
                inline.press("End")
                page.keyboard.insert_text("bc")
                inline.press(finish)
                expect(page.locator('[data-cell="0:0"]')).to_have_text("abc")
                page.keyboard.press("Control+z")
                expect(page.locator('[data-cell="0:0"]')).to_have_text("old")

    def test_sheet_clipboard_keys(self):
        write_sheet(self.root, SAMPLES["Плотный"])
        for shell, keys in ((GTK, {"ctrlKey": True}), (MAC, {"metaKey": True})):
            with self.subTest(keys=keys), self.session() as page:
                self.native(page, shell)
                open_sheet(page)
                select(page, 'cell="0:0"', 'cell="1:0"')
                expect(page.locator("#sheetViewport")).to_be_focused()
                self.assertTrue(page.evaluate("getSelection().isCollapsed"))

                # WebKit asks whether the command is enabled before sending the clipboard event.
                def enabled(command):
                    return page.evaluate("""command => !document.activeElement.dispatchEvent(
                        new Event("before" + command, {bubbles: true, cancelable: true}))""", command)

                def transfer(command):
                    return page.evaluate("""command => {
                        if (command === "copy") window.clip = new DataTransfer();
                        return !document.activeElement.dispatchEvent(new ClipboardEvent(command,
                            {clipboardData: window.clip, bubbles: true, cancelable: true}));
                    }""", command)

                self.assertFalse(self.press(page, "KeyC", "c", "#sheetViewport", **keys))
                if shell == GTK:
                    self.assertFalse(self.press(page, "Insert", "Insert", "#sheetViewport", ctrlKey=True))
                self.assertTrue(enabled("copy"))
                self.assertTrue(transfer("copy"))
                self.assertEqual(page.evaluate("clip.getData('text/plain')"), "Строка 1\nСтрока 2")
                self.assertTrue(page.evaluate("clip.getData('application/x-bettertools-sheet-tsv')"))
                select(page, 'cell="0:4"')
                self.assertFalse(self.press(page, "KeyV", "v", "#sheetViewport", **keys))
                self.assertTrue(enabled("paste"))
                self.assertTrue(transfer("paste"))
                # This is an internal copy. The first cell in Плотный has a thin red border.
                edges = {side + "Border": "thin" for side in ("left", "right", "top", "bottom")}
                self.assertEqual(page.evaluate("active.changes"), {
                    "0:4": dict(value="Строка 1", borders=edges, borderColor="#FF0000"),
                    "1:4": dict(value="Строка 2"),
                })
                expect(page.locator('[data-cell="0:4"]')).to_have_css("border-left-color", "rgb(255, 0, 0)")
                self.assertFalse(self.press(page, "KeyX", "x", "#sheetViewport", **keys))
                self.assertTrue(enabled("cut"))
                self.assertTrue(transfer("cut"))
                self.assertEqual(page.evaluate("clip.getData('text/plain')"), "Строка 1")
                self.assertTrue(self.press(page, "KeyZ", "z", "#sheetViewport", **keys))
                self.assertTrue(self.press(page, "KeyZ", "z", "#sheetViewport", **keys))
                self.assertEqual(page.evaluate("active.changes"), {})
                # Both web views can deliver a native Paste, including custom clipboard types.
                page.add_script_tag(path=str(BRIDGE.with_name("menu.js")))
                page.evaluate("""() => {
                    window.commands = [];
                    createApplicationMenu(command => commands.push(command), "test");
                }""")
                select(page, 'cell="0:4"')
                edit(page, "Paste")
                if shell == GTK:
                    # GTK needs the native editing command for a non-Latin layout as well.
                    for code, key in (("KeyC", "с"), ("KeyV", "м"), ("KeyX", "ч")):
                        self.assertFalse(self.fire(page, code, key)[2])
                    self.assertEqual(page.evaluate("btDesktop.clipboardKeys"), ["v", "c", "v", "x"])
                else:
                    self.assertEqual(page.evaluate("commands"), ["paste"])
                page.locator("#sheetValue").focus()
                self.assertFalse(enabled("copy"))
                self.assertFalse(enabled("paste"))

    def test_empty_copy_keeps_the_clipboard(self):
        """A copy or a cut of nothing would wipe the clipboard: the page stops it, and only it."""
        for mac in (True, False):
            with self.subTest(mac=mac):
                with self.session() as page:
                    if mac:
                        self.mac(page)
                    else:
                        self.linux(page)
                    keys = {"metaKey": True} if mac else {"ctrlKey": True}
                    self.assertTrue(self.press(page, "KeyC", "c", **keys))
                    self.assertTrue(self.press(page, "KeyX", "x", **keys))
                    # A field keeps its own copy of nothing, and so does a selected text.
                    self.assertFalse(self.press(page, "KeyC", "c", "#filter", **keys))
                    self.assertFalse(self.press(page, "KeyX", "x", "#filterProps", **keys))
                    # A checkbox, a radio button and a list have no text.
                    page.evaluate("""() => document.body.insertAdjacentHTML("beforeend",
                        `<input id="keyCheck" type="checkbox"><input id="keyRadio" type="radio">
                         <select id="keyList"><option>One</option></select>`)""")
                    for control in ("#keyCheck", "#keyRadio", "#keyList"):
                        self.assertTrue(self.press(page, "KeyC", "c", control, **keys), control)
                        self.assertTrue(self.press(page, "KeyX", "x", control, **keys), control)
                    self.select_all(page)
                    self.assertFalse(self.press(page, "KeyC", "c", **keys))
                    self.assertFalse(self.press(page, "KeyX", "x", **keys))

    def test_linux_insert_and_delete_clipboard_keys(self):
        with self.session() as page:
            self.native(page, GTK)

            def check(button, field, text):
                for key, modifiers in (("Insert", {"ctrlKey": True}), ("Delete", {"shiftKey": True})):
                    with self.subTest(button=button, key=key):
                        page.locator(button).focus()
                        page.evaluate("getSelection().removeAllRanges()")
                        self.assertTrue(self.press(page, key, key, button, **modifiers))
                        self.assertFalse(self.press(page, "Insert", "Insert", button, shiftKey=True))
                        self.assertFalse(self.press(page, key, key, button, ctrlKey=True, shiftKey=True))
                        page.locator(text).first.evaluate("s => getSelection().selectAllChildren(s)")
                        self.assertFalse(page.evaluate("getSelection().isCollapsed"))
                        self.assertFalse(self.press(page, key, key, button, **modifiers))
                        page.evaluate("getSelection().removeAllRanges()")
                        page.locator(field).focus()
                        self.assertFalse(self.press(page, key, key, field, **modifiers))

            check("#reload", "#filter", "#tree .row")
            page.evaluate('queryEditor.openProject(projects.nodes.find(n => n.workspaceId === "main"))')
            expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
            check("#queryHelp", "#querySearch", "#queryHeading")

    def check_dialog_copy(self, page, dialog, button, keys, field=None):
        expect(page.locator(dialog)).to_be_visible()
        for key in ("c", "с"):
            with self.subTest(dialog=dialog, button=button, key=key):
                page.locator(button).focus()
                page.evaluate("getSelection().removeAllRanges()")
                self.assertTrue(self.press(page, "KeyC", key, button, **keys))
                self.assertTrue(self.press(page, "KeyC", key, dialog, **keys))
                self.assertTrue(self.press(page, "KeyX", "x" if key == "c" else "ч", button, **keys))
                page.locator(dialog + " strong").first.evaluate("s => getSelection().selectAllChildren(s)")
                self.assertFalse(self.press(page, "KeyC", key, button, **keys))
                page.evaluate("getSelection().removeAllRanges()")
                if field:
                    page.locator(field).first.focus()
                    self.assertFalse(self.press(page, "KeyC", key, field, **keys))

    def test_builder_copy(self):
        for platform, keys in ((GTK, {"ctrlKey": True}), (MAC, {"metaKey": True})):
            with self.subTest(keys=keys), self.session() as page:
                self.native(page, platform)
                page.evaluate('queryEditor.openProject(projects.nodes.find(n => n.workspaceId === "main"))')
                expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
                self.check_dialog_copy(page, "#queryDialog", "#queryHelp", keys, "#querySearch")
                page.fill("#querySearch", DOCUMENT)
                self.check_dialog_copy(page, "#queryDialog", "#queryCatalog .qsource", keys)
                page.click("#queryNested")
                self.check_dialog_copy(page, "#querySub", "#querySub .qbar:last-child button:last-child",
                                       keys, "#querySub textarea")
                page.evaluate('$("querySub").close()')
                page.click("#queryHelp")
                self.check_dialog_copy(page, "#querySub", "#querySub button", keys)
                page.click("#querySub button")
                page.click("#queryPreview")
                page.fill("#queryText", "ВЫБРАТЬ 1")
                page.click("#queryScheme")
                self.check_dialog_copy(page, "#querySchemeDialog", "#querySchemeClose", keys)
                page.click("#querySchemeClose")
                page.evaluate('$("queryDialog").close()')
                page.evaluate('formatEditor.open("")')
                self.check_dialog_copy(page, "#formatDialog", "#formatHelp", keys, "#formatText")
                page.click("#formatHelp")
                self.check_dialog_copy(page, "#formatHelpDialog", "#formatHelpDialog button", keys)

    def test_question_and_progress_copy(self):
        with self.session() as page:
            self.native(page, GTK)
            page.evaluate('() => { ask("Continue?", {title: "Question", yes: "OK"}); }')
            self.check_dialog_copy(page, "dialog.question", "dialog.question .yes", {"ctrlKey": True})
            page.click("dialog.question .yes")
            # With no previous replacement the progress dialog lives only during this call.
            prevented = page.evaluate("""async () => {
                const results = [];
                document.addEventListener("focusin", e => {
                    if (!e.target.closest("#replaceProgress")) return;
                    getSelection().removeAllRanges();
                    for (const key of ["c", "с"]) {
                        const init = {key, code: "KeyC", ctrlKey: true, bubbles: true, cancelable: true};
                        results.push(!e.target.dispatchEvent(new KeyboardEvent("keydown", init)));
                    }
                });
                await $("replaceUndo").onclick();
                return results;
            }""")
            self.assertEqual(prevented, [True, True])

    def test_dialog_copy_respects_page_handler(self):
        with self.session() as page:
            self.native(page, GTK)
            page.evaluate("""() => {
                $("criterionDialog").showModal();
                getSelection().removeAllRanges();
                document.addEventListener("keydown", e => {
                    window.copyTaken = !e.defaultPrevented;
                    e.preventDefault();
                }, {once: true});
            }""")
            self.assertTrue(self.press(page, "KeyC", "c", "#criterionDialog", ctrlKey=True))
            self.assertTrue(page.evaluate("window.copyTaken"))
            self.assertTrue(self.press(page, "KeyC", "c", "#criterionDialog", ctrlKey=True))

    def test_selected_text_of_a_frame_is_copied(self):
        """The preview of a form passes on the keys of its frame: the selection there counts."""
        with self.session() as page:
            self.mac(page)
            page.evaluate("""() => {
                const frame = document.createElement("iframe");
                frame.id = "keyFrame";
                document.body.append(frame);
                frame.contentDocument.body.append("text");
                frame.focus();
            }""")
            self.assertTrue(self.press(page, "KeyC", "c", metaKey=True))
            page.evaluate("""() => {
                const { contentDocument: doc, contentWindow: win } = document.getElementById("keyFrame");
                win.getSelection().selectAllChildren(doc.body);
            }""")
            self.assertFalse(self.press(page, "KeyC", "c", metaKey=True))

    def test_panel_empty_copy(self):
        """A panel keeps the clipboard as the main window does."""
        with self.session() as page:
            self.mac(page)
            window = self.panel(page)
            self.assertTrue(self.press(window, "KeyC", "c", metaKey=True))
            self.assertTrue(self.press(window, "KeyX", "x", metaKey=True))
            self.assertEqual(self.calls(page), [])

    def test_search_does_not_undo_the_document(self):
        with self.session() as page:
            page.evaluate("path => openReference(path)", f"Documents/{DOCUMENT}.xml")
            page.wait_for_function("active?.mode === 'object' && active.ready")
            for selector in ("#filter", "#filterProps"):
                with self.subTest(selector=selector):
                    taken = page.evaluate("""selector => {
                        const target = document.querySelector(selector);
                        let event;
                        target.addEventListener("keydown", e => { event = e; }, {once: true});
                        target.dispatchEvent(new KeyboardEvent("keydown", {code: "KeyZ", key: "z", ctrlKey: true}));
                        return !!visualShortcut(active, event);
                    }""", selector)
                    self.assertFalse(taken)


if __name__ == "__main__":
    unittest.main()
