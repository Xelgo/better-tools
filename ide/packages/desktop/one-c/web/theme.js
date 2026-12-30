// The dictionary arrives with the document. Only interface strings are keys.
window.tr = (() => {
  let words;
  const translate = (text, values, meaning) => {
    if (!words && document.documentElement.lang === "en") {
      const data = document.getElementById("translations");
      if (data) words = JSON.parse(data.textContent);
    }
    const key = meaning ? text + "\u0004" + meaning : text;
    const value = words && Object.hasOwn(words, key) ? words[key] : text;
    return values ? value.replace(/\{(\w+)\}/g, (_, name) => values[name]) : value;
  };
  translate.mark = text => text;
  translate.n = (count, forms, meaning) => {
    const choices = translate(forms, {}, meaning).split("|");
    const n = Math.abs(count);
    if (choices.length === 2) return choices[Number(n !== 1)];
    if (n % 100 >= 11 && n % 100 <= 14) return choices[2];
    if (n % 10 === 1) return choices[0];
    return choices[n % 10 >= 2 && n % 10 <= 4 ? 1 : 2];
  };
  return translate;
})();

// "Later" keeps this document in its original language, even if another window reloads.
window.apiFetch = (route, options) => fetch("/api/" + route, {
  ...options,
  headers: { ...options?.headers, "X-Better-Tools-Language": document.documentElement.lang },
});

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
    const names = { system: tr("Авто"), light: tr("Светлая"), dark: tr("Тёмная") };
    const button = document.getElementById("theme");
    button.innerHTML = mode === "system" ? auto : icon(mode === "dark" ? "moon" : "sun");
    button.title = tr("Тема: {name}", { name: names[mode] });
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
  window.oneCLanguage?.(document.documentElement.lang);
  const key = "language-reload";
  const pending = new Map();
  const stored = () => document.documentElement.dataset.language && sessionStorage.getItem(key);
  const hasDrafts = () => !pending.size && !!stored();
  const busy = () => $("replaceProgress") || projects.busy() || supportEditor.dirty() || treeProperties.dirty() ||
    tabs.some(tab => tab.saving || tab.replacedDraft || (tab.dirty && tab.mode !== "bsl"));

  async function change(language) {
    const result = await projects.post({ language }, "language");
    document.documentElement.dataset.language = language;
    // The native menu follows the language of this document, not the chosen one: "Later" keeps
    // the document as it is, and a reloaded page reports its language itself.
    if (result.lang === document.documentElement.lang) return;
    const title = tr("Язык интерфейса");
    if (hasDrafts()) return showDrafts();
    const wait = () => ask(tr("Сохраните правки и дождитесь завершения операций. Язык изменится при следующем открытии окна."),
      { title, yes: tr("ОК"), no: "" });
    if (busy()) return wait();
    if (!await ask(tr("Перезагрузить окно сейчас? Правки в модулях сохранятся в открытых вкладках."),
      { title, yes: tr("Перезагрузить"), no: tr("Позже") })) return;
    await window.flushTabs();
    if (busy()) return wait();
    if (hasDrafts()) return showDrafts();
    for (const tab of tabs) if (tab.dirty) pending.set(tab.path, {
      text: tab.model.getValue(), revision: tab.revision,
    });
    try {
      if (pending.size) sessionStorage.setItem(key, JSON.stringify({ restore: [...pending] }));
    } catch {
      pending.clear();
      throw Error(tr("Недостаточно места для черновиков. Сохраните правки, закройте и снова откройте окно."));
    }
    if (window.oneCReload) window.oneCReload();
    else location.reload();
  }

  function cancelReload() {
    if (!pending.size) return;
    pending.clear();
    sessionStorage.removeItem(key);
  }

  function saveDrafts(drafts) {
    if (drafts.size) sessionStorage.setItem(key, JSON.stringify([...drafts]));
    else sessionStorage.removeItem(key);
  }

  function showDrafts() {
    const drafts = new Map(JSON.parse(stored()));
    const select = $("draftPaths");
    select.replaceChildren(...Array.from(drafts.keys(), path => new Option(path, path)));
    select.onchange = () => { $("draftText").value = drafts.get(select.value).text; };
    select.onchange();
    $("showDrafts").hidden = false;
    $("showDrafts").onclick = showDrafts;
    const dialog = $("languageDrafts");
    $("deleteDraft").onclick = async () => {
      const path = select.value;
      if (!await ask(tr("Удалить черновик модуля {path}? Восстановить его не получится.", { path }),
        { title: tr("Удалить черновик"), yes: tr("Удалить"), danger: true })) return;
      drafts.delete(path);
      saveDrafts(drafts);
      select.remove(select.selectedIndex);
      if (drafts.size) select.onchange();
      else {
        $("draftText").value = "";
        $("showDrafts").hidden = true;
        dialog.close();
      }
    };
    dialog.className = "question";
    dialog.onclose = () => { dialog.className = ""; };
    dialog.showModal();
  }

  async function restore() {
    const data = stored();
    if (!data) return;
    const { restore: entries } = JSON.parse(data);
    // Only the requested reload may apply edits. Leftovers are for copying, even after F5.
    if (!entries) return showDrafts();
    const drafts = new Map(entries);
    saveDrafts(drafts);
    for (const [path, draft] of drafts) {
      try {
        const node = await resolveFileNode(path);
        if (!node) continue;
        const tab = await show(node, "bsl", true);
        await ensureLoaded(tab);
        if (!tab.model || tab.dirty || !tabs.includes(tab)) continue;
        tab.revision = draft.revision;
        tab.model.pushEditOperations([], [{ range: tab.model.getFullModelRange(), text: draft.text }], () => null);
      } catch {
        continue;
      }
      drafts.delete(path);
      saveDrafts(drafts);
    }
    if (drafts.size) showDrafts();
  }
  return { change, restore, hasDrafts, cancelReload,
    kept: tab => pending.has(tab.path) && pending.get(tab.path).text === tab.model?.getValue() };
})();
