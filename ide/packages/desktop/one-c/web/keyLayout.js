// The Linux window of the IDE renders with WebKitGTK. It takes KeyboardEvent.keyCode from the
// character of the active layout, so with a Cyrillic layout Monaco does not find Ctrl+Z, Ctrl+F
// or Ctrl+/. It also has no command for Ctrl+Z in a text field. Chromium does both itself.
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

  /** Monaco reads the key code of the same event later, so it is corrected in place. */
  function correct(event, state) {
    const code = physical(event.code);
    if (!code || event.keyCode === code || event.key === "Dead") return;
    // A letter tells the layout itself. A sign belongs to the layout of the last letter:
    // the key "/" gives "." in the Russian layout, but a German sign stays as it is.
    if (letter(event.key) ? latin(event.key) : state.latin) return;
    for (const name of ["keyCode", "which"]) Object.defineProperty(event, name, { configurable: true, value: code });
  }

  function undo(event) {
    const field = event.target.closest?.("input, textarea");
    if (event.defaultPrevented || !field || field.readOnly || field.closest(".monaco-editor")) return;
    // AZERTY has "z" on another key. Only a non-Latin letter is read by its place.
    const key = letter(event.key) && latin(event.key) ? event.key.toLowerCase() : event.code.slice(3).toLowerCase();
    const command = key === "y" || key === "z" && event.shiftKey ? "redo" : key === "z" ? "undo" : "";
    if (command && field.ownerDocument.execCommand(command)) event.preventDefault();
  }

  function install(win) {
    if (!window.btDesktop || !/Linux/.test(navigator.platform)) return;
    // Before the first letter the language of the IDE is the best guess.
    const state = { latin: !document.documentElement.lang.startsWith("ru") };
    win.addEventListener("keydown", event => {
      if (event.isComposing || event.keyCode === 229 || event.altKey) return;
      if (letter(event.key)) state.latin = latin(event.key);
      if (!event.ctrlKey || event.metaKey) return;
      correct(event, state);
      // The page comes first: it may take the key for the history of the document. A listener
      // added now is the last one of the bubbling phase and is not called for a stopped event.
      win.addEventListener("keydown", undo, { once: true });
      setTimeout(() => win.removeEventListener("keydown", undo));
    }, true);
  }

  install(window);
  return { install };
})();
