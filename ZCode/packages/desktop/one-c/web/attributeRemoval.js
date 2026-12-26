window.attributeRemoval = (() => {
  const dialog = $("attributeReview"),
    confirm = $("attributeConfirm"),
    cancel = $("attributeCancel");
  const button = $("removeAttribute"),
    limit = 80;
  let request = 0,
    committing = false;

  function available(node) {
    return node?.kind === "Attribute" && !!node.support;
  }
  function object(n) {
    return !!(n?.top && !isForm(n) && n.path && n.support && projects.forPath(n.path)?.schema?.kinds?.[n.kind]);
  }
  function formOwner(n) {
    return n.kind === "Form" ? n.parent?.parent : projects.forPath(n.path)?.cfg;
  }
  function formAction(n) {
    if (!n?.path || !isForm(n) || !n.support || n.exists === false) return;
    const project = projects.forPath(n.path);
    const owner = formOwner(n);
    if (!owner?.support || !project || project.project.kind === "external") return;
    if (n.kind === "CommonForm" ? !n.top || !project.schema.kinds.CommonForm :
      !project.schema.descriptors[owner.kind]?.includes("Form")) return;
    return [tr("Удалить форму…"), "trash-2", () => fromTree(n), false, "Del"];
  }
  function belongs(tab, n) {
    return tab.path === n.path || tab.path.startsWith(n.path.slice(0, -4) + "/");
  }
  function checkClean(n) {
    const cfg = formOwner(n);
    if (
      tabs.some(
        (s) => (belongs(s, n) || s.path === cfg.path) && (s.dirty || s.saving || s.previewing),
      )
    )
      throw Error(isForm(n) ? tr("Сохраните или отмените правки формы и её владельца.") :
        tr("Сохраните или отмените правки объекта и конфигурации перед удалением."));
  }
  function formSelectionAfterRemoval(n) {
    const owner = formOwner(n);
    const card = tabs.find(t => t.mode === "object" && t.path === owner.path);
    const forms = n.parent.children.filter(c => c.kind === n.kind);
    if (card === active && card?.sortForms) forms.sort((a, b) => a.label.localeCompare(b.label, "ru", {numeric:true}));
    const index = forms.indexOf(n);
    const neighbor = forms[index + 1] || forms[index - 1];
    return {owner, card, neighbor, fallback: n.kind === "Form" ? owner : n.parent.parent};
  }
  async function afterFormRemoval(n, project, next, backup) {
    const {owner, card, neighbor, fallback} = next;
    if (card && n.kind === "Form") card.selectedForm = neighbor?.path;
    owner.stamp = "";
    const message = tr("Форма перемещена в архив · {backup}", { backup: (backup) + "" });
    try {
      await window.refreshBorrowedMetadata(project, [owner.path]);
    } catch (err) {
      // The archive already succeeded. Do not offer to submit the same deletion again.
      n.parent.children = n.parent.children.filter(c => c.path !== n.path);
      locate(fallback);
      status(tr("{message} · Обновите навигатор. {message2}", { message: (message) + "", message2: (err.message) + "" }), true);
      return;
    }
    const adjacent = neighbor && walkTree(project.children, c => c.path === neighbor.path);
    const target = adjacent || fallback;
    projects.focus(target);
    locate(target);
    status(message);
  }
  async function archive(t, report) {
    const n = t.n,
      project = projects.forPath(n.path);
    checkClean(n);
    const next = isForm(n) && formSelectionAfterRemoval(n);
    $("attributeProgress").textContent = tr("Повторная проверка ссылок и архивирование…");
    const result = await metadataTools.post("remove-object", {
      path: t.path,
      revision: t.revision,
      reviewToken: report.reviewToken,
      confirmed: true,
    });
    const closed = new Set(tabs.filter((s) => belongs(s, n)).map(ownerTab));
    if (closed.size)
      closeOwners(
        [...closed],
        next?.card || tabs.find((s) => !closed.has(ownerTab(s))),
      );
    if (next) return afterFormRemoval(n, project, next, result.backup);
    const index = n.parent.children.indexOf(n);
    if (index >= 0) n.parent.children.splice(index, 1);
    selected = n.parent;
    project.cfg.stamp = "";
    paint();
    status(tr("Объект перемещён в архив · {backup}", { backup: (result.backup) + "" }));
  }
  function toolbar(t) {
    button.hidden = t.mode !== "object" || t.objectPage !== "Данные";
    button.disabled = !available(t.byId.get(t.ref));
  }

  function drafts(t) {
    const project = projects.forPath(t.path);
    const values = [];
    for (const tab of tabs) {
      if (!tab.dirty || tab === t || projects.forPath(tab.path) !== project) continue;
      const file = tab.path.replace(/^@[^/]+\//, "");
      if (tab.mode === "bsl") values.push({ file, text: tab.model.getValue() });
      else {
        const lines = Object.values(tab.changes || {}).map((v) =>
          typeof v === "string" ? v : JSON.stringify(v),
        );
        for (const step of tab.structure?.formSteps || []) {
          if (step.element) lines.push(...(step.element.dataPaths || [step.element.dataPath]));
        }
        for (const item of [
          ...(tab.structure?.add || []),
          ...Object.values(tab.structure?.types || {}),
        ])
          if (item.reference) lines.push(item.reference);
        if (lines.length) values.push({ file, text: lines.join("\n") });
      }
    }
    return values;
  }

  function close() {
    if (committing) return;
    ++request;
    dialog.close();
    $("attributeList").replaceChildren();
    confirm.onclick = $("attributeNext").onclick = $("attributePrev").onclick = null;
  }
  cancel.onclick = $("attributeClose").onclick = close;
  dialog.oncancel = (e) => {
    e.preventDefault();
    close();
  };

  async function visit(row) {
    try {
      const bsl = row.path.toLowerCase().endsWith(".bsl");
      const mode = bsl ? "bsl" : "xml";
      const draft = tabs.find((t) => t.path === row.path && (row.draft || t.mode === mode));
      if (draft) await activate(draft);
      else {
        const node = await resolveFileNode(row.path);
        if (!node) {
          const project = projects.forPath(row.path);
          await show(
            {
              kind: mode,
              path: row.path,
              parent: project,
              label: row.path.split("/").at(-1),
              workspaceId: project.workspaceId,
            },
            mode,
          );
        } else await show(node, mode);
      }
      if (active?.path === row.path && active.model) jumpLine(row.line, row.column);
    } catch (err) {
      status(err.message, true);
    }
  }

  function render(report, offset) {
    const list = $("attributeList");
    list.replaceChildren();
    list.scrollTop = 0;
    for (const row of report.results) {
      const item = document.createElement("button");
      const category = document.createElement("span");
      category.textContent = (row.draft ? tr("Черновик · ") : "") + tr(row.kind);
      if (row.kind === "По имени") category.className = "possible";
      const excerpt = document.createElement("code");
      excerpt.textContent = row.text;
      if (row.attribute) category.textContent += " · " + row.attribute;
      item.append(category, "   " + row.path + " · " + row.line + ":" + row.column, excerpt);
      item.title = tr("Перейти к месту использования");
      item.onclick = () => {
        if (committing) return;
        close();
        return visit(row);
      };
      list.append(item);
    }
    $("attributeProgress").textContent =
      tr(
        "Проверено файлов XML и BSL — {value}{value2}", { value: (report.files.toLocaleString(document.documentElement.lang)) + "", value2: (report.total
        ? tr(". Совпадений — {total}, из них только по имени — {possible}.", { total: (report.total) + "", possible: (report.possible) + "" })
        : tr(". Совпадений не найдено.")) + "" }
      );
    if (report.typed)
      $("attributeProgress").textContent += tr(" Ссылок в типах реквизитов — {typed}.", { typed: (report.typed) + "" });
    $("attributePaging").hidden = report.total <= limit;
    $("attributePrev").disabled = offset === 0;
    $("attributeNext").disabled = offset + limit >= report.total;
    $("attributePage").textContent =
      tr("{offset}–{offset2} из {total}", { offset: (offset + 1) + "", offset2: (offset + report.results.length) + "", total: (report.total) + "" });
  }

  function review(t, ref, whole = false, search = false) {
    const node = whole ? t.n : t?.byId?.get(ref);
    if (
      (!whole && (!node || (!search && !available(node) && !(node.kind === "TabularSection" && node.support)) || t.mode !== "object" || active !== t)) ||
      t.saving ||
      t.previewing ||
      dialog.open
    )
      return;
    const form = whole && isForm(node);
    const extension = form && projects.forPath(node.path)?.project.kind === "extension";
    const table = node.kind === "TabularSection";
    confirm.hidden = search;
    cancel.textContent = search ? tr("Закрыть") : tr("Отмена");
    $("attributeHeading").textContent = search ? tr("Поиск ссылок на объект") : table ? tr("Удаление табличной части") : form ? tr("Удаление формы") : whole
      ? tr("Удаление объекта конфигурации")
      : tr("Удаление реквизита");
    confirm.textContent = table ? tr("Удалить табличную часть") : form ? tr("Удалить форму") : whole ? tr("Удалить объект") : tr("Удалить реквизит");
    const serial = ++request;
    const doc = t.doc;
    const parent = t.byId?.get(node.parent);
    const name = whole
      ? t.n.label
      : t.n.label + "." + (parent?.kind === "TabularSection" ? parent.name + "." : "") + node.name;
    const { attributeSteps = [], ...draft } = t.structure || {};
    const step = {
      ref,
      changes: { ...t.changes },
      orders: t.orders,
      draft: Object.keys(draft).length ? draft : undefined,
    };
    const other = drafts(t);
    const warning = $("attributeWarning"),
      error = $("attributeError");
    $("attributeName").textContent = whole ? ((form ? formOwner(node) : node.parent).label + " · " + name) : name;
    $("attributeProgress").textContent =
      tr("Проверяю формы, модули, права и другие файлы конфигурации…");
    warning.hidden = error.hidden = $("attributePaging").hidden = true;
    $("attributeList").replaceChildren();
    confirm.disabled = true;
    dialog.showModal();
    cancel.focus();
    function fail(err) {
      if (serial !== request) return;
      confirm.disabled = true;
      $("attributeProgress").textContent = search ? tr("Поиск не выполнен.") : tr("Удаление не выполнено.");
      error.hidden = false;
      error.textContent = err.message;
    }
    async function load(offset = 0, reviewToken) {
      confirm.disabled = true;
      $("attributeNext").disabled = $("attributePrev").disabled = true;
      try {
        const body = reviewToken
          ? { reviewToken }
          : {
              revision: t.revision,
              ref,
              structure: t.structure,
              changes: step.changes,
              orders: step.orders,
              searchOnly: search,
              drafts: other,
            };
        const report = await metadataTools.post(whole ? "object-usage" : "attribute-usage", {
          ...body,
          path: t.path,
          limit,
          offset,
        });
        if (serial !== request) return;
        render(report, offset);
        $("attributeNext").onclick = () => load(offset + limit, report.reviewToken);
        $("attributePrev").onclick = () => load(offset - limit, report.reviewToken);
        if (search) return;
        warning.hidden = false;
        warning.textContent = table
          ? tr("Удалить табличную часть «{name}» со всеми реквизитами? Ссылки останутся. Изменение можно отменить до сохранения.", { name: (name) + "" })
          : form
          ? tr(
            "Удалить форму «{name}»{value}? {value2}Форма, её модуль, ресурсы и копия описания владельца будут сохранены в архиве Removed рабочей области. Ссылки в других файлах останутся.", { name: (name) + "", value: (extension ? tr(" из расширения") : "") + "", value2: (extension && node.extensionOrigin === "borrowed" ? tr("Оригинал в основной конфигурации останется без изменений. ") : "") + "" }
          )
          : whole
          ? tr(
            "Точно удалить объект «{label}» из конфигурации? Его файлы и копия Configuration.xml будут сохранены в архиве Removed рабочей области. Ссылки в других объектах останутся.", { label: (t.n.label) + "" }
          )
          : tr(
            "Точно удалить реквизит «{name}»? {value}Изменение можно отменить до сохранения объекта.",
            { name: (node.name) + "",
              value: (report.total
              ? tr("Ссылки останутся в коде и метаданных. Проверьте их перед сохранением. ")
              : "") + "" }
          );
        confirm.disabled = false;
        confirm.onclick = async () => {
          if (committing || serial !== request) return;
          committing = confirm.disabled = cancel.disabled = $("attributeClose").disabled = true;
          try {
            if (
              (!whole && active !== t) ||
              t.doc !== doc ||
              t.orders !== step.orders ||
              JSON.stringify(t.changes || {}) !== JSON.stringify(step.changes) ||
              JSON.stringify(drafts(t)) !== JSON.stringify(other)
            )
              throw Error(tr("Вкладки изменились. Повторите проверку."));
            if (whole) {
              await archive(t, report);
              committing = false;
              close();
              return;
            }
            const entry = { ...step, reviewToken: report.reviewToken, confirmed: true };
            t.previewing = metadataTools.removeAttribute(t, {
              attributeSteps: [...attributeSteps, entry],
            });
            await t.previewing;
            committing = false;
            close();
            const keys = { name: node.name, undo: ideSettings.commandKey("Ctrl+Z"), save: ideSettings.saveHint() };
            status(table
              ? tr("Табличная часть «{name}» удалена из черновика · {undo} — отменить · {save} — сохранить", keys)
              : tr("Реквизит «{name}» удалён из черновика · {undo} — отменить · {save} — сохранить", keys));
          } catch (err) {
            fail(err);
          } finally {
            t.previewing = null;
            committing = cancel.disabled = $("attributeClose").disabled = false;
          }
        };
      } catch (err) {
        fail(err);
      }
    }
    load().catch(fail);
  }

  async function fromTree(n, search = false) {
    if (object(n) || formAction(n) || search && n.top) {
      try {
        if (!search) checkClean(n);
        const doc = await api("document", n.path);
        review({ n, path: n.path, revision: doc.revision }, null, true, search);
      } catch (err) {
        status(err.message, true);
      }
      return;
    }
    if (!search && !available(n) && !(n.kind === "TabularSection" && n.support)) return;
    const owner = pathOf(n).find((p) => p.path === n.owner);
    if (!owner) return;
    await show(owner, "object", false, n.ref);
    if (active?.n === owner && active.byId?.get(n.ref)?.name === n.label) review(active, n.ref, false, search);
  }
  button.onclick = () => review(active, active.ref);
  $("outline").addEventListener("keydown", (e) => {
    if (active?.mode !== "object" || e.key !== "Delete" || e.repeat) return;
    const ref = e.target.closest("[data-ref]")?.dataset.ref;
    if (!ref) return;
    e.preventDefault();
    review(active, ref);
  });
  $("outline").addEventListener("contextmenu", (e) => {
    const t = active;
    if (t?.mode !== "object" || !t.ready) return;
    const ref = e.target.closest("[data-ref]")?.dataset.ref;
    if (!available(t.byId.get(ref))) return;
    e.preventDefault();
    selectItem(t, ref);
    const menu = $("context"),
      item = document.createElement("button");
    item.innerHTML = icon("trash-2") + esc(tr("Удалить реквизит…"));
    item.onclick = () => {
      menu.hidden = true;
      review(t, ref);
    };
    menu.replaceChildren(item);
    menu.hidden = false;
    menu.style.left = Math.max(0, Math.min(e.clientX, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = Math.max(0, Math.min(e.clientY, innerHeight - menu.offsetHeight - 8)) + "px";
  });
  return { toolbar, fromTree, available, object, formAction, visit, references: n => fromTree(n, true) };
})();
