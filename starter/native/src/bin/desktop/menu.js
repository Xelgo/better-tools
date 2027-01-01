// The Rust shell supplies the application menu to the top-level IDE only.
function createApplicationMenu(notify, version) {
  const byId = id => document.getElementById(id);
  const text = (ru, en) => document.documentElement.lang.startsWith("en") ? en : ru;
  // AppKit runs the editing commands of the native menu itself and shows no "Paste" bubble.
  const mac = /Mac/.test(navigator.platform);
  const bar = document.createElement("nav");
  bar.id = "btMenuBar";
  bar.setAttribute("role", "menubar");
  bar.setAttribute("aria-label", text("Главное меню", "Main menu"));
  const css = document.createElement("style");
  css.textContent = `
    #btMenuBar { display:flex; flex:none; align-items:center; gap:1px; padding:2px 6px;
      background:var(--bg); border-bottom:1px solid var(--line); user-select:none }
    #btMenuBar > button, .btMenu button { color:var(--fg); background:transparent; border:0;
      font:inherit; font-size:var(--control); border-radius:4px; padding:4px 9px; cursor:default }
    #btMenuBar > button:hover, .btMenu button:enabled:hover, .btMenu button:focus-visible { background:var(--hover) }
    #btMenuBar > button[aria-expanded=true] { color:var(--accent); background:var(--active) }
    .btMenu { position:fixed; inset:auto; margin:0; padding:4px; color:var(--fg);
      background:var(--bg); border:1px solid var(--line); border-radius:6px; min-width:216px;
      box-shadow:0 5px 16px #0002; max-height:calc(100vh - 48px); overflow:auto }
    .btMenu button { display:flex; justify-content:space-between; align-items:center; gap:24px;
      text-align:left; width:100%; padding:6px 10px }
    .btMenu small { color:var(--muted); font-size:var(--caption) }
    .btMenu hr { border:0; border-top:1px solid var(--line); margin:4px 6px }
  `;
  document.head.append(css);
  document.querySelector("body > header").before(bar);
  let previous, frameField, openMenu;
  // Clicks and Escape in the form preview do not reach the popover's document.
  window.oneCCloseMenu = () => openMenu?.hidePopover();
  const menus = new Map();
  function register(button, menu) {
    menus.set(button, menu);
    button.setAttribute("role", "menuitem");
    button.setAttribute("aria-haspopup", "menu");
    button.setAttribute("aria-expanded", "false");
    button.onmousedown = e => e.preventDefault();
    button.onpointerenter = e => {
      if (e.pointerType === "mouse" && openMenu && openMenu !== menu) button.click();
    };
    menu.addEventListener("beforetoggle", event => {
      const opening = event.newState === "open";
      if (opening) {
        if (!openMenu && !bar.contains(document.activeElement)) {
          previous = document.activeElement;
          const inner = previous?.contentDocument?.activeElement;
          frameField = inner?.matches("input, textarea") && !inner.readOnly ? inner : null;
        }
        openMenu = menu;
      } else if (openMenu === menu) openMenu = null;
      button.setAttribute("aria-expanded", String(opening));
    });
    bar.append(button);
  }
  function group(name, title, items) {
    const button = document.createElement("button");
    button.id = "btMenu" + name;
    button.textContent = title;
    const menu = document.createElement("div");
    menu.id = button.id + "Items";
    menu.className = "btMenu";
    menu.popover = "auto";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-labelledby", button.id);
    button.setAttribute("popovertarget", menu.id);
    const refresh = [];
    for (const item of items) {
      if (!item) { menu.append(document.createElement("hr")); continue; }
      const [id, label, action, hint, disabled] = item;
      const cmd = document.createElement("button");
      cmd.id = "bt" + id;
      cmd.setAttribute("role", "menuitem");
      cmd.textContent = label;
      if (["Cut", "Copy", "Paste", "Undo", "Redo"].includes(id)) cmd.onmousedown = e => e.preventDefault();
      const key = document.createElement("small");
      cmd.append(key);
      refresh.push(() => {
        cmd.disabled = !!disabled?.();
        key.textContent = typeof hint === "function" ? hint() : hint || "";
      });
      cmd.onclick = () => {
        menu.hidePopover();
        // Focusing the iframe itself can send the history key to its body instead of the query.
        if (frameField && (id === "Undo" || id === "Redo")) {
          if (!frameField.isConnected || frameField.ownerDocument !== previous.contentDocument) return;
          frameField.focus({ preventScroll: true });
          if (document.activeElement !== previous || previous.contentDocument?.activeElement !== frameField) return;
        } else previous?.focus({ preventScroll: true });
        action();
      };
      menu.append(cmd);
    }
    document.body.append(menu);
    menu.onbeforetoggle = event => {
      if (event.newState !== "open") return;
      const r = button.getBoundingClientRect();
      menu.style.left = Math.max(0, Math.min(r.left, innerWidth - 280)) + "px";
      menu.style.top = r.bottom + "px";
      refresh.forEach(update => update());
    };
    register(button, menu);
  }

  const click = id => () => byId(id).click();
  const zoom = delta => () => notify("zoom", delta);
  function clipboard(target, op) {
    const doc = target.contentDocument || document;
    const focus = doc.activeElement || target;
    if (focus.closest(".monaco-editor")) return false;
    if (target.id === "sheetViewport" && op !== "paste") {
      // The grid owns Copy without selected text. Cut has no action on cells.
      if (op === "copy") doc.execCommand(op);
      return true;
    }
    const field = focus.closest("input,textarea,select,[contenteditable]");
    // Read-only preview fields represent form items unless we are copying selected text.
    const previewItem = target.matches("#preview iframe") && field?.readOnly &&
      (op === "paste" || field.selectionStart === field.selectionEnd);
    if (op !== "cut" && (!field || previewItem) && target.closest("#tree,#outline,#preview")) {
      // The preview forwards its keys to the page in the same way. A handled key cancels the text command.
      // A menu command has no typed letter for keyLayout to learn from.
      const event = new KeyboardEvent("keydown", {
        code: op === "copy" ? "KeyC" : "KeyV", ctrlKey: !mac, metaKey: mac, bubbles: true, cancelable: true,
      });
      if (!target.dispatchEvent(event) || op === "paste") return true;
    }
    if (op === "paste") return false;
    // WebKitGTK replaces the clipboard even when there is no text to copy.
    let selected;
    if (field?.matches("input,textarea")) {
      // Number and email fields can hold selected text without exposing its range.
      selected = field.selectionStart == null ? ["number", "email"].includes(field.type) :
        field.selectionStart !== field.selectionEnd;
    } else {
      const text = doc.getSelection()?.toString();
      selected = !field && target.closest("#preview") ? text?.trim() : text;
    }
    if (selected) doc.execCommand(op);
    return true;
  }
  function historyCommand(target, op) {
    if (target.closest(".monaco-editor")) {
      if (editor?.hasTextFocus()) editor.trigger("menu", op, null);
      else window.keyLayout.fieldHistory(target, op);
      return;
    }
    // DCS handles keys in its frame. The form preview forwards them to the page.
    const doc = target.contentDocument || document;
    const event = new KeyboardEvent("keydown", {
      code: op === "redo" && !mac ? "KeyY" : "KeyZ", shiftKey: mac && op === "redo",
      ctrlKey: !mac, metaKey: mac, bubbles: true, cancelable: true,
    });
    const focus = doc.activeElement || target;
    if (focus.dispatchEvent(event)) window.keyLayout.fieldHistory(focus, op);
  }
  const edit = op => async () => {
    const target = document.activeElement;
    if (op === "undo" || op === "redo") return historyCommand(target, op);
    if (["cut", "copy", "paste"].includes(op) && clipboard(target, op)) return;
    // WebKit shows its own "Paste" bubble when the page reads the clipboard.
    if (op === "paste" && mac) return notify("paste");
    if (op === "paste") {
      try {
        if (target.id === "sheetViewport") {
          if (/Linux/.test(navigator.platform) && window.btDesktop?.linuxEditorClipboard)
            return window.btDesktop.linuxEditorClipboard("v");
          return await window.sheetEditor.pasteFromClipboard();
        }
        const value = await navigator.clipboard.readText();
        if (document.activeElement !== target) return;
        if (target.closest(".monaco-editor") && editor?.hasTextFocus()) editor.trigger("menu", "paste", { text: value });
        else document.execCommand("insertText", false, value);
      } catch { target.focus(); status(text("Для вставки нажмите Ctrl+V", "Press Ctrl+V to paste")); }
    } else document.execCommand(op);
  };

  group("File", text("Файл", "File"), [
    ["Save", text("Сохранить", "Save"), click("save"), () => ideSettings.hint("save"), () => byId("save").disabled],
    ["Settings", text("Настройки IDE…", "IDE settings…"), click("ideSettings")],
    null, ["Close", text("Закрыть окно", "Close window"), () => notify("requestClose")],
  ]);
  group("Edit", text("Правка", "Edit"), [
    ["Undo", text("Отменить", "Undo"), edit("undo")],
    ["Redo", text("Повторить", "Redo"), edit("redo")], null,
    ["Cut", text("Вырезать", "Cut"), edit("cut")], ["Copy", text("Копировать", "Copy"), edit("copy")],
    ["Paste", text("Вставить", "Paste"), edit("paste")], ["All", text("Выделить всё", "Select all"), edit("selectAll")],
  ]);
  group("View", text("Вид", "View"), [
    ["ZoomIn", text("Увеличить масштаб", "Zoom in"), zoom(1)],
    ["ZoomOut", text("Уменьшить масштаб", "Zoom out"), zoom(-1)],
    ["ZoomReset", text("Фактический размер", "Actual size"), zoom(0)],
    null, ["Fullscreen", text("На весь экран", "Full screen"), () => notify("fullscreen")],
    ["Theme", text("Сменить тему", "Switch theme"), click("theme")],
    ["Interface", text("Настройки интерфейса…", "Interface settings…"), () => ideSettings.open("interface")],
  ]);
  register(byId("dbgMenuButton"), byId("dbgMenu"));
  group("Window", text("Окно", "Window"), [
    ["Panels", text("Показать панель…", "Show panel…"), click("panelChoiceButton")],
    ["Layout", text("Раскладки панелей…", "Panel layouts…"), click("layoutButton")],
    ["Toolbar", text("Кнопки панели…", "Toolbar buttons…"), () => window.oneCToolbar.open()],
    null, ["Minimize", text("Свернуть", "Minimize"), () => notify("minimize")],
    ["Maximize", text("Развернуть", "Maximize"), () => notify("maximize")],
  ]);
  group("Help", text("Справка", "Help"), [
    ["Syntax", text("Синтакс-помощник", "Syntax assistant"), click("syntaxButton")],
    ["About", text("О программе", "About"), () => mac ? notify("about")
      : window.alert("Better Tools IDE " + version + "\nRust · WebView")],
  ]);

  window.addEventListener("keydown", event => {
    if (event.defaultPrevented || document.querySelector("dialog[open]")) return;
    const buttons = [...menus.keys()];
    const target = openMenu ? buttons.find(b => menus.get(b) === openMenu) : buttons.find(b => b === document.activeElement);
    if (!target) return;
    if (event.key === "Escape") {
      openMenu?.hidePopover();
      previous?.focus({ preventScroll: true });
    } else if (["ArrowLeft", "ArrowRight"].includes(event.key)) {
      const step = event.key === "ArrowLeft" ? -1 : 1;
      const next = buttons[(buttons.indexOf(target) + step + buttons.length) % buttons.length];
      next.focus();
      if (openMenu) next.click();
    } else if (["ArrowDown", "ArrowUp"].includes(event.key)) {
      if (!openMenu) target.click();
      const rows = [...menus.get(target).querySelectorAll("button:enabled")];
      const i = rows.indexOf(document.activeElement);
      const index = event.key === "ArrowDown" ? i + 1 : (i < 0 ? -1 : i - 1);
      rows[(index + rows.length) % rows.length]?.focus();
    } else return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
}
