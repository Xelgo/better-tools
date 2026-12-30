// The Linux window renders with WebKitGTK, which takes KeyboardEvent.keyCode from the character
// of the active layout: a Cyrillic letter has no key code of a Latin letter, so Monaco does not
// find Ctrl+Z, Ctrl+F or Ctrl+/ and the editing commands of the engine do not run either.
// Chromium, and so the Electron build, takes the code of the physical key for a non-Latin
// character. The page itself reads event.code and works in every layout.
// This module corrects the key code for the engine that needs it and repeats the editing
// commands of a text field, which that engine also names by the character of the key.
window.keyLayout = (() => {
  // The key code of the physical key on a US keyboard, as the engine reports it for Latin
  // letters, and the two characters that the key produces there.
  const physical = {
    Backquote: [192, "`~"], Minus: [189, "-_"], Equal: [187, "=+"], BracketLeft: [219, "[{"],
    BracketRight: [221, "]}"], Backslash: [220, "\\|"], Semicolon: [186, ";:"], Quote: [222, "'\""],
    Comma: [188, ",<"], Period: [190, ".>"], Slash: [191, "/?"],
  };
  const shiftedDigits = ")!@#$%^&*(";
  for (let i = 0; i < 26; i++) {
    const letter = String.fromCharCode(65 + i);
    physical["Key" + letter] = [65 + i, letter.toLowerCase() + letter];
  }
  for (let i = 0; i < 10; i++) physical["Digit" + i] = [48 + i, i + shiftedDigits[i]];
  const textTypes = new Set(["text", "search", "url", "tel", "email", "password", "number",
    "date", "datetime-local", "month", "time", "week"]);
  const ascii = char => /^[\x20-\x7e]$/.test(char);
  const single = value => typeof value === "string" && [...value].length === 1;

  /** The text field that owns the keys of its own editing commands, or null. */
  function textField(target) {
    if (!target || target.nodeType !== 1) return null;
    // Monaco reads the key code itself and runs its own undo, redo, copy and paste.
    if (target.closest?.(".monaco-editor")) return null;
    const field = target.isContentEditable ? target : target.closest?.("input, textarea");
    if (!field || field.disabled || field.readOnly) return null;
    if (field.tagName === "INPUT" && !textTypes.has((field.type || "text").toLowerCase())) return null;
    return field;
  }

  /**
   * Corrects the key code of an event that the engine took from the character of a non-Latin
   * layout. Returns the corrected code, or 0 when the event needs no help.
   */
  function correct(event, state) {
    // AltGr sends Ctrl+Alt, and the input method has its own key codes.
    if (!(event.ctrlKey || event.metaKey) || event.altKey) return 0;
    if (event.isComposing || event.keyCode === 229) return 0;
    const key = physical[event.code];
    if (!key || event.keyCode === key[0]) return 0;
    const char = event.key;
    if (!single(char) || char === "Dead") return 0;
    // A Latin layout other than QWERTY keeps its own letters and signs: the physical key wins
    // only for a non-Latin character or for a sign that this key cannot produce at all.
    if (ascii(char) && (state.latin || key[1].includes(char))) return 0;
    try {
      Object.defineProperty(event, "keyCode", { configurable: true, value: key[0] });
      Object.defineProperty(event, "which", { configurable: true, value: key[0] });
    } catch {
      return 0;
    }
    return key[0];
  }

  /** Remembers whether the letters of the active layout are Latin. */
  function learn(event, state) {
    if (event.altKey || !event.code.startsWith("Key") || !single(event.key)) return;
    state.latin = ascii(event.key);
  }

  /** Repeats the editing command that the engine finds by the character of the key. */
  function edit(event, win) {
    const field = textField(event.target);
    if (!field) return;
    const doc = field.ownerDocument;
    const value = () => field.isContentEditable ? field.textContent : field.value;
    if (event.code === "KeyV") {
      // The clipboard of the shell answers only the page. A working native paste changes the
      // field before the answer comes, so the text is inserted only when it did not.
      if (!win.navigator?.clipboard?.readText) return;
      const before = value(), start = field.selectionStart;
      win.navigator.clipboard.readText().then(text => {
        // The user may have typed, pasted natively or moved to another field meanwhile.
        if (!text || !field.isConnected || doc.activeElement !== field ||
            value() !== before || field.selectionStart !== start) return;
        doc.execCommand("insertText", false, text);
      }, () => {});
      return;
    }
    const command = event.code === "KeyZ" ? event.shiftKey ? "redo" : "undo"
      : event.code === "KeyY" ? "redo" : event.code === "KeyC" ? "copy" : event.code === "KeyX" ? "cut" : "";
    // The default action is stopped only after the command has run, so it never runs twice.
    if (command && doc.execCommand(command)) event.preventDefault();
  }

  /** Listens before the page and Monaco in this window, its detached panels and its frames. */
  function install(win) {
    const state = { latin: true };
    win.addEventListener("keydown", event => {
      learn(event, state);
      if (!correct(event, state)) return;
      // The page comes first: it may take the key for the history of the document. A listener
      // added now is the last one of the bubbling phase and is not called for a stopped event.
      const last = () => { if (!event.defaultPrevented) edit(event, win); };
      win.addEventListener("keydown", last, { once: true });
      setTimeout(() => win.removeEventListener("keydown", last));
    }, true);
  }

  install(window);
  return { install };
})();
