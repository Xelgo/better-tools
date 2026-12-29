// The import assistant accepts a listed infobase or a local folder.
window.createBasePicker = (bases, onSelect, browse, post) => {
  const input = $("wsBase"), list = $("wsBaseOptions");
  const caption = (b) => b.name + " · " + (b.folder || b.server + "\\" + b.ref);
  let selected, active;
  let request = 0;
  const windowsPath = /^(?:[a-z]:[\\/]|\\\\)/i;
  function typedFolder() {
    if (selected) return "";
    let value = input.value.trim();
    if (value.startsWith('"') && value.endsWith('"')) value = value.slice(1, -1).trim();
    if (!value.startsWith("/") && !windowsPath.test(value)) return "";
    return value.replace(/([\\/])1Cv8\.1CD$/i, "$1");
  }
  function folderKey(value) {
    if (windowsPath.test(value)) value = value.replaceAll("\\", "/").toLowerCase();
    return value.replace(/\/$/, "");
  }
  function listed(value) {
    const key = folderKey(value);
    return bases.find(b => b.folder && folderKey(b.folder) === key);
  }
  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  function choose(entry) {
    ++request;
    input.value = caption(entry);
    input.setSelectionRange(0, 0);
    close();
    if (selected !== entry) onSelect(entry);
    selected = entry;
  }
  const button = $("wsBaseFolder");
  async function folder(typed) {
    const id = ++request;
    const current = () => id === request && input.isConnected && $("wsDialog").open;
    if (!typed) button.disabled = true;
    try {
      const value = typed || await browse("folder", selected?.folder || typedFolder());
      if (!value || !current()) return;
      const known = listed(value);
      if (known) return choose(known);
      close();
      input.value = value;
      selected = null;
      onSelect(null);
      const entry = await post({ op: "fileBase", folder: value });
      if (current()) choose(entry);
    } catch (e) {
      if (current()) $("wsError").textContent = e.message;
    } finally {
      if (!typed) {
        button.disabled = false;
        if (window.oneCChooseFolder && input.isConnected && $("wsDialog").open) input.focus();
      }
    }
  }
  button.onclick = () => folder();
  function highlight(index) {
    list.children[active]?.setAttribute("aria-selected", "false");
    active = index;
    const item = list.children[index];
    if (!item) return;
    item.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", item.id);
    item.scrollIntoView({ block: "nearest" });
  }
  function option(text, action) {
    const item = document.createElement("div");
    item.setAttribute("role", "option");
    item.id = "wsBaseOption" + list.childElementCount;
    item.textContent = text;
    item.onclick = action;
    list.append(item);
  }
  function show() {
    const path = typedFolder();
    const exact = path && listed(path);
    const query = selected ? "" : (path || input.value.trim()).toLowerCase();
    list.replaceChildren();
    input.removeAttribute("aria-activedescendant");
    if (path && !exact) option(tr("Выбрать указанную папку"), () => folder(path));
    let index = 0;
    for (const entry of bases) {
      const text = caption(entry);
      if (entry === exact || entry === selected) index = list.childElementCount;
      else if (!text.toLowerCase().includes(query)) continue;
      option(text, () => choose(entry));
    }
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    if (!list.childElementCount) list.textContent = tr("База не найдена. Выберите папку файловой базы.");
    highlight(index);
  }
  list.onmousedown = (e) => e.preventDefault();
  input.onblur = close;
  input.onclick = () => {
    if (selected) input.select();
    show();
  };
  input.onfocus = () => input.select();
  input.oninput = () => {
    ++request;
    $("wsError").textContent = "";
    if (selected) onSelect(null);
    selected = null;
    show();
  };
  input.onkeydown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const count = list.childElementCount;
      if (list.hidden) show();
      else if (count) highlight((active + (e.key === "ArrowDown" ? 1 : -1) + count) % count);
    } else if (e.key === "Enter" && list.hidden && typedFolder()) {
      e.preventDefault();
      void folder(typedFolder());
    } else if (!list.hidden && (e.key === "Enter" || e.key === "Escape")) {
      e.preventDefault();
      if (e.key === "Enter") list.children[active]?.click();
      else close();
    }
  };
  $("wsShowBases").onmousedown = (e) => e.preventDefault();
  $("wsShowBases").onclick = () => {
    input.focus();
    if (list.hidden) show();
    else close();
  };
  return choose;
};

