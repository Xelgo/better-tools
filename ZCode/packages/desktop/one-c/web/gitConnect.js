window.createGitConnection = ({ modal, field, select, val, post, nodes, busy, connected }) => (node) => {
  const p = node.project;
  const external = p.kind === "external";
  const source = external ? p.path.replace(/[\\/][^\\/]+$/, "") : p.path;
  const sep = source.includes("\\") ? "\\" : "/";
  const name = external ? p.entry.slice(0, -4) : node.data.name;
  const kind = external ? (node.data.kind === "ExternalReport" ? "erf" : "epf") : "cfe";
  const folder = p.kind === "configuration" ? "cf" : kind + sep + name;
  const owner = nodes.find((n) => n.workspaceId === p.owner)?.project.gitRoot;
  const roots = [...new Set(nodes.map((n) => n.project.gitRoot).filter(Boolean))];
  const token = crypto.randomUUID();
  const request = (op, data) => post({ op, token, project: p.id, ...data }, "git");
  const join = (base, tail) => base.replace(/[\\/]+$/, "") + sep + tail.replace(/\//g, sep);
  const basename = (path) => path.split(/[\\/]/).pop();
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
      $("gitCopyInfo").textContent = (stopping && !info.finishing ? "Остановка…" : info.phase) +
        (info.total && !deleting ? " · " + info.files + " из " + info.total + " файлов" : "");
    } catch {
      // The original POST carries the definitive result even if a progress poll fails.
    } finally {
      if (copying) setTimeout(poll, 220);
    }
  }
  async function submit() {
    const changed = tabs.find(t => t.n.workspaceId === p.id && (t.dirty || t.saving));
    if (changed) throw Error('Сохраните изменения на вкладке "' + ownerTab(changed).title + '".');
    if (busy()) throw Error("Дождитесь завершения операций 1С.");
    const root = val("GitRoot"), sub = val("GitFolder");
    if (!root || !sub) throw Error("Укажите корень репозитория и папку проекта.");
    if (!$("gitMoveConfirmed").checked) throw Error("Подтвердите перенос всей папки.");
    copying = true;
    stopping = false;
    $("gitTransfer").hidden = false;
    $("gitCopyInfo").textContent = "Проверка путей…";
    $("gitCopyBar").removeAttribute("value");
    $("wsApply").textContent = "Перенос…";
    try {
      const mode = selection === "new" ? "new" : "existing";
      const result = request("connect", {
        mode, root, folder: sub, source, confirm: true, origin: mode === "new" && origin ? origin : undefined,
      });
      void poll();
      const next = await result;
      copying = false;
      await connected(next, p.id);
      if (next.moveWarning)
        await ask(next.moveWarning, { title: "Репозиторий подключён", yes: "Понятно", no: "" });
    } finally {
      copying = false;
      $("gitTransfer").hidden = true;
      $("wsApply").textContent = "Перенести и подключить";
    }
  }
  function create() {
    subfolder = val("GitFolder");
    modal(
      "Создать локальный репозиторий Git",
      field("Рабочее дерево", "NewGitRoot", newRoot, "folder", "Полный путь к новой или пустой папке") +
        field("Адрес origin", "NewGitOrigin", origin, "", "Необязательно · HTTPS или SSH") +
        "<p>При переносе IDE создаст ветку main, .gitignore и .gitattributes для исходников 1С.</p>" +
        "<p>Если удалённый репозиторий уже создан, укажите его адрес без пароля и токена. " +
        "Отправить изменения можно будет после первого коммита.</p>",
      "Продолжить",
      () => {
        const path = val("NewGitRoot");
        if (!path) throw Error("Укажите папку нового репозитория.");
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
    input.placeholder = other ? "Выберите корень рабочего дерева Git" : "Репозиторий не выбран";
    $("wsGitRepository").title = $("wsGitRepository").selectedOptions[0].text;
    preview();
    if (other) input.focus();
  }

  function show() {
    const choices = [
      ["", roots.length ? "Выберите репозиторий" : "Нет подключённых репозиториев"],
      ...roots.map((root) => [root, basename(root) + " — " + join(root, ".git")]),
      ...(newRoot ? [["new", "Новый · " + basename(newRoot)]] : []),
      ["other", "Выбрать другой репозиторий на диске…"],
    ];
    modal(
      "Настроить репозиторий Git",
      "<p>Выберите репозиторий проекта из рабочей области или создайте новый.</p>" +
        '<div class="gitRepoRow">' + select("Репозиторий", "GitRepository", choices, selection) +
        '<button id="gitNewRepo" type="button">Создать…</button></div>' +
        field("Рабочее дерево", "GitRoot", "", "folder") +
        field("Адрес origin", "GitOrigin", origin, "", "Необязательно · HTTPS или SSH") +
        field("Путь внутри репозитория", "GitFolder", subfolder) +
        '<table class="gitLocations"><thead><tr><th>Проект</th><th>Текущее расположение</th><th>Целевое расположение</th></tr></thead>' +
        '<tbody><tr><td>' + esc(p.label) + '</td><td id="gitMoveFrom">' + esc(source) +
        '</td><td id="gitMoveTo"></td></tr></tbody></table>' +
        '<label class="wsCheck"><input type="checkbox" id="gitMoveConfirmed">Перенести всю папку со всеми файлами и удалить старую после проверки копии</label>' +
        '<div id="gitTransfer" hidden><progress id="gitCopyBar" max="1"></progress><div role="status" id="gitCopyInfo"></div></div>',
      "Перенести и подключить", submit, null, () => {
        stopping = true;
        $("wsCancel").disabled = true;
        request("cancelConnect").catch(() => {});
      },
    );
    $("gitNewRepo").onclick = create;
    $("wsGitRepository").onchange = choose;
    $("wsGitRoot").oninput = $("wsGitFolder").oninput = $("wsGitOrigin").oninput = preview;
    choose();
    $("wsGitRepository").focus();
  }
  show();
};
