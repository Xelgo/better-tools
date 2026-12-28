// Opening a branch, filtering or scrolling never starts Git.
window.gitTree = (() => {
  const colors = { light: "#884000", dark: "#ffbf73" };
  let settings = JSON.parse(document.documentElement.dataset.gitColors || "{}");
  const pending = new Set();
  let running = false, nextPoll = 0;
  const button = $("changedOnly");
  let folded = new WeakSet();

  function unfold() {
    folded = new WeakSet();
  }

  function initFilter(enabled, save) {
    button.ariaPressed = String(!!enabled);
    button.onclick = () => {
      button.ariaPressed = String(!gitTree.changedOnly);
      unfold();
      paint();
      save();
    };
  }

  function filtering() {
    button.hidden = !projects.gitNodes.some(n => n.project.gitRoot);
    return !button.hidden && gitTree.changedOnly;
  }

  // A descriptor alone needs no branch request. A mark below it names a child
  // group or a file under Ext. Object and manager modules use the owner's row.
  function branches(marks) {
    const paths = new Set();
    for (const key of marks) {
      if (/\/Ext\/(Object|Manager)Module\.bsl$/.test(key)) continue;
      const ext = key.indexOf("/Ext/");
      const end = ext < 0 ? key.lastIndexOf("/") : ext;
      if (end > 0) paths.add(key.slice(0, end) + ".xml");
    }
    return paths;
  }

  function needsBranch(n) {
    if (n.children || !n.path?.endsWith(".xml") || n.kind === "CommonModule") return false;
    const { git, project } = pathOf(n)[0];
    const paths = git.branches ??= branches(git.marks);
    return paths.has(n.path.slice(project.prefix.length));
  }

  async function loadBranches(first, last) {
    const progress = $("branchLoading");
    if (!progress.hidden || button.hidden || !tree.clientHeight) return;
    // Recheck the viewport after each batch. New rows can push other objects off screen.
    const batch = [];
    const visible = rows.slice(first, last);
    if (first && last >= rows.length) visible.reverse();
    for (const { n, open } of visible) {
      if (open && needsBranch(n)) batch.push(n);
      if (batch.length === 6) break;
    }
    if (!batch.length) return;
    progress.hidden = false;
    const results = await Promise.allSettled(batch.map(n => bslContext.expandMetadata(n)));
    progress.hidden = true;
    for (const [i, result] of results.entries()) {
      if (result.status !== "rejected") continue;
      folded.add(batch[i]);
      status(result.reason.message, true);
    }
    if (filtering()) paint(true);
  }

  function empty() {
    if (!filtering()) return `<p>${esc(tr("Объекты не найдены"))}</p>`;
    const repos = projects.gitNodes.filter(n => n.project.gitRoot);
    let message = tr("Незакоммиченных изменений нет");
    if (repos.some(n => n.git?.count)) message = tr("Объекты не найдены");
    else if (repos.some(n => !n.git)) message = tr("Проверяем изменения Git…");
    else if (repos.some(n => !n.git.branch)) message = tr("Не удалось получить изменения Git");
    return `<p>${esc(message)}</p><button id="showAll">${esc(tr("Показать всё"))}</button>`;
  }

  function show() {
    for (const theme of ["light", "dark"])
      document.body.style.setProperty("--git-change-" + theme, settings[theme] || colors[theme]);
  }

  async function refresh(changes, manual) {
    const nodes = projects.gitNodes.filter(n => n.project.gitRoot);
    if (!nodes.length) return;
    // Finish the scheduled poll even if the watcher has since started. It
    // cannot report a write between the initial snapshot and its first watch.
    const poll = (changes.polling || nextPoll > 0) && performance.now() >= nextPoll;
    if (poll) nextPoll = changes.polling ? performance.now() + 10000 : 0;
    const affected = new Set(changes.roots);
    for (const path of changes.paths) affected.add(projects.forPath(path)?.workspaceId);
    for (const n of nodes) {
      const root = n.project.gitRoot;
      if (manual || changes.reset || poll || affected.has(n.workspaceId)) pending.add(root);
    }
    if (running) return;
    const roots = new Set(pending);
    pending.clear();
    for (const n of nodes) {
      const root = n.project.gitRoot;
      if (n.git?.root !== root || n.git.stamp !== changes.git?.[root]) roots.add(root);
    }
    if (!roots.size) return;
    running = true;
    try {
      const result = await projects.post({ roots: [...roots] }, "git-tree");
      let updated = false, failed = false;
      for (const n of nodes) {
        const root = n.project.gitRoot, item = result[n.workspaceId];
        if (item === undefined) {
          if (roots.has(root)) pending.add(root);
          continue;
        }
        if (!item && n.git?.root === root && n.git.branch) {
          n.git.stamp = changes.git?.[root];
          if (!n.git.failed) failed = true;
          n.git.failed = true;
          continue;
        }
        n.git = { root, stamp: changes.git?.[root], ...item, marks: new Set(item?.marks) };
        n.firstGit?.resolve();
        updated = true;
      }
      if (failed) status(tr("Не удалось получить изменения Git. Показаны прежние метки."), true);
      if (updated && filtering()) paint();
      else if (updated) renderTreeRows(true);
    } catch {
      for (const root of roots) pending.add(root);
    } finally {
      running = false;
    }
  }

  function marked(n) {
    let project = n;
    while (project.parent) project = project.parent;
    const { git } = project;
    if (!git?.count || git.root !== project.project.gitRoot) return false;
    if (n === project) return true;
    const relative = path => path.slice(project.project.prefix.length);
    if (n.path) return git.marks.has(relative(n.path));
    if (n.kind === "group") {
      const base = n.parent.path ? relative(n.parent.path).slice(0, -4) + "/" : "";
      return git.marks.has(base + n.type);
    }
    return n.kind === "Command" && n.owner &&
      git.marks.has(relative(n.owner).slice(0, -4) + "/Commands/" + n.label + ".xml");
  }

  show();
  return {
    colors, refresh, initFilter, filtering, marked, needsBranch, loadBranches, empty, unfold,
    changed: n => !settings.off && marked(n),
    get changedOnly() { return button.ariaPressed === "true"; },
    get folded() { return folded; },
    settings: () => ({ ...settings }),
    async save(next) {
      if (JSON.stringify(next) === JSON.stringify(settings)) return;
      settings = (await projects.post({ gitColors: next }, "git-colors")).gitColors;
      show();
      renderTreeRows(true);
    },
  };
})();

