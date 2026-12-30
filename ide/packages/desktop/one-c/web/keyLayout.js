// The Linux window of the IDE renders with WebKitGTK. It takes KeyboardEvent.keyCode from the
// character of the active layout, so with a Cyrillic layout Monaco does not find Ctrl+Z, Ctrl+F
// or Ctrl+/. Chromium does that itself.
//
// Neither WebKitGTK nor the WKWebView of the Rust window undoes the typing of a text field: the
// menu of the Rust window keeps Cmd+Z and Shift+Cmd+Z for Monaco. So the page undoes the typing
// itself, and only in a field: the editor keeps its own stack.
window.keyLayout = (() => {
  const signs = { Backquote: 192, Minus: 189, Equal: 187, BracketLeft: 219, BracketRight: 221,
    Backslash: 220, Semicolon: 186, Quote: 222, Comma: 188, Period: 190, Slash: 191 };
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

  /** The command of the undo key of the platform, or an empty string for any other key. */
  function command(event, mac) {
    // AZERTY has "z" on another key. Only a non-Latin letter is read by its place.
    const key = letter(event.key) && latin(event.key) ? event.key.toLowerCase() : event.code.slice(3).toLowerCase();
    if (key === "z") return event.shiftKey ? "redo" : "undo";
    // Ctrl+Y repeats the undone typing in Linux. A Mac has no such key.
    return !mac && key === "y" ? "redo" : "";
  }

  function undo(event, mac) {
    const field = event.target.closest?.("input, textarea");
    if (event.defaultPrevented || !field || field.readOnly || field.closest(".monaco-editor")) return;
    const name = command(event, mac);
    if (name && field.ownerDocument.execCommand(name)) event.preventDefault();
  }

  function install(win) {
    const mac = /Mac/.test(navigator.platform);
    if (!window.btDesktop || (!mac && !/Linux/.test(navigator.platform))) return;
    const state = {};
    win.addEventListener("keydown", event => {
      if (event.isComposing || event.keyCode === 229 || event.altKey) return;
      if (letter(event.key)) state.latin = latin(event.key);
      // Cmd on a Mac, Ctrl on Linux. The page comes first: it may take the key for the history of
      // the document. A listener added now is the last one of the bubbling phase and is not
      // called for a stopped event: then it must not take the next key either.
      const fallback = next => { if (next === event) undo(event, mac); };
      if (mac ? !event.metaKey || event.ctrlKey : !event.ctrlKey || event.metaKey) return;
      // The layout of the window of a Mac is not touched: WebKit gives the key code itself.
      if (!mac) correct(event, state);
      win.addEventListener("keydown", fallback, { once: true });
      setTimeout(() => win.removeEventListener("keydown", fallback));
    }, true);
  }

  install(window);
  return { install };
})();
