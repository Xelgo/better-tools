// All metadata entry points resolve the current workspace binding on submission.
window.workspaceActions = ({
  nodes, byId, currentRevision, isConfiguration, linkedExtension, forPath, post, busy,
  appFor, externalName, externalBuild, popup, alertError, modal, field, note, select, val, kinds,
  change, objects, group, currentProject,
}) => {
  function detail(n) {
    const b = appFor(n.project.owner || n.workspaceId)?.base;
    if (n.error) return `<small class="wsMissing">${esc(tr("Недоступен"))}</small>`;
    if (n.project.kind === "external") {
      return "<small>" + externalName(n) + " · " + esc(externalBuild(n.project)) + "</small>";
    }
    if (n.project.kind === "externalFolder") return "<small>" + n.children.length + "</small>";
    if (n.project.kind === "extension" && !n.project.owner) return `<small>${esc(tr("Без конфигурации"))}</small>`;
    return n.project.owner
      ? '<small class="wsBound">↳ ' + esc(byId.get(n.project.owner)?.project.label) + "</small>"
      : b
        ? '<small class="wsBound">&lt;' + esc(b.name) + "&gt;</small>"
        : `<small>${esc(tr("Конфигурация"))}</small>`;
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
        esc(n.label) + (missing ? tr(" · недоступно") : "") + "<br><small>" + esc(n.project.path) +
        "</small></span></label>";
    }).join("");
    modal(tr("Контекст · {label}", { label: (p.label) + "" }),
      (p.kind === "externalFolder" ? note(tr("Выбор заменит настройки контекста всех обработок и отчётов в папке и будет применяться к новым объектам.")) : "") +
      (base ? note(tr("Основная конфигурация · {label}", { label: (base.label) + "" })) +
        (choices || note(tr("Других расширений этой конфигурации в рабочей области нет.")))
        : note(tr("Сначала выберите основную конфигурацию в настройках проекта."))) +
      note(tr("Выбор влияет на анализ BSL и подсказки в коде и запросах. Состав расширений в ИБ не меняется.")) +
      note(tr("При совпадении имён в списках сначала показываются объекты проекта и основной конфигурации.")),
      choices ? tr("Сохранить") : "", () => change({
        op: "projectContext", id: p.id,
        visibleExtensions: [...$("wsFields").querySelectorAll("input:checked")].map(input => input.value),
      }));
  }
  function gitActions(n, e) {
    const p = n.project;
    if (!p.gitRoot) return p.externalFolder ? [] : [
      [tr("Подключить к Git…"), "git-compare", () => projects.connectGit(n), !!n.error || busy()],
    ];
    return [
      [tr("Открыть в Гит"), "git-compare", () => gitTools.select(p.id)],
      [tr("Групповая разработка"), "git-compare", async () => {
        const serial = ++treeRequest;
        const items = await gitTools.commands(p);
        if (serial === treeRequest && selected === n && popup.hidden) menuAt(e, items);
      }, !!n.error, "›"],
    ];
  }
  function menuAt(e, items) {
    e.preventDefault();
    const doc = e.target?.ownerDocument || document;
    const view = doc.defaultView;
    if (popup.ownerDocument !== doc) doc.body.append(popup);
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
    popup.style.left = Math.max(4, Math.min(e.clientX, view.innerWidth - popup.offsetWidth - 6)) + "px";
    popup.style.top = Math.max(4, Math.min(e.clientY, view.innerHeight - popup.offsetHeight - 6)) + "px";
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
      throw Error(tr("Не удалось найти заимствованный объект. Обновите навигатор."));
    if (node.kind !== "bsl") await expand(node);
    if (!current()) return;
    const mode = node.kind === "bsl" ? "bsl" : isForm(node) ? "form" : "object";
    const draft = getDraft(node, mode);
    if (!draft) throw Error(tr("Не удалось открыть заимствованный объект."));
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
      throw Error(tr("Состав проектов изменился. Выберите расширение заново."));
    if (busy() || borrowing.has(id)) throw Error(tr("Дождитесь завершения операции с проектами."));
    const module = request.kind === "bsl";
    const destination = target.project.prefix + request.path.slice(source.project.prefix.length);
    if (tabs.some(t => {
      if (!(t.dirty || t.saving || t.previewing)) return false;
      if (request.typeOnly) return [target.cfg.path, destination, request.path].includes(t.path);
      if (!module)
        return t.n.workspaceId === id || t.path === request.path || t.path?.startsWith(request.path.slice(0, -4) + "/");
      if (t.n.workspaceId !== id) return false;
      if (t.mode === "bsl") return t.path === destination &&
        (t.saving || (t.revision?.startsWith("missing:") && !destination.endsWith("/Ext/Form/Module.bsl")));
      return t.path === target.cfg.path || destination.startsWith(t.path.slice(0, -4) + "/");
    }))
      throw Error(tr("Сначала сохраните изменения объекта и расширения."));
    const follow = !request.ref && !request.formAttribute && !request.typeOnly && request.kind !== "Language";
    const serial = treeRequest;
    borrowing.add(id);
    try {
      const result = await post({...request, id, mainAttribute});
      if (byId.get(id) !== target) return;
      await window.refreshBorrowedMetadata(target, result.paths, follow || request.typeOnly ? result.path : null, request.typeOnly);
      const draft = follow && await openBorrowed(request, result, target, serial);
      if (module && draft) {
        // 旧版表单布局未更新时只跳过拦截器，模块照常打开并显示警告。
        if (handler && !result.formWarning) moduleBorrow.insert(draft, handler, result.prefix);
        const focus = () => { if (active === draft) editor.focus(); };
        if ($("wsDialog").open) $("wsDialog").addEventListener("close", focus, {once:true});
        else focus();
      }
      if (request.kind === "Language" && active?.n.workspaceId === id && active.borrowWarning) return result;
      const title = request.formAttribute || request.name;
      const tab = draft || tabs.find(t => t.mode === (module ? "bsl" : "form") && t.n.path === destination);
      borrowStatus(tab, result, (result.created ? tr("Добавлено в расширение") : tr("Уже в расширении")) +
        " «" + target.project.label + "» · " + title + (draft?.dirty ? tr(" · {value} для сохранения", { value: (ideSettings.saveHint()) + "" }) : ""));
      return result;
    } finally {
      borrowing.delete(id);
    }
  }
  /** Only a click on a finding of the check opens this window. A save or an adoption never does. */
  function offerLanguage(target, warning) {
    if (!target || $("wsDialog").open) return;
    const source = byId.get(target.project.owner);
    const language = source && objects("Language", source).find(n => n.label === warning.name);
    if (!language) return status(warning.message, true);
    const request = {op:"borrow", revision:currentRevision(), path:language.path, kind:"Language", name:language.label};
    modal(tr("Добавить язык в расширение"), note(warning.message), tr("Добавить язык"),
      () => submitBorrow(request, target.workspaceId));
  }
  function borrowType(node, id) {
    return submitBorrow({op:"borrow", revision:currentRevision(), path:node.path, kind:node.kind,
      name:node.label, typeOnly:true}, id);
  }
  async function borrowFormAttribute(t, formAttribute, mainAttribute = "") {
    const target = byId.get(t.n.workspaceId);
    const source = byId.get(target?.project.owner);
    if (!source || source.error || !isForm(t.n) || t.dirty || t.saving || t.previewing)
      throw Error(tr("Проверьте привязку и сохраните изменения формы."));
    const path = source.project.prefix + t.n.path.slice(target.project.prefix.length);
    return submitBorrow({op:"borrow", revision:currentRevision(), path, kind:t.n.kind, name:t.n.label, formAttribute},
      target.workspaceId, mainAttribute);
  }
  // 过程属于模块文件，表单随同一个请求一起采用。
  function moduleTarget(n) {
    if (!isForm(n)) return {path: n.owner || n.path, label: n.label};
    const child = n.children?.find(c => c.kind === "bsl" && c.path);
    return {path: child?.path || n.path.replace(/\.xml$/, "/Ext/Form/Module.bsl"),
      label: child?.label || tr("Модуль формы")};
  }
  // 确认“Тип вызова”时必须是用户看到的那段源码，否则会把旧的过程体写进扩展。
  async function sameSource(n, module, method) {
    if (n.kind === "bsl") return active?.n === n && !!active.model && active.model.getVersionId() === method.version;
    if (method.revision !== undefined) return (await api("document", module.path)).revision === method.revision;
    const tab = tabs.find(t => t.mode === "bsl" && t.path === module.path);
    return !!tab?.model && tab.model.getVersionId() === method.version;
  }
  function borrow(n, method, fresh) {
    const targets = borrowTargets(n);
    if (!targets.length) return status(tr("Подключите расширение к этой конфигурации в настройках проекта."), true);
    const revision = currentRevision();
    const module = method || n.kind === "bsl" ? moduleTarget(n) : null;
    const path = module ? module.path : n.owner || n.path;
    const request = { op:"borrow", revision, path, ref:module ? "" : n.ref || "",
      kind:module ? "bsl" : n.kind, name:module ? module.label : n.label };
    const first = targets[0].workspaceId;
    const multiple = targets.length > 1;
    if (!multiple && !method) return submitBorrow(request, first).catch(alertError);
    const choice = multiple ? select(tr("Расширение"), "BorrowTarget",
      targets.map(p => [p.workspaceId, p.project.label]), first) : "";
    const serial = treeRequest;
    modal(method ? tr("Тип вызова") : tr("Добавить в расширение"),
      note(method ? tr(method.kind) + " " + method.name : n.label) + choice +
      (method ? formBindings.callFields({methodKind: method.kind}) : ""),
      method ? tr("ОК") : tr("Добавить"), async () => {
        if (fresh && !fresh()) throw Error(tr("Форма изменилась. Повторите действие."));
        if ((n.kind === "bsl" && treeRequest !== serial) || (method && !await sameSource(n, module, method)))
          throw Error(tr("Исходный модуль изменился. Повторите команду."));
        const handler = method && {...method, call: $("wsFields").querySelector('input[name="callType"]:checked').value};
        return submitBorrow(request, multiple ? val("BorrowTarget") : first, undefined, handler);
      });
  }
  /** 构造器中所选处理器的过程，与模块编辑器光标处得到的描述相同。 */
  async function designerMethod(t, handler) {
    const name = String(handler || "").trim().split(".").pop();
    const path = moduleTarget(t.n).path;
    if (!name || !path) return;
    const tab = tabs.find(x => x.mode === "bsl" && x.path === path);
    let method;
    if (tab) {
      await ensureLoaded(tab);
      method = tab.model && moduleBorrow.named(tab.model, name);
    } else {
      const [doc] = await Promise.all([api("document", path), window.editorReady]);
      const model = monaco.editor.createModel(doc.text || "", "bsl");
      try { method = moduleBorrow.named(model, name); } finally { model.dispose(); }
      if (method) method = {...method, revision: doc.revision};
    }
    // 过程不存在就没有可插入的内容，不能悄悄只采用表单。
    if (!method) {
      status(tr("Процедура «{name}» не обнаружена в модуле формы.", { name: (name) + "" }), true);
      return null;
    }
    return method;
  }
  // 采用表单和插入所选过程的拦截器是同一个动作。
  let handlerRequest = 0;
  async function borrowHandler(t, handler) {
    const call = ++handlerRequest;
    if (!String(handler || "").trim()) return borrow(t.n);
    const serial = treeRequest;
    const node = t.n, doc = t.doc;
    // 更换绑定会替换文档，但标签页和节点不变。
    const fresh = () => active === t && t.n === node && t.doc === doc && treeRequest === serial;
    const method = await designerMethod(t, handler);
    // 后一次命令取代仍在读取模块的前一次命令。
    if (method === null || call !== handlerRequest) return;
    // 读模块期间可能切换表单或刷新树，打开窗口前再核对一次。
    if (!fresh()) throw Error(tr("Форма изменилась. Повторите действие."));
    return borrow(node, method, fresh);
  }
  function adopted(n) {
    return n?.extensionOrigin === "borrowed" && n.kind !== "group" && !!(n.owner || n.path) &&
      forPath(n.owner || n.path)?.project.kind === "extension";
  }
  function metadataLabel(n) {
    return !n.project && ["group", "bsl", "xml", "predefined", "exchange", "xdto"].includes(n.kind) ? tr(n.label) : n.label;
  }
  function metadataTitle(n, support) {
    const config = n.kind === "Configuration" ? n.parent.data : null;
    const title = config && config.title !== n.label ? config.title : "";
    return [metadataLabel(n), title, config?.version, config?.vendor, supportEditor.label(support),
      config?.delivery.error, n.tip].filter(Boolean).join("\n");
  }
  function metadataIcon(n, glyph = n, cls = "") {
    const image = nodeIcon(glyph, cls);
    return adopted(n) ? borrowedIcon(image, tr("Заимствовано из основной конфигурации")) : image;
  }
  async function resolveOriginal(n) {
    const serial = ++treeRequest;
    const path = n.owner || n.path;
    const result = await post({op:"original", path, ref:n.ref || "", kind:n.kind, name:n.label});
    if (serial !== treeRequest) return;
    const owner = await resolveFileNode(result.path);
    if (!owner || owner.workspaceId !== result.project || !isConfiguration(owner) ||
        forPath(path)?.project.owner !== result.project)
      throw Error(tr("Проверьте привязку расширения и доступность основной конфигурации."));
    if (result.ref && !owner.children) await expand(owner);
    if (serial !== treeRequest) return;
    const target = result.ref ? walkTree(owner.children || [], child =>
      child.owner === result.path && child.ref === result.ref) : owner;
    if (!target || target.kind !== result.kind || target.label !== result.name ||
        (target.supportId && result.uuid && target.supportId !== result.uuid))
      throw Error(tr("Исходный объект изменился. Обновите навигатор и повторите переход."));
    return target;
  }
  async function openOriginal(n) {
    const target = await resolveOriginal(n);
    if (target) await showInTree(target, true);
  }
  function originalAction(n) {
    if (!adopted(n)) return;
    const source = byId.get(forPath(n.owner || n.path).project.owner);
    if (!source || source.error || !isConfiguration(source)) return;
    return [tr("Перейти к оригиналу"), "external-link", () => openOriginal(n).catch(alertError)];
  }
  function borrowMenu(e, n, selectRow, extra = []) {
    const action = originalAction(n) || (borrowTargets(n).length &&
      [tr("Добавить в расширение"), "file-plus", () => borrow(n), false, "Alt+Shift+F2"]);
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
    const folderSettings = kind === "externalFolder";
    const savedApplication = p?.buildApplicationId || "";
    const owners = data.projects
      .filter((x) => x.kind === "configuration")
      .map((x) => [x.id, x.label + " · " + x.path]);
    modal(
      p ? tr("Настройки проекта") : tr("Подключить проект"),
      select(
        tr("Вид"),
        "Kind",
        Object.entries(kinds).map(([key, [name]]) => [key, name]),
        kind,
      ) +
        field(tr("Папка"), "Path", p?.path, p ? "" : "folder", tr("Папка с Configuration.xml")) +
        field(tr("Название"), "Label", p?.label, "", tr("По имени папки")) +
        select(tr("Конфигурация"), "Parent", [["", tr("Без конфигурации")], ...owners],
          p ? p.owner : owner?.workspaceId || owners[0]?.[0] || "") +
        (folderSettings ? select(tr("Приложение сборки"), "BuildApplication", [], "") +
          select(tr("Платформа 1С"), "Version", [...new Set([p.version, ...data.versions])].map(v => [v, v]), p.version) : "") +
        '<p id="wsHint"></p>',
      p ? tr("Сохранить") : tr("Подключить"),
      async () => {
        const importing = !p && val("Kind") === "external" && /\.e[pr]f$/i.test(val("Path"));
        if (importing) $("wsApply").textContent = tr("Импорт…");
        try {
          await change({
            op: "project",
            kind: val("Kind"),
            id: p?.id,
            path: val("Path"),
            label: val("Label"),
            owner: val("Kind") !== "configuration" ? val("Parent") : "",
            ...(folderSettings ? { version: val("Version") } : {}),
            ...(folderSettings && val("BuildApplication") !== savedApplication ? { applicationId: val("BuildApplication") } : {}),
          });
        } finally {
          if (importing) $("wsApply").textContent = tr("Подключить");
        }
      },
    );
    $("wsKind").disabled = !!p;
    if (!p) $("wsFields").append(buttons());
    $("wsPath").readOnly = !!p;
    $("wsParent").disabled = !owners.length;
    if (folderSettings) {
      const input = $("wsBuildApplication");
      function applications(selected) {
        const parent = val("Parent");
        const items = data.apps.filter(app => app.owner === parent);
        const available = new Set(items.map(app => app.id));
        if (selected && !available.has(selected)) selected = savedApplication;
        input.replaceChildren(new Option(tr("По умолчанию"), ""), ...items.map(app => new Option(app.base.name, app.id)));
        if (selected && !available.has(selected)) {
          const unavailable = new Option(tr("Недоступное приложение сборки"), selected);
          unavailable.disabled = true;
          input.add(unavailable);
        }
        input.value = selected;
      }
      applications(savedApplication);
      $("wsParent").addEventListener("change", () => applications(input.value));
    }
    $("wsKind").onchange = () => {
      const external = val("Kind") === "external", extension = val("Kind") === "extension",
        folder = val("Kind") === "externalFolder";
      $("wsPath").closest("label").firstElementChild.textContent = external ? tr("Объект") : tr("Папка");
      $("wsPath").placeholder = external ? tr("Файл .xml, .epf, .erf или папка выгрузки") : folder
        ? tr("Папка внешних объектов") : tr("Папка с Configuration.xml");
      $("wsLabel").placeholder = external ? tr("По имени файла") : tr("По имени папки");
      if (!p) $("wsPath").nextElementSibling.dataset.browse = external ? "processor" : "folder";
      $("wsParent").parentElement.hidden = !extension && !external && !folder;
      let hint = tr("Настройки сохраняются в .BetterTools рабочей области. Файлы проекта остаются на месте.");
      if (extension) hint = owners.length
        ? tr("Расширение использует базы выбранной конфигурации. Привязку можно изменить позже.")
        : tr("Можно работать с исходниками сразу. Когда добавите конфигурацию, выберите её в настройках расширения.");
      if (external) {
        hint = p?.source ? tr("Открыта XML-копия из {source}. ", { source: p.source })
          : tr("Для .epf и .erf создаётся отдельная XML-копия в папке processors рабочей области. ");
        hint += tr("При сохранении приложение по умолчанию выбранной конфигурации собирает файл в рабочей области. Путь к сборке указан в панели «Процессы». Без привязки сохраняются только исходники.");
      }
      if (folder) hint = tr("После сохранения готовые файлы появятся в bin. Без конфигурации используется выбранная платформа без ИБ.");
      $("wsHint").textContent = n?.error || hint;
    };
    $("wsKind").onchange();
    if (!p) $("wsPath").focus();
    else if (kind !== "configuration" && owners.length) $("wsParent").focus();
  }
  return {detail, menuAt, gitActions, contextSettings, contextGroup, contextProjects, metadataLabel, metadataTitle, metadataIcon, adopted, projectSettings,
    originalAction, resolveOriginal, offerLanguage, borrowTargets, borrow, borrowType, borrowFormAttribute, borrowMenu, borrowShortcut,
    borrowHandler};
};