window.gitTools = (() => {
  let project,
    snapshot,
    requested,
    sequence = 0,
    writing = false;
  const disabled = new Set(),
    drafts = new Map();
  const request = (op, data = {}) => projects.post({ project, op, ...data }, "git");
  const path = () => $("gitPath").value.trim();
  const ref = () =>
    $("gitSource").value === "custom" ? $("gitRef").value.trim() : $("gitSource").value;
  const options = (items) => items.map((value) => "<option>" + esc(value) + "</option>").join("");
  // The files for the path field: read once after a refresh and filtered here.
  let files;
  async function suggest() {
    if (!snapshot) return;
    const list = (files ??= request("files").then((result) => result.files, () => []));
    const names = await list;
    if (files !== list || !snapshot) return;
    const term = path().toLowerCase();
    const changed = [...snapshot.unstagedChanges, ...snapshot.stagedChanges].map((c) => c.workspaceRelativePath);
    $("gitPaths").innerHTML = options(
      [...new Set([...changed, ...names])].filter((name) => name.toLowerCase().includes(term)).slice(0, 100),
    );
  }
  // Git 比较占用中央编辑区，保留文档模型和未保存的修改。
  function showComparison(show = true) {
    const visible = show && !$("gitBar").hidden;
    if ($("gitDiff").hidden === !visible) return;
    $("gitDiff").hidden = !visible;
    gitBlame.changed();
    $("gitDiffTab").setAttribute("aria-pressed", String(visible));
    refreshActions();
    drawTabs();
  }

  function panel(id) {
    if (id === "gitDiff") showComparison();
    else panelDock.show(id);
  }

  $("gitDiffTab").onclick = () => showComparison();
  $("gitShowChanges").onclick = () => {
    panel("gitChanges");
    $("gitWorking").focus();
  };
  $("gitShowHistory").onclick = () => {
    panel("gitHistory");
    $("gitSearch").focus();
  };

  function message(text, error = false) {
    $("gitStatus").textContent = $("gitStatus").title = text;
    $("gitStatus").classList.toggle("warning", error);
    if (!snapshot) {
      $("gitHintTitle").textContent = tr("Сравнение Git");
      $("gitHintText").textContent = text;
      $("gitShowChanges").hidden = $("gitShowHistory").hidden = true;
    }
    if (error) status(text, true);
  }

  const historyOps = window.createGitOps({ current: () => !writing && snapshot, project: () => project, request, mutate, message });
  const identities = new Map();
  const identityFields = { author: $("gitCommitAuthor"), committer: $("gitCommitter") };
  for (const [role, field] of Object.entries(identityFields)) {
    field.oninput = () => {
      const draft = identities.get(project) || {};
      if (field.value === snapshot?.[role]) delete draft[role];
      else draft[role] = field.value;
      identities.set(project, draft);
    };
  }
  const indexPanel = window.createGitIndex({
    change: mutate,
    inspect(file, staged) {
      $("gitPath").value = file;
      $("gitSource").value = staged ? ":staged" : ":index";
      controls();
      void preview();
    },
  });

  function controls() {
    const ready = !!snapshot && !writing;
    for (const id of [
      "gitBranch",
      "gitCreate",
      "gitAction",
      "gitCompare",
      "gitRestore",
      "gitCommit",
      "gitPushHead",
    ])
      $(id).disabled = !ready;
    indexPanel.controls(ready);
    historyOps.controls(snapshot, ready);
    $("gitCommit").disabled = !ready || !!snapshot.pending || !snapshot.stagedChanges.length;
    $("gitRestore").disabled =
      !ready || !path() || ["file", ":staged"].includes($("gitSource").value);
    $("gitConflict").hidden =
      !ready ||
      !snapshot.unstagedChanges.some((c) => c.isConflicted && c.workspaceRelativePath === path());
    $("gitMessage").disabled = !ready;
    for (const field of Object.values(identityFields)) field.disabled = !ready;
    const current = projects.gitNodes.find((n) => n.workspaceId === project);
    $("gitConnect").hidden = !current || !!current.project.gitRoot || !!current.project.externalFolder;
    $("gitConnect").disabled = !!current?.error || writing;
    for (const option of $("gitAction").options) {
      const op = option.value;
      option.title = historyOps.unavailable(op, snapshot);
      option.disabled = !ready || !!option.title || (!!snapshot.pending && !["sync", "patch"].includes(op)) ||
        (op === "pull" && !snapshot.remotes.length) ||
        (op === "apply" && current?.project.kind === "external") ||
        (op === "deleteBranch" && !snapshot.branches.some((branch) => !branch.isCurrent));
    }
    $("gitProject").disabled = writing;
    if (snapshot?.pending)
      for (const id of ["gitBranch", "gitCreate", "gitPushHead", "gitRestore"]) $(id).disabled = true;
    $("gitRefresh").disabled = writing || !project;
    $("gitRefresh").title = disabled.has(project) ? tr("Подключить Git") : tr("Обновить состояние Git");
    $("gitRef").hidden = !["custom", "file"].includes($("gitSource").value);
    $("gitRef").placeholder =
      $("gitSource").value === "file" ? tr("Другой файл проекта") : tr("Ссылка или хеш");
  }

  function render() {
    $("gitBranch").replaceChildren();
    indexPanel.render(snapshot, project);
    $("gitSummary").textContent = $("gitSummary").title = "";
    for (const [role, field] of Object.entries(identityFields))
      field.value = identities.get(project)?.[role] ?? snapshot?.[role] ?? "";
    if (snapshot) {
      const { summary, branches, refs, unstagedChanges, stagedChanges, commits } = snapshot;
      const changes = unstagedChanges.length || stagedChanges.length;
      $("gitHintTitle").textContent = changes ? tr("Что сравнить?") : tr("Нет локальных изменений");
      $("gitHintText").textContent = changes
        ? commits.length
          ? tr("Выберите файл в «Изменениях» или коммит в «Истории».")
          : tr("Выберите файл в «Изменениях», чтобы увидеть его содержимое.")
        : commits.length
          ? tr("Выберите коммит в «Истории», чтобы увидеть его изменения.")
          : tr("После первого коммита здесь можно будет посмотреть его изменения.");
      $("gitShowChanges").hidden = false;
      $("gitShowHistory").hidden = !commits.length;
      const branch = summary.branchName || tr("Вне ветки");
      $("gitSummary").textContent = (summary.repoRoot.split(/[\\/]/).pop() || summary.repoRoot) + " [" + branch + "]";
      $("gitSummary").title = summary.repoRoot + " [" + branch + "]";
      $("gitBranch").innerHTML = options(branches.map((b) => b.name));
      if (!branches.some((b) => b.isCurrent))
        $("gitBranch").prepend(new Option(summary.branchName || tr("Вне ветки"), ""));
      $("gitBranch").selectedIndex = Math.max(
        0,
        branches.findIndex((b) => b.isCurrent),
      );
      $("gitRefs").innerHTML = options([
        ...branches.map((b) => b.name),
        ...refs,
        ...snapshot.commits.map((c) => c.hash),
      ]);
      message(
        (summary.trackingBranchName || tr("Без отслеживания")) +
          "  ↑ " +
          summary.ahead +
          "  ↓ " +
          summary.behind,
      );
    }
    controls();
  }

  async function refresh() {
    const token = ++sequence;
    snapshot = files = null;
    $("gitPaths").replaceChildren();
    gitFileDiff.clear();
    render();
    if (!project) return message(tr("Откройте проект 1С"));
    if (!$("gitConnect").hidden) return message(tr("Проект ещё не подключён к Git."));
    if (disabled.has(project))
      return message(tr("Git отключён. Нажмите «Обновить», чтобы подключить."));
    message(tr("Чтение репозитория…"));
    try {
      const result = await request("status");
      if (token !== sequence) return;
      snapshot = result;
      render();
    } catch (e) {
      if (token === sequence) message(e.message, true);
    }
  }

  async function preview(hash, parent) {
    if (!snapshot || writing) return;
    const token = ++sequence;
    panel("gitDiff");
    gitHistory.closePair();
    gitFileDiff.clear();
    $("gitPatch").textContent = tr("Сравнение…");
    try {
      const file = path(), source = ref(), other = $("gitRef").value.trim();
      const language = !hash && gitFileDiff.languageFor(file);
      if (language) {
        const params = { path: file, source, other };
          const loadPatch = () => request("filePair", { ...params, asPatch: true });
          // 二进制、大文件和未合并的索引条目仍可使用 Git 补丁。
          const [pair] = await Promise.all([request("filePair", params), window.editorReady]).catch(() => []);
        if (token !== sequence) return;
          if (pair) {
            $("gitPatch").textContent = "";
            gitFileDiff.show(pair, source, other, language, loadPatch);
          } else {
            const result = await loadPatch();
            if (token === sequence) gitFileDiff.showPatch(result);
          }
        return;
      }
      const untracked = snapshot.unstagedChanges.some(c => c.isUntracked && c.workspaceRelativePath === file);
      const result = hash
        ? await projects.post({ project, op: "patch", hash, parent }, "git-history")
        : source === ":staged" || (source === ":index" && untracked)
          ? await request("fileDiff", { path: file, staged: source === ":staged" })
          : source === "file"
            ? await request("compare", { path: file, other })
            : await request("diff", { path: file, ref: source });
      if (token === sequence) gitFileDiff.showPatch(result);
    } catch (e) {
      if (token === sequence) $("gitPatch").textContent = e.message;
    }
  }

  async function mutate(op, data = {}, question, onSuccess) {
    if (!snapshot || writing) return;
    if (question) {
      const { repoRoot, branchName } = snapshot.summary;
      const asked = project, before = snapshot;
      if (!await ask(question.text + "\n" + repoRoot, question)) return;
      // The panel was refreshed while the question was open: it may name another repository or branch.
      if (project !== asked || !snapshot || writing || snapshot.summary.repoRoot !== repoRoot ||
          snapshot.summary.branchName !== branchName || (op === "restoreHead" && snapshot !== before))
        return message(tr("Состояние Git изменилось. Повторите операцию."), true);
    }
    const modifiesFiles = op === "historyAction" ? ["switch", "pick", "revert"].includes(data.action) : ![
      "stage",
      "stageProject",
      "unstageProject",
      "deleteBranch",
      "unstage",
      "commit",
      "push",
      "pushBranch",
      "fetch",
      "remoteAdd",
      "stashDrop",
    ].includes(op);
    const needsSave = modifiesFiles || op === "stashDrop" || (op === "historyAction" && !["branch", "tag"].includes(data.action));
    if (needsSave && historyOps.unsaved()) {
      message(historyOps.unsaved(), true);
      return historyOps.unsaved();
    }
    writing = true;
    ++sequence;
    controls();
    message(tr("Выполняется операция Git…"));
    let error, pending, detached, backup;
    try {
      const result = await request(op, { ...data, confirm: true });
      pending = result.pending;
      if (op === "restoreHead") backup = result.backup;
      if (result.lost) detached = result;
      onSuccess?.(result);
      if (op === "commit") {
        $("gitMessage").value = "";
        identities.delete(project);
      }
      if (modifiesFiles && !detached) $("reload").click();
    } catch (e) {
      error = e.message;
      if (op === "restoreHead") $("reload").click();
    } finally {
      await refresh();
      writing = false;
      controls();
    }
    if (detached) return historyOps.saveDetached(detached).catch(e => message(e.message, true));
    if (pending) {
      panel("gitChanges");
      panel("gitDiff");
      gitHistory.closePair();
      $("gitPath").value = pending.path;
      $("gitSource").value = "HEAD";
      controls();
      if (pending.path) void preview();
    }
    if (error) message(error, true);
    else if (backup) message(tr("Файлы заменены. Копия сохранена в {path}", { path: backup }));
    return error;
  }

  const input = (id, label, value = "", list = "") =>
    `<label class="wsField"><span>${esc(label)}</span><input required id="${id}" value="${esc(value)}" list="${list}"></label>`;
  const selectField = (id, label, values) =>
    '<label class="wsField"><span>' +
    label +
    '</span><select required id="' +
    id +
    '">' +
    options(values) +
    "</select></label>";

  async function action(op, title) {
    if (!snapshot || writing) return;
    if (op === "push" || op === "pushBranch") {
      const current = project;
      const info = await request("pushInfo");
      if (project !== current || !snapshot || writing || $("wsDialog").open) return;
      return window.openGitPush(info, snapshot.summary.repoRoot, async (operation, data) => {
        if (project !== current || !snapshot || writing) throw Error(tr("Обновите состояние Git."));
        let offer;
        const error = await mutate(operation, data, null, (result) => { offer = result.offer; });
        if (error) throw Error(error);
        if (offer) return offer;
        message(operation === "remoteAdd"
          ? tr("Добавлен удалённый репозиторий {remote}", { remote: (data.remote) + "" })
          : tr("HEAD отправлен в {remote}/{branch}", { remote: (data.remote) + "", branch: (data.branch) + "" }));
      });
    }
    const { summary, remotes, stashes } = snapshot;
    if (op === "disconnect") {
      disabled.add(project);
      void gitHistory.open(project, true);
      return refresh();
    }
    if (op === "sync") {
      $("reload").click();
      return refresh();
    }
    if (op === "patch") {
      const result = await request("patch");
      if (!result.text) return message(tr("Нет изменений отслеживаемых файлов"));
      const link = document.createElement("a");
      link.download = "changes.patch";
      link.href = URL.createObjectURL(new Blob([result.text], { type: "text/plain" }));
      link.click();
      URL.revokeObjectURL(link.href);
      return;
    }
    if (op === "ignore")
      return mutate(op, { path: path() }, { text: title + " «" + path() + "»?", title: "Git", yes: tr("Добавить") });
    let fields = "";
    if (["fetch", "pull"].includes(op) && !remotes.length)
      return message(tr("Сначала добавьте удалённый репозиторий."), true);
    if (["fetch", "pull"].includes(op)) {
      fields += selectField("gitRemote", tr("Удалённый репозиторий"), remotes);
      if (op !== "fetch") fields += input("gitTarget", tr("Удалённая ветка"), summary.branchName);
    } else if (op === "remoteAdd") {
      fields = input("gitRemote", tr("Имя"), "origin") + window.gitAddressField();
    } else if (op === "deleteBranch" || op === "switch") {
      const branches = snapshot.branches.filter((branch) => !branch.isCurrent).map((branch) => branch.name);
      if (!branches.length) return message(tr("Нет других локальных веток."));
      fields = selectField("gitTarget", tr("Локальная ветка"), branches);
      if (op === "deleteBranch")
        fields += `<p>${esc(tr("Git проверит, что изменения ветки слиты. Принудительное удаление отключено."))}</p>`;
    } else if (op === "create") fields = input("gitTarget", tr("Название новой ветки"));
    else if (op === "apply")
      fields = '<input id="gitUpload" required type="file" accept=".patch,.diff">';
    else if (op === "stash")
      fields = `<label class="wsField"><span>${esc(tr("Сообщение"))}</span><input id="gitStashMessage"></label>`;
    else if (["stashApply", "stashDrop"].includes(op)) {
      if (!stashes.length) return message(tr("Нет сохранённых изменений"));
      fields = selectField("gitRevision", tr("Сохранённые изменения"), stashes);
      if (op === "stashDrop") fields += `<p>${esc(tr("Удалить выбранную запись? Вернуть её из списка не получится."))}</p>`;
    } else if (["merge", "rebase", "reset"].includes(op)) {
      fields = input("gitRevision", tr("Ветка, метка или коммит"), "", "gitRefs");
      if (op === "reset")
        fields +=
          `<p>${esc(tr("Ветка переместится на выбранный коммит. Индекс будет сброшен, рабочие файлы сохранятся."))}</p>`;
    } else {
      const [yes, danger] = {
        mergeAbort: [tr("Прервать слияние"), true],
        rebaseContinue: [tr("Продолжить")],
        rebaseAbort: [tr("Прервать перебазирование"), true],
      }[op] || [tr("Выполнить")];
      return mutate(op, {}, { text: title + " · " + summary.branchName + "?", title: "Git", yes, danger });
    }
    const asked = snapshot, id = project;
    projects.modal(
      title,
      "<p>" + esc(summary.repoRoot) + "</p>" + fields,
      op === "stashDrop" ? tr("Удалить") : op === "stash" ? tr("Спрятать") : tr("Выполнить"),
      async () => {
        if (snapshot !== asked && (op !== "stashApply" || !snapshot || project !== id ||
            snapshot.summary.repoRoot !== summary.repoRoot || snapshot.summary.branchName !== summary.branchName))
          throw Error(tr("Состояние Git изменилось. Откройте окно заново."));
        const data = {
          message: $("gitStashMessage")?.value,
          stashHash: asked.stashHashes?.[$("gitRevision")?.selectedIndex],
          remote: $("gitRemote")?.value,
          branch: $("gitTarget")?.value,
          address: $("gitAddress")?.value,
          ref: $("gitRevision")?.value.split(" ")[0],
        };
        if (op === "apply") data.patch = await $("gitUpload").files[0].text();
        const error = await mutate(op, data);
        if (error && op === "stashApply") throw Error(error);
      },
    );
  }

  function chosen(target) {
    const id = target || project || active?.n?.workspaceId || selected?.workspaceId;
    return projects.gitNodes.find((n) => n.workspaceId === id) || projects.gitNodes[0];
  }

  function listProjects() {
    $("gitProject").replaceChildren(...projects.gitNodes.map(n => new Option(n.project.label, n.workspaceId)));
  }

  async function open() {
    if (writing) return;
    const target = requested;
    requested = null;
    const next = chosen(target?.id);
    listProjects();
    if (project !== next?.workspaceId) {
      if (project) drafts.set(project, $("gitMessage").value);
      project = next?.workspaceId;
      $("gitMessage").value = drafts.get(project) || "";
      $("gitPath").value = $("gitRef").value = "";
      $("gitSource").value = "HEAD";
    }
    if (project) $("gitProject").value = project;
    if (target?.path && project === target.id) {
      $("gitPath").value = target.path.slice(next.project.prefix.length);
      $("gitSource").value = "HEAD";
    }
    if (target?.op === "history") panel("gitHistory");
    // The history does not wait for the status of the working files.
    void gitHistory.open(project, disabled.has(project));
    await refresh();
    if (!target || project !== target.id || $("gitBar").hidden || !snapshot) return;
    if (target.path) void preview();
    if (target.op === "commit") {
      panel("gitChanges");
      $("gitMessage").focus();
    } else if (target.op === "stageProject") stageProject();
    else if (target.op === "compare") void preview();
    else if (target.op && target.op !== "history") await action(target.op, target.title).catch((error) => message(error.message, true));
  }

  /** The project shown here may have been removed from the workspace. */
  function projectsChanged() {
    if (!project || projects.gitNodes.some((n) => n.workspaceId === project)) {
      if (!$("gitBar").hidden) {
        listProjects();
        if (project) $("gitProject").value = project;
        else void open();
      }
      return;
    }
    void gitHistory.open();
    if (!$("gitBar").hidden) void open();
  }

  function select(id, path, op, title) {
    if (writing) return message(tr("Дождитесь завершения операции Git."));
    disabled.delete(id);
    requested = { id, path, op, title };
    if (!$("gitBar").hidden) void open();
    else panelDock.switchTo("git");
  }

  // The bar of buttons and the keys have these commands in every perspective. Outside of this one they open it first.
  const exchange = { gitFetch: "fetch", gitPull: "pull", gitPush: "push", gitStash: "stash" };
  const control = (id) => exchange[id] ? $("gitAction").querySelector('[value="' + exchange[id] + '"]') : $(id);

  /** Outside of Git a command belongs to the project of the active tab, without tabs to the one chosen in Git. */
  function commandProject() {
    const id = active ? active.n.workspaceId : project || chosen()?.workspaceId;
    return projects.gitNodes.find((n) => n.workspaceId === id);
  }

  /** Why the command cannot run now, an empty line when it can. */
  function unavailable(id) {
    if (!projects.gitNodes.length) return tr("Нет подключённых проектов");
    const outside = $("gitBar").hidden;
    if (!outside && !control(id).disabled) return "";
    if (writing) return tr("Выполняется операция Git");
    if (outside) {
      const target = commandProject()?.project;
      if (!target) return tr('Выберите проект в перспективе "Гит"');
      return target.gitRoot ? "" : tr("Проект \"{label}\" не подключён к Git", { label: (target.label) + "" });
    }
    if (!snapshot) return $("gitStatus").textContent;
    return historyOps.unavailable(exchange[id], snapshot) ||
      (id === "gitCommit" ? tr("В индексе нет изменений") : tr("Нет удалённого репозитория"));
  }

  function run(id) {
    if (unavailable(id)) return;
    const op = exchange[id] || { gitCreate: "create", gitCommit: "commit", gitCompare: "compare" }[id];
    const title = control(id).title || control(id).textContent;
    if ($("gitBar").hidden && id === "gitCompare" && gitFileDiff.languageFor(active?.path))
      select(commandProject().workspaceId, active.path);
    else if ($("gitBar").hidden) select(commandProject().workspaceId, null, op, title);
    else if (exchange[id]) action(op, title).catch((error) => message(error.message, true));
    else if (id === "gitCommit" && !$("gitMessage").value.trim()) {
      panel("gitChanges");
      $("gitMessage").focus();
    } else control(id).click();
  }

  function stageProject() {
    return indexPanel.stageProject({
      text: tr("Добавить изменения всего проекта в индекс? Для нового репозитория будут добавлены и правила Git."),
      title: tr("Добавление в индекс"),
      yes: tr("Добавить"),
    });
  }

  async function commands(p) {
    const caps = await request("capabilities", { project: p.id });
    function command(op, label) {
      const unavailable =
        (["fetch", "pull"].includes(op) && !caps.remote) ||
        (["stashDrop", "stashApply"].includes(op) && !caps.stash) ||
        (["deleteBranch", "switch"].includes(op) && !caps.otherBranch) ||
        (["stash", "merge", "rebase", "create"].includes(op) && !caps.committed);
      return [label, "git-compare", () => select(p.id, null, op, label), unavailable];
    }
    const items = [
      command("commit", tr("Фиксировать изменения…")),
      command("stageProject", tr("Добавить проект в индекс")),
      command("history", tr("Показать историю")),
      null,
      command("create", tr("Создать ветку…")),
      command("switch", tr("Переключить ветку…")),
    ];
    for (const group of $("gitAction").querySelectorAll("optgroup")) {
      if (group.querySelector('[value="ignore"]')) continue;
      items.push(null);
      for (const option of group.children) {
        if (!["mergeAbort", "rebaseAbort", "rebaseContinue", "reset"].includes(option.value))
          items.push(command(option.value, option.textContent));
      }
    }
    return items;
  }

  $("gitConnect").onclick = () => projects.connectGit(projects.gitNodes.find((n) => n.workspaceId === project));
  $("gitProject").onchange = (e) => select(e.target.value);
  $("gitRefresh").onclick = async () => {
    const node = projects.gitNodes.find(n => n.workspaceId === project);
    if (node && !node.project.gitRoot) {
      try {
        const state = await api("workspace");
        if (node.workspaceId !== project || !projects.gitNodes.includes(node)) return;
        for (const item of state.projects) {
          if (item.id === project || item.externalFolder === project) {
            const entry = projects.gitNodes.find(n => n.workspaceId === item.id);
            if (entry) entry.project.gitRoot = item.gitRoot;
          }
        }
      } catch (error) {
        return message(error.message, true);
      }
    }
    disabled.delete(project);
    void open();
  };
  $("gitPanels").onchange = (e) => {
    if (e.target.value) panel(e.target.value);
    e.target.value = "";
  };
  for (const button of document.querySelectorAll(".gitClose"))
    button.onclick = () => panelDock.show(button.closest(".gitPanel").id, false);
  $("gitBranch").onchange = (e) => {
    const branch = e.target.value;
    render();
    if (branch) void mutate("switch", { branch }, {
      text: tr("Переключить репозиторий на ветку «{branch}»?", { branch: (branch) + "" }), title: tr("Переключение ветки"), yes: tr("Переключить"),
    });
  };
  $("gitCreate").onclick = () => action("create", tr("Создать ветку и переключиться"));
  $("gitAction").onchange = (e) => {
    const op = e.target.value,
      title = e.target.selectedOptions[0].text;
    e.target.value = "";
    if (op) action(op, title).catch((error) => message(error.message, true));
  };
  function showPatch(hash, parent) {
    if (!snapshot || writing) return message(tr("Обновите состояние Git."), true);
    $("gitPath").value = "";
    $("gitSource").value = "custom";
    $("gitRef").value = hash;
    controls();
    void preview(hash, parent);
  }

  /** The history of all files of the object that owns `path`. `exact` stands for the form or template itself, `from` for the commit with this path. */
  function showHistory(id, path, exact = false, from = "") {
    gitHistory.request({ id, path, exact, from });
    select(id, null, "history");
  }

  function showCommit(id, hash) {
    gitHistory.request({ id, hash });
    select(id, null, "history");
  }
  function clearPreview() {
    if (snapshot) ++sequence;
    gitFileDiff.clear();
    controls();
  }
  $("gitSource").onchange = () => {
    $("gitRef").value = "";
    clearPreview();
  };
  $("gitRef").oninput = clearPreview;
  $("gitPath").onfocus = () => void suggest();
  $("gitPath").oninput = () => {
    clearPreview();
    void suggest();
  };
  $("gitCompare").onclick = () => preview();
  $("gitRestore").onclick = () =>
    mutate(
      "restore",
      { path: path(), ref: ref() },
      {
        text: tr("Заменить «{value}» версией {value2}? Несохранённые в Git изменения файла будут потеряны.", { value: (path()) + "", value2: (ref()) + "" }),
        title: tr("Восстановление файла"),
        yes: tr("Заменить"),
        danger: true,
      },
    );
  const takeSide = (op, side) => mutate(op, { path: path() }, {
    text: tr("Заменить «{value}» {side}?", { value: (path()) + "", side: (side) + "" }), title: tr("Разрешение конфликта"), yes: tr("Заменить"), danger: true,
  });
  $("gitOurs").onclick = () => takeSide("ours", tr("нашей версией (ours)"));
  $("gitTheirs").onclick = () => takeSide("theirs", tr("другой версией (theirs)"));
  $("gitPushHead").onclick = () => action("push").catch((error) => message(error.message, true));
  $("gitMessage").onkeydown = (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      $("gitCommit").click();
    }
  };
  $("gitCommit").onclick = () =>
    mutate(
      "commit",
      { message: $("gitMessage").value, ...identities.get(project) },
      {
        text: tr("Зафиксировать содержимое индекса в ветке «{branchName}»?", { branchName: (snapshot.summary.branchName) + "" }),
        title: tr("Коммит"),
        yes: tr("Зафиксировать"),
      },
    );
  return { open, select, projectsChanged, commands, showComparison, showPatch, showHistory, showCommit, run, unavailable,
    historyMenu: historyOps.menu };
})();
