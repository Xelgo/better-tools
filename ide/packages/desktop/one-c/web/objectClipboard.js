// The navigator and F9 share a preview of the complete write, including the owner.
window.objectClipboard = (() => {
  const mime = "web application/x-bettertools-objects";
  const part = n => ["Form","Template","Command"].includes(n?.kind);
  const top = n => !!(n?.top && n.path?.endsWith(".xml") && n.kind !== "group");
  const parent = n => n.parent?.parent;
  const container = n => top(n) ? pathOf(n)[0].cfg : part(n) ? parent(n) : null;
  const post = body => metadataTools.post("objects", body);
  const undo = new Map();

  function saved(paths) {
    if (tabs.some(t => (t.dirty || t.saving || t.previewing) && paths.some(p =>
      t.path === p || t.path?.startsWith(p.slice(0,-4) + "/"))))
      throw Error(tr("Сначала сохраните изменения объекта и его файлов."));
  }

  async function snapshot(n, selection) {
    const owner = container(n);
    const list = [];
    walkTree(top(n) ? pathOf(n)[0].children : owner.children, item => {
      if (selection ? selection.has(item) : n === item) list.push(item);
    });
    if (list.length !== (selection?.size || 1)) throw Error(tr("Выберите объекты заново."));
    saved([owner.path, ...list.map(item => item.path || item.owner)]);
    const items = list.map(({kind, label}) => ({kind, name:label}));
    const {text, paste} = await post({op:"copy", path:owner.path, items});
    return {text, data:paste, count:items.length};
  }

  // locate clears the filter. Do not discard a search or selection made during the write or tree refresh.
  function trackNavigation() {
    const request = treeRequest, query = filter.value;
    return () => request === treeRequest && query === filter.value;
  }

  async function revert(project) {
    const unchanged = trackNavigation(), activation = activationRequest;
    const {token, path, paths} = undo.get(project);
    saved(paths);
    await post({op:"undo", path, token});
    undo.delete(project);
    const closed = tabs.filter(t => t.path !== path && paths.includes(t.path) && !t.dirty && !t.saving).map(ownerTab);
    if (closed.length) {
      // A deferred tab selected during undo may still be loading while the copy is active.
      const next = activation === activationRequest && closed.includes(ownerTab(active)) && $("gitDiff").hidden
        ? tabBar.nextAfterClose(closed) : undefined;
      closeOwners(closed, next, { preserveNavigation: true });
    }
    await window.refreshBorrowedMetadata(project, [path]);
    if (unchanged()) locate(project.byPath.get(path) || project);
    status(tr("Вставка отменена"));
  }

  function target(n, project) {
    if (n.project || n.kind === "Configuration") return project.cfg;
    if (part(n)) return parent(n);
    if (n.kind === "group") return n.parent?.path ? n.parent : project.cfg;
    return n;
  }

  async function preview(n, paste, duplicate = false) {
    const project = pathOf(n)[0];
    const path = duplicate ? container(n).path : target(n, project).path;
    const group = n.kind === "group" && !n.project && n.type !== "General" ? n.type : undefined;
    const request = duplicate ? {path, duplicate:{kind:n.kind, name:n.label}} : {path, paste, group};
    const serial = treeRequest;
    let plan = await post({...request, op:"preview"});
    // 旧预览不能替换新窗口的内容和提交操作。
    if (serial !== treeRequest || $("wsDialog").open) return;
    saved([plan.path]);
    const blocked = plan.blocked.length > 0;
    const note = `<p>${esc(tr("Подсистемы, права ролей и планы обмена останутся без изменений."))}</p>`;
    const field = duplicate && !blocked ? `<label>${esc(tr("Имя копии"))}<input id="treeCopyName" required maxlength="80" value="` +
      esc(plan.names[0]) + '"></label>' : '<div style="overflow-wrap:anywhere"><b>' +
      esc(duplicate ? n.label : plan.names.join(", ")) + "</b></div>";
    const missing = [...new Set([...plan.missing, ...plan.blocked])];
    const warning = blocked ? tr("Вставка невозможна.") :
      tr("В проекте нет этих объектов. При вставке IDE уберёт ссылки на них.");
    const columns = !blocked && plan.removedColumns.length ?
      `<p class="warning">${esc(tr("В копию не войдут графы без ссылок"))}</p><ul class="wsUnsaved">` +
      plan.removedColumns.map(value => "<li>" + esc(value) + "</li>").join("") + "</ul>" : "";
    const details = missing.length ? '<p class="warning">' + esc(warning) + '</p><ul class="wsUnsaved">' +
      missing.map(value => "<li>" + esc(value) + "</li>").join("") + "</ul>" : "";
    const button = missing.length ? tr("Вставить без них") : duplicate ? tr("Скопировать") : tr("Вставить");
    const address = !blocked && plan.publication ? '<p id="copyPublication" style="overflow-wrap:anywhere">' + esc(plan.publication) + "</p>" : "";
    const title = duplicate ? tr("Скопировать · {label}", { label: project.label }) : tr("Вставить · {label}", { label: project.label });
    projects.modal(title, field + address + columns + details + (blocked ? "" : note),
      blocked ? "" : button, async () => {
        if (blocked) return false;
        if (duplicate) request.name = $("treeCopyName").value.trim();
        if (duplicate && request.name !== plan.names[0]) {
          const next = await post({...request, op:"preview"});
          if (next.blocked.length || JSON.stringify(next.missing) !== JSON.stringify(plan.missing))
            throw Error(tr("Ссылки изменились. Повторите копирование."));
          plan = next;
          if (address) {
            $("copyPublication").textContent = plan.publication;
            $("wsApply").textContent = tr("Подтвердить копирование");
            return false;
          }
        }
        saved([plan.path]);
        const unchanged = trackNavigation();
        const result = await post({...request, op:"paste", digest:plan.digest});
        undo.set(project, result);
        $("wsDialog").close();
        await window.refreshBorrowedMetadata(project, [result.path]);
        const owner = project.byPath.get(result.path);
        if (owner && owner !== project.cfg && !owner.children) await expand(owner);
        const node = walkTree(owner === project.cfg ? project.children : owner?.children || [], item =>
          item.label === result.names[0] && (result.paths.includes(item.path) ||
          item.kind === "Command" && item.owner === result.path));
        if (node && unchanged()) { locate(node); reveal(); }
        status(tr("Вставлено объектов — {count}. Отменить вставку можно в меню проекта.", { count: result.names.length }));
      });
    if (address) $("treeCopyName").oninput = () => {
      const changed = $("treeCopyName").value.trim() !== plan.names[0];
      $("copyPublication").textContent = changed ? "" : plan.publication;
      $("wsApply").textContent = changed ? tr("Проверить адрес") : button;
    };
    if (duplicate && !blocked) $("treeCopyName").select();
  }

  async function paste(n, fallback) {
    const request = treeRequest;
    const busy = fallback?.busy();
    const data = await ideClipboard.read(mime, fallback ? null : tr("Скопируйте объект в IDE."));
    if (request !== treeRequest) return;
    if (data === undefined && fallback) return fallback.paste(busy);
    return preview(n, data);
  }

  function transfer(project, n, incoming) {
    const title = incoming ? tr("Скопировать в конфигурацию…") : tr("Скопировать в проект внешних отчётов и обработок…");
    const targets = incoming ?
      projects.nodes.filter(p => p.project.kind === "configuration" && p.cfg && !p.data.delivery.locked) :
      projects.roots.filter(p => p.project.kind === "externalFolder" && (!p.project.owner || p.project.owner === project.workspaceId));
    const choices = targets.map(p => [p.workspaceId, p.label + " · " + p.project.path]);
    if (!incoming) choices.push(["", tr("Новый внешний проект в отдельной папке")]);
    const request = {path:n.path, target:incoming ? project.project.owner : targets[0]?.workspaceId};
    const source = "<p>" + esc(project.label) + " · " + esc(n.label) + "</p>";
    const section = (label, rows, warning = false) => rows.length ?
      '<p class="' + (warning ? "warning" : "") + '">' + esc(label) + '</p><ul class="wsUnsaved">' +
      rows.map(row => "<li>" + esc(row) + "</li>").join("") + "</ul>" : "";
    function choose() {
      if (!choices.length) {
        projects.modal(title, "<p>" + esc(tr("Подключите доступную для изменения конфигурацию.")) + "</p>", "", () => false);
        return;
      }
      projects.modal(title, source +
        projects.select(tr("Целевой проект"), "CopyTarget", choices, request.target) +
        (incoming ? "" : projects.field(tr("Родительская папка"), "CopyFolder", request.folder, "folder")) +
        projects.field(tr("Имя копии"), "CopyName", request.name, "", n.label) +
        "<p>" + esc(tr("Если оставить имя пустым, IDE предложит свободное имя.")) + "</p>",
      tr("Далее"), async () => {
        request.target = $("wsCopyTarget").value;
        request.name = $("wsCopyName").value.trim() || undefined;
        request.folder = incoming || request.target ? undefined : $("wsCopyFolder").value.trim();
        const target = targets.find(p => p.workspaceId === request.target);
        const paths = [n.path, incoming ? target.cfg.path : project.cfg.path];
        saved(paths);
        const field = $("wsCopyName");
        const plan = await projects.post({...request, op:"previewObjectCopy"});
        if (!field.isConnected || !$("wsDialog").open) return false;
        const blocked = plan.blocked.length > 0;
        const warning = plan.omitted.length || plan.calls.length || plan.missing.length;
        const label = target ? target.label + " · " : "";
        projects.modal(title, source + '<b style="overflow-wrap:anywhere">' +
          esc(label + plan.names[0]) + "</b><p>" + esc(plan.destination) + "</p>" +
          section(tr("Не удалось перенести. Копирование недоступно."), plan.blocked, true) +
          section(tr("Эти свойства не войдут в копию"), plan.omitted, true) +
          section(tr("В проекте нет этих объектов. При вставке IDE уберёт ссылки на них."), plan.missing, true) +
          section(tr("Возможные вызовы отсутствующих общих модулей. Проверьте код вручную."), plan.calls, true) +
          section(tr("Состав копии"), plan.items) +
          "<p>" + esc(tr("Модули копируются без изменений. Проверьте обращения к объектам по имени.")) + "</p>",
        blocked ? "" : warning ? tr("Скопировать с предупреждениями") : tr("Скопировать"), async () => {
          if (blocked) return false;
          saved(paths);
          const unchanged = trackNavigation();
          const result = await projects.post({...request, op:"copyObject", digest:plan.digest});
          $("wsDialog").close();
          if (incoming) {
            undo.set(target, result);
            await window.refreshBorrowedMetadata(target, [result.path]);
            const node = target.byPath.get(result.destination);
            if (node && unchanged()) { locate(node); reveal(); }
          } else await projects.syncWorkspace({...result, refresh:true});
          status(tr("Создана копия «{name}»", {name:plan.names[0]}));
        }, choose);
        return false;
      });
      if (!incoming) {
        const target = $("wsCopyTarget"), row = $("wsCopyFolder").closest("label");
        target.onchange = () => { row.hidden = !!target.value; };
        target.onchange();
      }
    }
    return [title, "files", choose];
  }

  function actions(n, selection, fallback) {
    const project = pathOf(n)[0];
    if (!project?.cfg) return [];
    if (project.project?.kind === "external")
      return n === project || n === project.cfg ? [transfer(project, project.cfg, true)] : [];
    const group = n.kind === "group" && (n.project || project.schema.kinds[n.type] || ["Form","Template","Command","General","Queue"].includes(n.type));
    if (!group && !container(n) && n.kind !== "Configuration" && !["Table","Cube","DimensionTable"].includes(n.kind)) return [];
    const items = [];
    if (container(n))
      items.push([tr("Копировать"),"copy",() => ideClipboard.copy(mime,snapshot(n,selection)),false,ideSettings.commandKey("Ctrl+C")]);
    items.push([tr("Вставить"),"clipboard-paste",() => paste(n,fallback),false,ideSettings.commandKey("Ctrl+V")]);
    if (top(n) && project.project?.kind === "configuration" && ["Report", "DataProcessor"].includes(n.kind) && !(selection?.size > 1))
      items.push(transfer(project, n, false));
    if (undo.has(project)) items.push([tr("Отменить вставку"),"undo-2",() => revert(project)]);
    return items;
  }

  async function duplicate(n) {
    saved([container(n).path, n.path || n.owner]);
    return preview(n, null, true);
  }
  return {actions, container, duplicate};
})();
