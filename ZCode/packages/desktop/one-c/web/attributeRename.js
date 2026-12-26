window.attributeRename = (() => {
  const kinds = ["Attribute", "TabularSection", "Dimension", "Resource"];
  const post = body => projects.post(body, "rename-attribute");

  function available(owner, node) {
    return owner?.top && kinds.includes(node.kind) && projects.isConfiguration(owner);
  }

  function field(t, node, row, help) {
    if (t.mode !== "object" || !available(t.n, node) || !node.parent || !node.support || !t.support) return false;
    const button = document.createElement("button");
    button.textContent = node.name;
    button.title = "Переименовать";
    button.insertAdjacentHTML("beforeend", icon("pencil"));
    button.onclick = () => open(t, node);
    row.append(button);
    row.onfocusin = row.onpointerenter = () => help.textContent = "Имя · Переименовать";
    return true;
  }

  async function fromTree(n, owner) {
    const t = await treeOperations.card(n, owner);
    open(t, t.byId.get(n.ref));
  }

  async function checkDrafts(ids) {
    const drafts = new Set([...(await allDrafts()), ...draftPaths()]);
    const names = [...drafts].filter(path => ids.includes(projects.forPath(path)?.workspaceId));
    if (names.length) throw Error("Сначала сохраните или отмените правки. " + names.map(path => projects.displayPath(path)).join(", "));
  }

  function open(t, node, name = node.name) {
    const target = {projectId:t.n.workspaceId, fqn:t.n.kind + "." + t.n.label, revision:t.revision,
      member:node.name, ref:node.id};
    projects.modal("Переименовать · " + t.n.label + "." + node.name,
      '<label class="wsField">Новое имя<input id="renameField" required maxlength="80"></label>' +
      '<p id="renameHint">Сначала проверьте места замены в конфигурации и её расширениях.</p>',
      "Показать места", async () => {
        const newName = $("renameField").value.trim();
        if (t.saving || t.previewing || t.dirty || t.revision !== target.revision)
          throw Error("Сохраните изменения и откройте карточку заново. " + projects.displayPath(t.path));
        $("renameHint").textContent = "Идёт поиск…";
        try {
          const plan = await post({op:"preview", ...target, newName});
          review(plan, node.name, newName, () => open(t, node, newName));
        } finally {
          if ($("renameHint")) $("renameHint").textContent = "";
        }
      });
    $("renameField").value = name;
    $("renameField").select();
  }

  function place(row) {
    const label = [projects.displayPath(row.path), row.line + ":" + row.column, row.note || row.kind, row.locked]
      .filter(Boolean).join(" · ");
    const check = row.required ? icon(row.locked ? "lock" : "check") :
      '<input type="checkbox" value="' + row.id + '"' + (row.checked ? " checked" : "") + (row.locked ? " disabled" : "") + ">";
    const {text, at, match} = row;
    const left = text.slice(0, at), right = text.slice(at + match.length);
    const value = row.required && row.kind !== "тип табличной части";
    return '<label class="renamePlace">' + check + '<span><small' + (row.locked ? ' class="warning"' : "") + ">" +
      esc(label) + "</small><code>" + esc(value ? left.slice(left.lastIndexOf(">") + 1) : left) + "<mark>" + esc(match) + "</mark>" +
      esc(value ? right.split("<", 1)[0] : right) + "</code></span></label>";
  }

  function review(plan, name, newName, back) {
    const groups = ["Будут изменены", "Код и запросы", "Возможно"];
    const boxes = groups.map((title, index) => {
      const rows = plan.rows.filter(row => (row.required ? 0 : row.note ? 2 : 1) === index);
      return rows.length ? "<details open><summary>" + title + " · " + rows.length + "</summary>" +
        rows.map(place).join("") + "</details>" : "";
    }).join("");
    const title = name + " → " + newName;
    projects.modal(title, '<div id="renamePlaces">' + boxes + "</div>",
      plan.blocked ? "" : "Переименовать", async () => {
        if (plan.blocked) throw Error(plan.blocked);
        await checkDrafts(plan.projects);
        const selected = [...$("renamePlaces").querySelectorAll("input:checked")].map(el => Number(el.value));
        const result = await post({op:"apply", token:plan.token, selected});
        $("reload").click();
        projects.modal(title, "<p>Изменено файлов — " + result.files + ". UUID сохранён.</p>",
          "Отменить переименование", async () => {
            await checkDrafts(plan.projects);
            await post({op:"undo", token:result.token, project:result.project});
            $("reload").click();
            status("Переименование отменено.");
          });
        $("wsCancel").textContent = "Закрыть";
        $("wsCancel").focus();
      }, back);
    $("wsError").textContent = plan.blocked;
  }

  return {available, field, fromTree};
})();
