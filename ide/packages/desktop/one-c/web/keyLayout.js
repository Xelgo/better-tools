// The Linux window of the IDE renders with WebKitGTK. It takes KeyboardEvent.keyCode from the
// character of the active layout, so with a Cyrillic layout Monaco does not find Ctrl+Z, Ctrl+F
// or Ctrl+/. Chromium does that itself.
//
// Neither WebKitGTK nor the WKWebView of the Rust window undoes the typing of a text field: the
// menu of the Rust window keeps Cmd+Z and Shift+Cmd+Z for Monaco. So the page undoes the typing
// itself, and only in a field: the editor keeps its own stack.
//
// The page also takes the keys that would otherwise reach nobody: a copy or a cut of nothing
// wipes the clipboard, and the menu does not get the keys of a detached panel. The first is
// stopped, the second goes to the shell, which runs the item of the menu.
window.keyLayout = (() => {
  const signs = { Backquote: 192, Minus: 189, Equal: 187, BracketLeft: 219, BracketRight: 221,
    Backslash: 220, Semicolon: 186, Quote: 222, Comma: 188, Period: 190, Slash: 191 };
  /** The letters of the system menu that the shell runs for the window of a panel. */
  const menu = /^[acxvhmq]$/;
  /** The letters that are one action: a held key must not repeat them. */
  const single = "hmq";
  const letter = char => [...char].length === 1 && /\p{L}/u.test(char);
  const latin = char => /\p{Script=Latin}/u.test(char);

  /** The key code that a US keyboard gives for the physical key, or undefined. */
  function physical(code) {
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3);
    return signs[code];
  }

  /** Before the first letter the layout is a guess: the Russian one gives "." for the key "/". */
  const guess = event => !document.documentElement.lang.startsWith("ru") && !(event.code === "Slash" && event.key === ".");

  /** Monaco reads the key code of the same event later, so it is corrected in place. */
  function correct(event, state) {
    const code = physical(event.code);
    if (!code || event.keyCode === code || event.key === "Dead") return;
    // A letter tells the layout itself. A sign belongs to the layout of the last letter:
    // the key "/" gives "." in the Russian layout, but a German sign stays as it is.
    if (letter(event.key) ? latin(event.key) : state.latin ?? guess(event)) return;
    for (const name of ["keyCode", "which"]) Object.defineProperty(event, name, { configurable: true, value: code });
  }

  /** The letter of the key: a Latin one by its character, another one by its place. */
  function keyLetter(event) {
    // AZERTY has "z" on another key. Only a non-Latin letter is read by its place.
    return letter(event.key) && latin(event.key) ? event.key.toLowerCase() : event.code.slice(3).toLowerCase();
  }

  /** The command of the undo key of the platform, or an empty string for any other key. */
  function command(event, mac) {
    const key = keyLetter(event);
    if (key === "z") return event.shiftKey ? "redo" : "undo";
    // Ctrl+Y repeats the undone typing in Linux. A Mac has no such key.
    return !mac && key === "y" ? "redo" : "";
  }

  /** An earlier line can be wider than the last one in an unwrapped textarea. */
  function lastLineScroll(field) {
    if (field.scrollWidth <= field.clientWidth) return 0;
    const doc = field.ownerDocument, style = doc.defaultView.getComputedStyle(field);
    const line = doc.createElement("span");
    line.style.cssText = "position:fixed; visibility:hidden; white-space:pre; width:max-content";
    for (const name of ["font", "letterSpacing", "tabSize", "paddingLeft", "paddingRight"]) line.style[name] = style[name];
    line.textContent = field.value.slice(field.value.lastIndexOf("\n") + 1);
    doc.body.append(line);
    const width = line.offsetWidth;
    line.remove();
    return Math.max(0, width + 1 - field.clientWidth);
  }

  /** Cmd+Home and Cmd+End reach the ends of the whole text. Shift keeps the selection anchor. */
  function fieldBoundary(event) {
    if (event.key !== "Home" && event.key !== "End") return false;
    const field = event.target.closest?.("input, textarea");
    if (!field || field.closest(".monaco-editor") || field.selectionStart == null) return false;
    const end = event.key === "End" ? field.value.length : 0;
    const anchor = field.selectionDirection === "backward" ? field.selectionEnd : field.selectionStart;
    if (event.shiftKey) {
      field.setSelectionRange(Math.min(anchor, end), Math.max(anchor, end), end < anchor ? "backward" : "forward");
    } else {
      field.setSelectionRange(end, end);
    }
    // WebKit does not scroll a scripted selection into view.
    if (field.tagName === "TEXTAREA") {
      field.scrollTop = end ? field.scrollHeight : 0;
      field.scrollLeft = end ? lastLineScroll(field) : 0;
    } else {
      field.scrollLeft = end ? field.scrollWidth : 0;
    }
    event.preventDefault();
    return true;
  }

  // WebKit shares history with the frames of a page, but not with a detached panel.
  const histories = new WeakMap();
  const historyWindow = win => webKit() ? win.top : win;
  const editable = field => field.matches?.("input, textarea") || field.isContentEditable;

  function owner(stack, win) {
    while (stack.length) {
      const field = stack.at(-1).field.deref();
      const view = field?.ownerDocument.defaultView;
      if (field?.isConnected && view && historyWindow(view) === win) return field;
      // A redraw can remove a field, and docking a panel moves it to another window.
      stack.pop();
    }
  }

  // One entry per run of edits in the same field. The browser can group several input
  // events into one step, so only reaching the initial value ends the run.
  function watchHistory(win, capture) {
    const root = historyWindow(win);
    const before = new WeakMap();
    const value = field => field.type === "password" ? field.value.length : field.value ?? field.textContent;
    const remember = ({ target }) => {
      if (editable(target)) before.set(target, value(target));
    };
    win.addEventListener("focusin", remember, capture);
    win.addEventListener("beforeinput", remember, capture);
    win.addEventListener("input", event => {
      const field = event.target;
      if (!event.inputType || !editable(field)) return;
      let history = histories.get(root);
      if (!history) {
        history = { undo: [], redo: [] };
        histories.set(root, history);
      }
      const undo = event.inputType === "historyUndo", redo = event.inputType === "historyRedo";
      const from = undo ? history.undo : history.redo, to = undo ? history.redo : history.undo;
      if (!undo && !redo) from.length = 0;
      else if (owner(from, root) === field && from.at(-1).start === value(field)) from.pop();
      if (owner(to, root) !== field) to.push({ field: new WeakRef(field), start: before.get(field) });
      remember(event);
    }, capture);
  }

  function fieldHistory(field, name) {
    const doc = field.ownerDocument;
    if (!editable(field) || field.readOnly || !doc.defaultView || doc.activeElement !== field) return;
    const root = historyWindow(doc.defaultView);
    const history = histories.get(root);
    if (!history || owner(history[name], root) === field) doc.execCommand(name);
  }

  function undo(event, mac) {
    const field = event.target.closest?.("input, textarea");
    if (!field || field.readOnly || field.closest(".monaco-editor")) return;
    const name = command(event, mac);
    if (!name) return;
    // A blocked step must not fall through to the native key or the menu's fallback.
    event.preventDefault();
    fieldHistory(field, name);
  }

  /**
   * A copy or a cut of nothing: WebKit would put an empty selection into the clipboard, and a row
   * that keeps no text of its own loses what the user copied before.
   */
  function emptyCopy(event) {
    const key = keyLetter(event);
    if (key !== "c" && key !== "x") return false;
    // The preview of a form passes on the keys of its frame: the text is selected there.
    const focused = event.target.ownerDocument.activeElement;
    const frame = focused?.tagName === "IFRAME" ? focused.contentDocument : null;
    const target = frame ? frame.activeElement || frame.body : event.target;
    // The sheet copies its own range without a DOM selection. It has no Cut command.
    if (key === "c" && target === focused && target.id === "sheetViewport") return false;
    // A checkbox, a radio button or a list has no text to copy.
    if (target.closest?.("input:not([type=checkbox], [type=radio]), textarea, [contenteditable], .monaco-editor")) return false;
    const selection = target.ownerDocument.getSelection();
    if (selection && !selection.isCollapsed) return false;
    event.preventDefault();
    return true;
  }

  /**
   * A key of the system menu in the window of a detached panel. The page gets every key of the
   * panel, but WebKit does not pass the unused ones on to the menu: the shell runs the item,
   * and the native way is stopped, so that nothing runs twice.
   */
  function menuKey(event, panel) {
    const key = keyLetter(event);
    if (!menu.test(key) || event.shiftKey) return false;
    // The editor of a panel keeps Cmd+A, C, X and V for itself, as it does in the main window.
    if ("acxv".includes(key) && event.target.closest?.(".monaco-editor")) return false;
    event.preventDefault();
    if (!event.repeat || !single.includes(key)) window.btDesktop.menuKey?.(panel, key);
    return true;
  }

  /** GTK needs a Latin layout to recognize these shortcuts itself. */
  function linuxEditorClipboard(event) {
    const key = keyLetter(event);
    if (!/^[cxv]$/.test(key) || event.shiftKey || !letter(event.key) || latin(event.key) ||
        !event.target.closest?.(".monaco-editor, #sheetViewport") || !window.btDesktop.linuxEditorClipboard) return false;
    event.preventDefault();
    window.btDesktop.linuxEditorClipboard(key);
    return true;
  }

  const webKit = () => window.btDesktop && /Mac|Linux/.test(navigator.platform);
  const ignored = event => event.isComposing || event.keyCode === 229 || event.altKey;
  const shortcut = (event, mac) => mac ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;

  /** Frame events never bubble to the window that owns the menu. */
  function frame(win, { textHistory = false } = {}) {
    const controller = new AbortController();
    const capture = { capture: true, signal: controller.signal };
    win.addEventListener("pagehide", () => controller.abort(), { once: true });
    const close = () => window.oneCCloseMenu?.();
    win.addEventListener("click", close, capture);
    win.addEventListener("contextmenu", close, capture);
    win.addEventListener("keydown", event => {
      if (event.key === "Escape") close();
    }, capture);
    // The form preview forwards keys to the page. DCS handles document history in the frame.
    if (!textHistory) return;
    if (window.btDesktop) watchHistory(win, capture);
    if (!webKit()) return;
    const mac = /Mac/.test(navigator.platform);
    win.addEventListener("keydown", event => {
      if (!event.defaultPrevented && !ignored(event) && shortcut(event, mac)) undo(event, mac);
    }, { signal: controller.signal });
  }

  /** `panel` is the id of the detached panel that the window shows. */
  function install(win, panel) {
    if (window.btDesktop) watchHistory(win, true);
    if (!webKit()) return;
    const mac = /Mac/.test(navigator.platform);
    const state = {};
    win.addEventListener("keydown", event => {
      if (ignored(event)) return;
      if (letter(event.key)) state.latin = latin(event.key);
      // Cmd on a Mac, Ctrl on Linux.
      if (!shortcut(event, mac)) return;
      // The layout of the window of a Mac is not touched: WebKit gives the key code itself.
      if (!mac) correct(event, state);
      // The page comes first: it may take the key for the history of the document. A listener
      // added now is the last one of the bubbling phase and is not called for a stopped event:
      // then it must not take the next key either.
      const fallback = next => {
        if (next !== event || event.defaultPrevented) return;
        if (mac && fieldBoundary(event)) return;
        if (emptyCopy(event)) return;
        if (!mac && !panel && linuxEditorClipboard(event)) return;
        // In the main window the keys reach the menu by themselves.
        if (mac && panel && menuKey(event, panel)) return;
        undo(event, mac);
      };
      win.addEventListener("keydown", fallback, { once: true });
      setTimeout(() => win.removeEventListener("keydown", fallback));
    }, true);
  }

  install(window);
  return { install, frame, fieldHistory };
})();