// 导入方式和新应用的连接方式互不影响。平台限制只影响当前显示，不覆盖用户选择。
window.createImportModes = (workspace, importMode, clear, changed, validate, login) => {
  const way = $("wsEngine"), work = $("wsWorkEngine"), keep = $("wsKeepConnection");
  const version = $("wsVersion"), hint = $("wsEngineHint");
  const supported = new Set(document.documentElement.dataset.ibcmdVersions?.split(" ").filter(Boolean));
  let key, base, draft;
  const current = (selection) => draft === selection && way.isConnected && $("wsDialog").open;
  function show() {
    const stock = supported.has(version.value);
    const reason = !base ? "" : !version.value ? tr("Платформа 1С не установлена.")
      : stock ? "" : !login.fastSupported ? tr("В выбранной версии платформы нет ibcmd")
      : draft.export && !login.fastPreference
      ? tr("В выбранной версии платформы нет ibcmd. Включите быструю выгрузку или выберите Конфигуратор.")
      : tr("В выбранной версии платформы нет ibcmd. Для дальнейшей работы выберите Конфигуратор.");
    hint.textContent = reason;
    hint.hidden = !reason;
    way.disabled = !base || draft.export === undefined || !(stock || login.fastSupported);
    work.disabled = way.disabled || !stock;
    way.checked = !way.disabled && draft.export;
    work.checked = !work.disabled && draft.work;
    keep.checked = draft.keep;
  }
  function rememberWork() {
    if (key) sessionStorage.setItem(key, JSON.stringify({ work: draft.work, keep: draft.keep }));
  }
  function saveExport(changes = { useStandalone: draft.export }) {
    const selection = draft;
    const saved = importMode(base, changes);
    draft.saved = saved;
    saved.catch((error) => {
      if (current(selection) && draft.saved === saved) $("wsError").textContent = error.message;
    });
  }
  function loadExport(selection) {
    importMode(base).then((result) => {
      if (!current(selection)) return;
      draft.export = result.useStandalone;
      if (result.fastExport !== undefined) login.fastPreference = result.fastExport;
      show();
      validate();
    }).catch((error) => {
      if (current(selection)) $("wsError").textContent = error.message;
    });
  }
  for (const control of [way, work]) control.setAttribute("aria-describedby", hint.id);
  const fast = $("wsFastExport");
  fast.addEventListener("change", () => {
    if (base) saveExport({ fastExport: fast.checked });
    show();
  });
  way.onchange = () => {
    draft.export = way.checked;
    saveExport();
    show();
    clear();
  };
  work.onchange = keep.onchange = (event) => {
    if (event.target === work) draft.work = work.checked;
    else draft.keep = keep.checked;
    rememberWork();
    changed();
  };
  version.onchange = () => {
    show();
    clear();
  };
  return {
    get blocked() {
      return way.checked && !login.fastPreference && !supported.has(version.value);
    },
    get pending() {
      return draft.export === undefined;
    },
    remember() {
      rememberWork();
      return draft.saved;
    },
    select(entry, bound) {
      base = entry;
      key = base && JSON.stringify(["import", workspace, base.folder, base.server, base.ref]);
      const workDraft = key && !(bound && base.kind === "server") && JSON.parse(sessionStorage.getItem(key));
      draft = {
        export: base ? undefined : false,
        work: workDraft?.work ?? !!base?.useStandalone,
        keep: workDraft?.keep ?? !!base?.keepConnection,
      };
      show();
      if (base) loadExport(draft);
    },
    // The missing-base dialog can redirect the current import to another folder.
    redirect(choose, target) {
      const before = draft, build = version.value;
      choose(target);
      version.value = build;
      draft = before;
      rememberWork();
      saveExport();
      show();
    },
  };
};
