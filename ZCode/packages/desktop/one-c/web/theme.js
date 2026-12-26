// The dictionary arrives with the document. Only interface strings are keys.
window.t = (() => {
  let words;
  const translate = (text, values) => {
    words ??= JSON.parse(document.getElementById("translations")?.textContent || "{}");
    const value = Object.hasOwn(words, text) ? words[text] : text;
    return values ? value.replace(/\{(\w+)\}/g, (_, name) => values[name]) : value;
  };
  translate.n = (count, forms) => {
    const choices = translate(forms).split("|");
    const n = Math.abs(count);
    if (choices.length === 2) return choices[Number(n !== 1)];
    if (n % 100 >= 11 && n % 100 <= 14) return choices[2];
    if (n % 10 === 1) return choices[0];
    return choices[n % 10 >= 2 && n % 10 <= 4 ? 1 : 2];
  };
  return translate;
})();

// Runs before the content of the page: the first paint already has the chosen colors.
window.ideTheme = (() => {
  const system = matchMedia("(prefers-color-scheme: dark)");
  // The sprite has no letter in a circle. The size and the line come from the common style of icons.
  const auto = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/>' +
    '<path d="m8 16.5 4-9.5 4 9.5M9.3 13.5h5.4"/></svg>';
  let mode = document.documentElement.dataset.theme || "system";

  function paint() {
    const dark = mode === "system" ? system.matches : mode === "dark";
    document.body.classList.toggle("dark", dark);
    window.monaco?.editor?.setTheme(dark ? "zc-dark" : "zc-light");
  }

  function showMode() {
    const names = { system: t("Авто"), light: t("Светлая"), dark: t("Тёмная") };
    const button = document.getElementById("theme");
    button.innerHTML = mode === "system" ? auto : icon(mode === "dark" ? "moon" : "sun");
    button.title = t("Тема: {name}", { name: names[mode] });
    button.setAttribute("aria-label", button.title);
  }

  system.addEventListener("change", paint);
  paint();
  return {
    showMode,
    get mode() { return mode; },
    set(value = "system") {
      mode = value;
      paint();
      showMode();
      window.oneCTheme?.(mode);
    },
    /** The mode after "Auto" is the opposite of the system, so the first click always changes the look. */
    next() {
      const [other, same] = system.matches ? ["light", "dark"] : ["dark", "light"];
      return { system: other, [other]: same, [same]: "system" }[mode];
    },
  };
})();

// A normal tab session remembers paths only. Carry unsaved module text across this one reload
// in the same browser tab, without writing it to the project or marking it saved.
window.ideLanguage = (() => {
  const key = "language-reload";
  const pending = new Map();
  const busy = () => $("replaceProgress") || projects.busy() || supportEditor.dirty() ||
    tabs.some(tab => tab.saving || (tab.dirty && tab.mode !== "bsl"));

  async function change(language) {
    const result = await projects.post({ language }, "language");
    document.documentElement.dataset.language = language;
    window.oneCLanguage?.(result.lang);
    if (result.lang === document.documentElement.lang) return;
    const title = t("Язык интерфейса");
    if (busy()) {
      await ask(t("Сохраните правки и дождитесь завершения операций. Язык изменится при следующем открытии окна."),
        { title, yes: t("ОК"), no: "" });
      return;
    }
    if (!await ask(t("Перезагрузить окно сейчас? Правки в модулях сохранятся в открытых вкладках."),
      { title, yes: t("Перезагрузить"), no: t("Позже") })) return;
    await window.flushTabs();
    if (busy()) return;
    for (const tab of tabs) if (tab.dirty) pending.set(tab.path, {
      text: tab.model.getValue(), revision: tab.revision,
    });
    try {
      if (pending.size) sessionStorage.setItem(key, JSON.stringify([...pending]));
    } catch {
      pending.clear();
      throw Error(t("Недостаточно места для черновиков. Сохраните правки и перезагрузите окно."));
    }
    if (window.oneCReload) window.oneCReload();
    else location.reload();
  }

  async function restore() {
    const data = sessionStorage.getItem(key);
    if (!data) return;
    for (const [path, draft] of JSON.parse(data)) {
      const node = await resolveFileNode(path);
      if (!node) throw Error(t("Не удалось открыть модуль {path}. Черновик остался в окне.", { path }));
      const tab = await show(node, "bsl", true);
      await ensureLoaded(tab);
      tab.revision = draft.revision;
      tab.model.pushEditOperations([], [{ range: tab.model.getFullModelRange(), text: draft.text }], () => null);
    }
    sessionStorage.removeItem(key);
  }
  return { change, restore, kept: tab => pending.has(tab.path) && pending.get(tab.path).text === tab.model?.getValue() };
})();
