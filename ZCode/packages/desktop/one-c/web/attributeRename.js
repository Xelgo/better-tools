window.attributeRename = (() => {
  const kinds = ["Attribute", "TabularSection", "Dimension", "Resource"];
  const post = body => projects.post(body, "rename-attribute");
  const excluded = "Поиск пропускает внешние обработки и отчёты, параметры макетов, обычные формы, " +
    "защищённые модули без текста и имена, собранные из частей.";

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
    let searchId, stopped;
    async function progress() {
      const key = searchId;
      try {
        const {scanned, files} = await post({op:"progress", searchId:key, stop:stopped});
        if (key === searchId && !stopped && files)
          $("renameHint").textContent = "Проверено файлов " + scanned + " из " + files;
      } catch (err) {
        if (key === searchId) $("renameHint").textContent = err.message;
      }
    }
    projects.modal("Переименовать · " + t.n.label + "." + node.name,
      '<label class="wsField">Новое имя<input id="renameField" required maxlength="80"></label>' +
      '<p id="renameHint">Проверьте места замены в конфигурации и её расширениях.</p><p>' + excluded + "</p>",
      "Показать места", async () => {
        const newName = $("renameField").value.trim();
        if (t.saving || t.previewing || t.dirty || t.revision !== target.revision)
          throw Error("Сохраните изменения и откройте карточку заново. " + projects.displayPath(t.path));
        searchId = crypto.randomUUID();
        stopped = false;
        $("wsCancel").textContent = "Остановить";
        $("renameHint").textContent = "Идёт поиск…";
        const timer = setInterval(progress, 500);
        try {
          const plan = await post({op:"preview", ...target, newName, searchId});
          if (stopped) throw Error("Поиск остановлен.");
          review(plan, node.name, newName, () => open(t, node, newName));
        } finally {
          clearInterval(timer);
          searchId = null;
          $("wsCancel").textContent = "Отмена";
          if ($("renameHint")) $("renameHint").textContent = "";
        }
      }, null, () => {
        stopped = true;
        $("wsCancel").disabled = true;
        $("renameHint").textContent = "Останавливаем поиск…";
        void progress();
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
    const left = text.slice(0, at), right = text.slice(at + match.length + (row.locked ? 0 : row.tail?.length || 0));
    const value = row.required && row.kind !== "тип табличной части";
    return '<label class="renamePlace">' + check + '<span><small' + (row.locked ? ' class="warning"' : "") + ">" +
      esc(label) + "</small><code>" + esc(value ? left.slice(left.lastIndexOf(">") + 1) : left) + "<mark>" +
      esc(row.locked ? match : row.replacement) + "</mark>" +
      esc(value ? right.split("<", 1)[0] : right) + "</code></span></label>";
  }

  function list(rows) {
    const groups = ["Будут изменены", "Код и запросы", "Возможно"];
    const box = $("renamePlaces");
    function draw() {
      const filter = $("renameFilter").value.toLowerCase().trim();
      const parts = groups.map(() => []);
      for (const row of rows) {
        if (!filter || [row.path, row.text, row.note, row.kind, row.replacement].some(s => s?.toLowerCase().includes(filter)))
          parts[row.required ? 0 : row.note ? 2 : 1].push(row);
      }
      box.replaceChildren();
      box.scrollTop = 0;
      for (const [index, part] of parts.entries()) {
        if (!part.length) continue;
        const section = document.createElement("details");
        section.open = true;
        section.innerHTML = "<summary>" + groups[index] + " · " + part.length + "</summary>";
        const more = document.createElement("button");
        more.type = "button";
        more.textContent = "Показать ещё";
        section.append(more);
        let first = 0;
        function append() {
          more.insertAdjacentHTML("beforebegin", part.slice(first, first + 100).map(place).join(""));
          first += 100;
          more.hidden = first >= part.length;
        }
        more.onclick = append;
        append();
        box.append(section);
      }
      if (!box.childElementCount) box.textContent = "Нет совпадений";
    }
    box.onchange = e => { rows[Number(e.target.value)].checked = e.target.checked; };
    $("renameFilter").oninput = draw;
    $("renameFilter").onkeydown = e => { if (e.key === "Enter") e.preventDefault(); };
    $("renameClear").onclick = () => {
      for (const row of rows) if (!row.required) row.checked = false;
      draw();
    };
    draw();
  }

  function review(plan, name, newName, back) {
    const title = name + " → " + newName;
    projects.modal(title, '<div class="renameTools"><input type="search" id="renameFilter" placeholder="Фильтр по файлу или тексту">' +
      '<button type="button" id="renameClear">Снять все</button></div><div id="renamePlaces"></div><p>' + excluded + "</p>",
      plan.blocked ? "" : "Переименовать", async () => {
        if (plan.blocked) throw Error(plan.blocked);
        await checkDrafts(plan.projects);
        const selected = plan.rows.filter(row => row.checked && !row.required).map(row => row.id);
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
    list(plan.rows);
    $("wsError").textContent = plan.blocked;
  }

  return {available, field, fromTree};
})();
