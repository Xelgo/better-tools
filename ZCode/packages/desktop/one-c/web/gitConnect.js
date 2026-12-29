window.createGitConnection = ({ modal, field, select, val, post, nodes, busy, connected }) => (node) => {
  const p = node.project;
  const external = p.kind === "external";
  const source = external ? p.path.replace(/[\\/][^\\/]+$/, "") : p.path;
  const sep = source.includes("\\") ? "\\" : "/";
  const basename = (path) => path.split(/[\\/]/).pop();
  const name = external ? p.entry.slice(0, -4) : node.data?.name;
  const kind = external ? (node.data.kind === "ExternalReport" ? "erf" : "epf") : "cfe";
  const folder = p.kind === "externalFolder" ? basename(source) : p.kind === "configuration" ? "cf" : kind + sep + name;
  const owner = nodes.find((n) => n.workspaceId === p.owner)?.project.gitRoot;
  const roots = [...new Set(nodes.map((n) => n.project.gitRoot).filter(Boolean))];
  const token = crypto.randomUUID();
  const request = (op, data) => post({ op, token, project: p.id, ...data }, "git");
  const join = (base, tail) => base.replace(/[\\/]+$/, "") + sep + tail.replace(/\//g, sep);
  let selection = owner || "", subfolder = folder, newRoot = "", otherRoot = "", origin = "";
  let copying = false;
  let stopping = false;
  async function poll() {
    try {
      const info = await request(stopping ? "cancelConnect" : "connectProgress");
      if (!copying || !info.phase) return;
      const bar = $("gitCopyBar");
      if (info.finishing) $("wsCancel").disabled = true;
      const deleting = info.finishing && !info.files && info.total;
      if (info.total) {
        bar.value = info.finishing ? info.files / info.total :
          info.size ? info.copied / info.size : info.files / info.total;
      }
      $("gitCopyInfo").textContent = (stopping && !info.finishing ? tr("Остановка…") : info.phase) +
        (info.total && !deleting ? tr(" · {files} из {total} файлов", { files: (info.files) + "", total: (info.total) + "" }) : "");
    } catch {
      // The original POST carries the definitive result even if a progress poll fails.
    } finally {
      if (copying) setTimeout(poll, 220);
    }
  }
  async function submit() {
    const moved = new Set(nodes.filter(n => n.workspaceId === p.id || n.project.externalFolder === p.id)
      .map(n => n.workspaceId));
    const changed = tabs.find(t => moved.has(t.n.workspaceId) && (t.dirty || t.saving));
    if (changed) throw Error(tr("Сохраните изменения на вкладке \"{title}\".", { title: (ownerTab(changed).title) + "" }));
    if (busy()) throw Error(tr("Дождитесь завершения операций 1С."));
    const root = val("GitRoot"), sub = val("GitFolder");
    if (!root || !sub) throw Error(tr("Укажите корень репозитория и папку проекта."));
    if (!$("gitMoveConfirmed").checked) throw Error(tr("Подтвердите перенос всей папки."));
    copying = true;
    stopping = false;
    $("gitTransfer").hidden = false;
    $("gitCopyInfo").textContent = tr("Проверка путей…");
    $("gitCopyBar").removeAttribute("value");
    $("wsApply").textContent = tr("Перенос…");
    try {
      const mode = selection === "new" ? "new" : "existing";
      const result = request("connect", {
        mode, root, folder: sub, source, confirm: true, origin: mode === "new" && origin ? origin : undefined,
      });
      void poll();
      const next = await result;
      copying = false;
      // The server has already published the files and changed the workspace paths.
      // A refresh error must not leave the transfer form ready for a second submission.
      let warning = next.moveWarning;
      try {
        await connected(next, p.id);
      } catch (error) {
        warning = [warning, tr("Проект перенесён в «{path}». Не удалось обновить окно. Откройте рабочую область заново.",
          { path: join(root, sub) }), error.message].filter(Boolean).join("\n");
      }
      if (warning)
        await ask(warning, { title: tr("Репозиторий подключён"), yes: tr("Понятно"), no: "" });
    } finally {
      copying = false;
      $("gitTransfer").hidden = true;
      $("wsApply").textContent = tr("Перенести и подключить");
    }
  }
  function create() {
    subfolder = val("GitFolder");
    modal(
      tr("Создать локальный репозиторий Git"),
      field(tr("Рабочее дерево"), "NewGitRoot", newRoot, "folder", tr("Полный путь к новой или пустой папке")) +
        field(tr("Адрес origin"), "NewGitOrigin", origin, "folder", tr("Необязательно · HTTPS, SSH или локальная папка")) +
        `<p>${esc(tr("При переносе IDE создаст ветку main, .gitignore и .gitattributes для исходников 1С."))}</p>` +
        `<p>${esc(tr("Если удалённый репозиторий уже создан, укажите его адрес без пароля и токена."))} ` +
        `${esc(tr("Отправить изменения можно будет после первого коммита."))}</p>`,
      tr("Продолжить"),
      () => {
        const path = val("NewGitRoot");
        if (!path) throw Error(tr("Укажите папку нового репозитория."));
        newRoot = path;
        origin = val("NewGitOrigin");
        selection = "new";
        show();
      },
      show,
    );
    $("wsNewGitRoot").focus();
  }

  function preview() {
    $("gitMoveConfirmed").checked = false;
    const root = val("GitRoot");
    if (selection === "other") otherRoot = root;
    if (selection === "new") origin = val("GitOrigin");
    $("gitMoveTo").textContent = root && val("GitFolder") ? join(root, val("GitFolder")) : "—";
    $("wsApply").disabled = !root || !val("GitFolder");
    $("wsGitFolder").disabled = !root;
    $("wsError").textContent = "";
  }

  function choose() {
    selection = val("GitRepository");
    const other = selection === "other";
    $("wsGitOrigin").closest("label").hidden = selection !== "new";
    const input = $("wsGitRoot");
    input.readOnly = !other;
    input.nextElementSibling.hidden = !other;
    input.value = other ? otherRoot : selection === "new" ? newRoot : selection;
    input.placeholder = other ? tr("Выберите корень рабочего дерева Git") : tr("Репозиторий не выбран");
    $("wsGitRepository").title = $("wsGitRepository").selectedOptions[0].text;
    preview();
    if (other) input.focus();
  }

  function show() {
    const choices = [
      ["", roots.length ? tr("Выберите репозиторий") : tr("Нет подключённых репозиториев")],
      ...roots.map((root) => [root, basename(root) + " — " + join(root, ".git")]),
      ...(newRoot ? [["new", tr("Новый · {value}", { value: (basename(newRoot)) + "" })]] : []),
      ["other", tr("Выбрать другой репозиторий на диске…")],
    ];
    modal(
      tr("Настроить репозиторий Git"),
      `<p>${esc(tr("Выберите репозиторий проекта из рабочей области или создайте новый."))}</p>` +
        '<div class="gitRepoRow">' + select(tr("Репозиторий"), "GitRepository", choices, selection) +
        `<button id="gitNewRepo" type="button">${esc(tr("Создать…"))}</button></div>` +
        field(tr("Рабочее дерево"), "GitRoot", "", "folder") +
        field(tr("Адрес origin"), "GitOrigin", origin, "folder", tr("Необязательно · HTTPS, SSH или локальная папка")) +
        field(tr("Путь внутри репозитория"), "GitFolder", subfolder) +
        `<table class="gitLocations"><thead><tr><th>${esc(tr("Проект"))}</th><th>${esc(tr("Текущее расположение"))}</th><th>${esc(tr("Целевое расположение"))}</th></tr></thead>` +
        '<tbody><tr><td>' + esc(p.label) + '</td><td id="gitMoveFrom">' + esc(source) +
        '</td><td id="gitMoveTo"></td></tr></tbody></table>' +
        `<label class="wsCheck"><input type="checkbox" id="gitMoveConfirmed">${esc(tr("Перенести всю папку со всеми файлами и удалить старую после проверки копии"))}</label>` +
        '<div id="gitTransfer" hidden><progress id="gitCopyBar" max="1"></progress><div role="status" id="gitCopyInfo"></div></div>',
      tr("Перенести и подключить"), submit, null, () => {
        stopping = true;
        $("wsCancel").disabled = true;
        request("cancelConnect").catch(() => {});
      },
    );
    columnWidths.table($("wsFields"));
    $("gitNewRepo").onclick = create;
    $("wsGitRepository").onchange = choose;
    $("wsGitRoot").oninput = $("wsGitFolder").oninput = $("wsGitOrigin").oninput = preview;
    choose();
    $("wsGitRepository").focus();
  }
  show();
};
