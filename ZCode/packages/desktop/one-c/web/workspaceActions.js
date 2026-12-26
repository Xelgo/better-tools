// All metadata entry points resolve the current workspace binding on submission.
window.workspaceActions = ({
  nodes, byId, currentRevision, isConfiguration, linkedExtension, forPath, post, busy,
  appFor, externalName, externalBuild, popup, alertError, modal, field, note, select, val, kinds,
  change, objects, group, currentProject,
}) => {
  function detail(n) {
    const b = appFor(n.project.owner || n.workspaceId)?.base;
    if (n.error) return '<small class="wsMissing">Недоступен</small>';
    if (n.project.kind === "external") {
      return "<small>" + externalName(n) + " · " + esc(externalBuild(n.project)) + "</small>";
    }
    if (n.project.kind === "externalFolder") return "<small>" + n.children.length + "</small>";
    if (n.project.kind === "extension" && !n.project.owner) return "<small>Без конфигурации</small>";
    return n.project.owner
      ? '<small class="wsBound">↳ ' + esc(byId.get(n.project.owner)?.project.label) + "</small>"
      : b
        ? '<small class="wsBound">&lt;' + esc(b.name) + "&gt;</small>"
        : "<small>Конфигурация</small>";
  }
  // Only BSL and query design may use these extra names. Property editors,
  // borrowing and application updates still operate on their original scope.
  function contextProjects(source = active?.n) {
    const node = source ? byId.get(source.workspaceId) : currentProject();
    const p = node?.project;
    if (!p?.owner || !byId.get(p.owner)?.cfg) return [];
    return (p.visibleExtensions || []).map(id => byId.get(id)).filter(other =>
      other && !other.error && !other.offline && other !== node && linkedExtension(other.project, p.owner));
  }
  function contextGroup(type, source = active?.n) {
    if (source?.workspaceId && !byId.has(source.workspaceId)) return [];
    const base = group(type, source);
    const extra = contextProjects(source);
    if (!extra.length) return base;
    const names = new Map(base.map(n => [n.label.toLowerCase(), n]));
    for (const project of extra) {
      for (const n of objects(type, project)) {
        const name = n.label.toLowerCase();
        if (!names.has(name)) names.set(name, n);
      }
    }
    return [...names.values()];
  }
  function contextSettings(p) {
    const base = byId.get(p.owner);
    const candidates = base ? nodes.filter(n => n.workspaceId !== p.id && linkedExtension(n.project, p.owner)) : [];
    const choices = candidates.map(n => {
      const missing = n.error || n.offline;
      const checked = p.visibleExtensions?.includes(n.workspaceId);
      return '<label class="wsCheck"><input type="checkbox" value="' + esc(n.workspaceId) + '"' +
        (checked ? " checked" : "") + (missing && !checked ? " disabled" : "") + '><span>' +
        esc(n.label) + (missing ? " · недоступно" : "") + "<br><small>" + esc(n.project.path) +
        "</small></span></label>";
    }).join("");
    modal("Контекст · " + p.label,
      (base ? note("Основная конфигурация · " + base.label) +
        (choices || note("Других расширений этой конфигурации в рабочей области нет."))
        : note("Сначала выберите основную конфигурацию в настройках проекта.")) +
      note("Выбор влияет на анализ BSL и подсказки в коде и запросах. Состав расширений в ИБ не меняется.") +
      note("При совпадении имён в списках сначала показываются объекты проекта и основной конфигурации."),
      choices ? "Сохранить" : "", () => change({
        op: "projectContext", id: p.id,
        visibleExtensions: [...$("wsFields").querySelectorAll("input:checked")].map(input => input.value),
      }));
  }
  function menuAt(e, items) {
    e.preventDefault();
    popup.replaceChildren();
    for (const item of items) {
      if (!item) {
        popup.append(document.createElement("hr"));
        continue;
      }
      const [label, glyph, fn, disabled, shortcut, iconClass] = item;
      const button = document.createElement("button");
      button.disabled = !!disabled;
      button.setAttribute("role", "menuitem");
      button.innerHTML = icon(glyph, iconClass) + esc(label);
      if (shortcut) button.insertAdjacentHTML("beforeend", '<small aria-hidden="true">' + esc(shortcut) + '</small>');
      button.onclick = () => {
        popup.hidden = true;
        Promise.resolve().then(fn).catch(alertError);
      };
      popup.append(button);
    }
    popup.hidden = false;
    popup.style.left = Math.max(4, Math.min(e.clientX, innerWidth - popup.offsetWidth - 6)) + "px";
    popup.style.top = Math.max(4, Math.min(e.clientY, innerHeight - popup.offsetHeight - 6)) + "px";
    popup.querySelector("button:enabled")?.focus({ preventScroll: true });
  }

  const borrowable = new Set(["Attribute", "TabularSection", "Dimension", "Resource", "AddressingAttribute",
    "AccountingFlag", "ExtDimensionAccountingFlag", "Column", "EnumValue"]);
  function borrowTargets(n) {
    if (!n || !isConfiguration(n) || n.exists === false) return [];
    if (!(n.owner ? n.ref && borrowable.has(n.kind) : n.path && (isForm(n) || n.top || n.kind === "bsl"))) return [];
    return nodes.filter(p => !p.error && linkedExtension(p.project, n.workspaceId));
  }
  async function openBorrowed(request, result, target, serial) {
    const current = () => serial === treeRequest && byId.get(result.project) === target &&
      currentRevision() === request.revision;
    if (!current()) return;
    const node = await resolveFileNode(result.path);
    if (!current()) return;
    if (!node || node.workspaceId !== target.workspaceId || node.kind !== request.kind || node.label !== request.name)
      throw Error("Не удалось найти заимствованный объект. Обновите навигатор.");
    if (node.kind !== "bsl") await expand(node);
    if (!current()) return;
    const mode = node.kind === "bsl" ? "bsl" : isForm(node) ? "form" : "object";
    const draft = getDraft(node, mode);
    if (!draft) throw Error("Не удалось открыть заимствованный объект.");
    // Keep the current editor visible until the destination can be read.
    await ensureLoaded(draft);
    if (!current() || !tabs.includes(draft)) return;
    await show(node, mode);
    if (active !== draft) return;
    await showInTree(node);
    return draft;
  }

  const borrowing = new Set();
  async function submitBorrow(request, id, mainAttribute, handler) {
    const target = byId.get(id);
    const source = forPath(request.path);
    if (!target || !source || request.revision !== currentRevision() || !linkedExtension(target.project, source.workspaceId))
      throw Error("Состав проектов изменился. Выберите расширение заново.");
    if (busy() || borrowing.has(id)) throw Error("Дождитесь завершения операции с проектами.");
    const module = request.kind === "bsl";
    const destination = target.project.prefix + request.path.slice(source.project.prefix.length);
    if (tabs.some(t => {
      if (!(t.dirty || t.saving || t.previewing)) return false;
      if (!module)
        return t.n.workspaceId === id || t.path === request.path || t.path?.startsWith(request.path.slice(0, -4) + "/");
      if (t.n.workspaceId !== id) return false;
      if (t.mode === "bsl") return t.path === destination && (t.saving || t.revision?.startsWith("missing:"));
      return t.path === target.cfg.path || destination.startsWith(t.path.slice(0, -4) + "/");
    }))
      throw Error("Сначала сохраните изменения объекта и расширения.");
    const follow = !request.ref && !request.formAttribute && request.kind !== "Language";
    const serial = treeRequest;
    borrowing.add(id);
    try {
      const result = await post({...request, id, mainAttribute});
      if (byId.get(id) !== target) return;
      await window.refreshBorrowedMetadata(target, result.paths, follow ? result.path : null);
      const draft = follow && await openBorrowed(request, result, target, serial);
      if (module && draft) {
        if (handler) moduleBorrow.insert(draft, handler, result.prefix);
        const focus = () => { if (active === draft) editor.focus(); };
        if ($("wsDialog").open) $("wsDialog").addEventListener("close", focus, {once:true});
        else focus();
      }
      const title = request.formAttribute || request.name;
      status((result.created ? "Добавлено в расширение" : "Уже в расширении") +
        " «" + target.project.label + "» · " + title + (draft?.dirty ? " · " + ideSettings.saveHint() + " для сохранения" : ""));
      if (result.languageWarning) offerLanguage(target, result.languageWarning);
      return result;
    } finally {
      borrowing.delete(id);
    }
  }
  function offerLanguage(target, warning) {
    if (!warning || !target) return;
    const source = byId.get(target.project.owner);
    const language = source && objects("Language", source).find(n => n.label === warning.name);
    if (!language) return status(warning.message, true);
    const request = {op:"borrow", revision:currentRevision(), path:language.path, kind:"Language", name:language.label};
    modal("Добавить язык в расширение", note(warning.message), "Добавить язык",
      () => submitBorrow(request, target.workspaceId));
  }
  async function borrowFormAttribute(t, formAttribute, mainAttribute = "") {
    const target = byId.get(t.n.workspaceId);
    const source = byId.get(target?.project.owner);
    if (!source || source.error || !isForm(t.n) || t.dirty || t.saving || t.previewing)
      throw Error("Проверьте привязку и сохраните изменения формы.");
    const path = source.project.prefix + t.n.path.slice(target.project.prefix.length);
    return submitBorrow({op:"borrow", revision:currentRevision(), path, kind:t.n.kind, name:t.n.label, formAttribute},
      target.workspaceId, mainAttribute);
  }
  function borrow(n, method) {
    const targets = borrowTargets(n);
    if (!targets.length) return status("Подключите расширение к этой конфигурации в настройках проекта.", true);
    const revision = currentRevision();
    const path = n.owner || n.path;
    const request = { op:"borrow", revision, path, ref:n.ref || "", kind:n.kind, name:n.label };
    const first = targets[0].workspaceId;
    const multiple = targets.length > 1;
    if (!multiple && !method) return submitBorrow(request, first).catch(alertError);
    const choice = multiple ? select("Расширение", "BorrowTarget",
      targets.map(p => [p.workspaceId, p.project.label]), first) : "";
    const serial = treeRequest;
    modal(method ? "Тип вызова" : "Добавить в расширение",
      note(method ? method.kind + " " + method.name : n.label) + choice +
      (method ? formBindings.callFields({methodKind: method.kind}) : ""),
      method ? "ОК" : "Добавить", () => {
        if (n.kind === "bsl" && (treeRequest !== serial ||
            (method && (active?.n !== n || active.model.getVersionId() !== method.version))))
          throw Error("Исходный модуль изменился. Повторите команду.");
        const handler = method && {...method, call: $("wsFields").querySelector('input[name="callType"]:checked').value};
        return submitBorrow(request, multiple ? val("BorrowTarget") : first, undefined, handler);
      });
  }
  function adopted(n) {
    return n?.extensionOrigin === "borrowed" && n.kind !== "group" && !!(n.owner || n.path) &&
      forPath(n.owner || n.path)?.project.kind === "extension";
  }
  function metadataTitle(n, support) {
    const config = n.kind === "Configuration" ? n.parent.data : null;
    const title = config && config.title !== n.label ? config.title : "";
    return [n.label, title, config?.version, config?.vendor, supportEditor.label(support),
      config?.delivery.error, n.tip].filter(Boolean).join("\n");
  }
  function metadataIcon(n, glyph = n, cls = "") {
    const image = nodeIcon(glyph, cls);
    return adopted(n) ? borrowedIcon(image, "Заимствовано из основной конфигурации") : image;
  }
  async function openOriginal(n) {
    const serial = ++treeRequest;
    const path = n.owner || n.path;
    const result = await post({op:"original", path, ref:n.ref || "", kind:n.kind, name:n.label});
    if (serial !== treeRequest) return;
    const owner = await resolveFileNode(result.path);
    if (!owner || owner.workspaceId !== result.project || !isConfiguration(owner) ||
        forPath(path)?.project.owner !== result.project)
      throw Error("Проверьте привязку расширения и доступность основной конфигурации.");
    if (result.ref && !owner.children) await expand(owner);
    if (serial !== treeRequest) return;
    const target = result.ref ? walkTree(owner.children || [], child =>
      child.owner === result.path && child.ref === result.ref) : owner;
    if (!target || target.kind !== result.kind || target.label !== result.name ||
        (target.supportId && result.uuid && target.supportId !== result.uuid))
      throw Error("Исходный объект изменился. Обновите навигатор и повторите переход.");
    await showInTree(target, true);
  }
  function originalAction(n) {
    if (!adopted(n)) return;
    const source = byId.get(forPath(n.owner || n.path).project.owner);
    if (!source || source.error || !isConfiguration(source)) return;
    return ["Перейти к оригиналу", "external-link", () => openOriginal(n).catch(alertError)];
  }
  function borrowMenu(e, n, selectRow, extra = []) {
    const action = originalAction(n) || (borrowTargets(n).length &&
      ["Добавить в расширение", "file-plus", () => borrow(n), false, "Alt+Shift+F2"]);
    const items = [action, ...extra].filter(Boolean);
    if (!items.length) return;
    selectRow();
    menuAt(e, items);
  }
  function borrowShortcut(e, n) {
    if (e.key !== "F2" || !e.altKey || !e.shiftKey || e.ctrlKey || e.metaKey || !borrowTargets(n).length) return false;
    e.preventDefault();
    e.stopPropagation();
    if (!e.repeat) borrow(n);
    return true;
  }
  function projectSettings(n, data, owner, buttons) {
    const p = n?.project;
    if (p?.externalFolder) return projectSettings(byId.get(p.externalFolder), data, owner, buttons);
    const kind = p?.kind || "configuration";
    const owners = data.projects
      .filter((x) => x.kind === "configuration")
      .map((x) => [x.id, x.label + " · " + x.path]);
    modal(
      p ? "Настройки проекта" : "Подключить проект",
      select(
        "Вид",
        "Kind",
        Object.entries(kinds).map(([key, [name]]) => [key, name]),
        kind,
      ) +
        field("Папка", "Path", p?.path, p ? "" : "folder", "Папка с Configuration.xml") +
        field("Название", "Label", p?.label, "", "По имени папки") +
        select("Конфигурация", "Parent", [["", "Без конфигурации"], ...owners],
          p ? p.owner : owner?.workspaceId || owners[0]?.[0] || "") +
        (kind === "externalFolder" ? select("Платформа 1С", "Version",
          [...new Set([p.version, ...data.versions])].map(v => [v, v]), p.version) : "") +
        '<p id="wsHint"></p>',
      p ? "Сохранить" : "Подключить",
      async () => {
        const importing = !p && val("Kind") === "external" && /\.e[pr]f$/i.test(val("Path"));
        if (importing) $("wsApply").textContent = "Импорт…";
        try {
          await change({
            op: "project",
            kind: val("Kind"),
            id: p?.id,
            path: val("Path"),
            label: val("Label"),
            owner: val("Kind") !== "configuration" ? val("Parent") : "",
            ...(p?.kind === "externalFolder" ? { version: val("Version") } : {}),
          });
        } finally {
          if (importing) $("wsApply").textContent = "Подключить";
        }
      },
    );
    $("wsKind").disabled = !!p;
    if (!p) $("wsFields").append(buttons());
    $("wsPath").readOnly = !!p;
    $("wsParent").disabled = !owners.length;
    $("wsKind").onchange = () => {
      const external = val("Kind") === "external", extension = val("Kind") === "extension",
        folder = val("Kind") === "externalFolder";
      $("wsPath").closest("label").firstElementChild.textContent = external ? "Объект" : "Папка";
      $("wsPath").placeholder = external ? "Файл .xml, .epf, .erf или папка выгрузки" : folder
        ? "Папка внешних объектов" : "Папка с Configuration.xml";
      $("wsLabel").placeholder = external ? "По имени файла" : "По имени папки";
      if (!p) $("wsPath").nextElementSibling.dataset.browse = external ? "processor" : "folder";
      $("wsParent").parentElement.hidden = !extension && !external && !folder;
      let hint = "Настройки сохраняются в .BetterTools рабочей области. Файлы проекта остаются на месте.";
      if (extension) hint = owners.length
        ? "Расширение использует базы выбранной конфигурации. Привязку можно изменить позже."
        : "Можно работать с исходниками сразу. Когда добавите конфигурацию, выберите её в настройках расширения.";
      if (external) {
        hint = p?.source ? "Открыта XML-копия из " + p.source + ". "
          : "Для .epf и .erf создаётся отдельная XML-копия в папке processors рабочей области. ";
        hint += "При сохранении приложение по умолчанию выбранной конфигурации собирает файл в рабочей области. Путь к сборке указан в панели «Процессы». Без привязки сохраняются только исходники.";
      }
      if (folder) hint = "После сохранения готовые файлы появятся в bin. Без конфигурации используется выбранная платформа без ИБ.";
      $("wsHint").textContent = n?.error || hint;
    };
    $("wsKind").onchange();
    if (!p) $("wsPath").focus();
    else if (kind !== "configuration" && owners.length) $("wsParent").focus();
  }
  return {detail, menuAt, contextSettings, contextGroup, contextProjects, metadataTitle, metadataIcon, adopted, projectSettings,
    originalAction, offerLanguage, borrowTargets, borrow, borrowFormAttribute, borrowMenu, borrowShortcut};
};
