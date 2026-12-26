// The history uses the same writer, confirmation window and conflict view as the index.
window.createGitOps = ({ current, project, request, mutate, message }) => {
  const labels = {
    branch: [tr("Создать ветку здесь…"), "git-branch", tr("Создать")],
    tag: [tr("Создать метку…"), "tag", tr("Создать")],
    switch: [tr("Перейти на ветку"), "arrow-right", tr("Перейти")],
    pick: [tr("Перенести в текущую ветку"), "git-commit-horizontal", tr("Перенести")],
    revert: [tr("Отменить коммит"), "undo-2", tr("Отменить коммит")],
    amend: [tr("Изменить последний коммит…"), "pencil", tr("Изменить")],
    delete: [tr("Удалить ветку"), "trash-2", tr("Удалить")],
  };
  const title = (action, info) => action === "delete" && info.tag ? tr("Удалить метку") : labels[action][0];
  const unsaved = () => tabs.some(t => t.dirty || t.saving) ? tr("Сохраните изменения в редакторе") : "";

  function confirm(action, target, info, snapshot, lost) {
    if (current() !== snapshot) throw Error(tr("Откройте меню заново."));
    const id = project();
    const ref = info.ref.replace(/^refs\/(heads|tags)\//, "");
    const explanation = {
      pick: tr("Git перенесёт изменения в ветку {branch} отдельным коммитом.", { branch: (info.branch) + "" }),
      revert: tr("Git создаст в ветке {branch} новый коммит с обратными изменениями.", { branch: (info.branch) + "" }),
      switch: tr("Перейти на ветку {ref}?", { ref: (ref) + "" }),
      delete: info.tag ? tr("Удалить метку {ref} только на этом компьютере?", { ref }) : tr("Удалить ветку {ref} только на этом компьютере?", { ref }),
    };
    let fields = "<p>" + esc(snapshot.summary.repoRoot) + "</p>";
    if (lost) fields += `<p>${esc(tr("После перехода эти коммиты останутся без ветки и метки. Создать для них ветку?"))}</p><ul>` +
      lost.map(line => "<li>" + esc(line) + "</li>").join("") + "</ul>";
    else fields += "<p><code>" + target.hash.slice(0, 10) + "</code> · " + esc(info.message.split("\n")[0]) + "</p>";
    if (action === "branch" || action === "tag")
      fields += '<label class="wsField"><span>' + (action === "tag" ? tr("Имя метки") : tr("Имя ветки")) +
        '</span><input id="gitNewName" required autocomplete="off"></label>';
    else if (action === "amend")
      fields += `<p>${esc(tr("Git проверит серверы и заменит последний коммит ветки {branch}.", { branch: info.branch }))}</p>` +
        `<textarea id="gitAmendMessage" aria-label="${esc(tr("Сообщение коммита"))}" rows="5" required>` + esc(info.message) +
        "</textarea><p>" + (info.staged.length ? `${esc(tr("В коммит войдут файлы из индекса"))}</p><ul>` +
          info.staged.map(name => "<li>" + esc(name) + "</li>").join("") + "</ul>" : `${esc(tr("Индекс пуст. Изменится только сообщение."))}</p>`);
    else fields += "<p>" + esc(explanation[action]) + "</p>";
    projects.modal(lost ? tr("Коммиты вне ветки") : title(action, info), fields, lost ? tr("Создать ветку") : labels[action][2], async () => {
      const state = current();
      if (!state || project() !== id || state.summary.repoRoot !== snapshot.summary.repoRoot ||
          state.summary.branchName !== snapshot.summary.branchName) throw Error(tr("Откройте меню заново."));
      const error = await mutate("historyAction", {
        ...target, action, token: info.token, name: $("gitNewName")?.value, message: $("gitAmendMessage")?.value,
      });
      if (error) throw Error(error);
    });
  }

  async function saveDetached({ head, lost }) {
    const snapshot = current(), target = { hash: head };
    const info = await request("historyOptions", target);
    if (!snapshot) throw Error(tr("Обновите состояние Git."));
    confirm("branch", target, info, snapshot, lost);
  }

  let serial = 0;
  // A click elsewhere can close the menu before Git has finished reading the references.
  document.addEventListener("pointerdown", () => { serial++; });
  document.addEventListener("keydown", e => { if (e.key === "Escape") serial++; });
  async function menu(event, target) {
    event.preventDefault();
    const snapshot = current(), id = ++serial;
    if (!snapshot) return message(tr("Дождитесь обновления Git."), true);
    try {
      const info = await request("historyOptions", target);
      if (id !== serial || current() !== snapshot || $("wsDialog").open) return;
      const items = Object.keys(labels).map(action => {
        const reason = info.reasons[action] || (!["branch", "tag"].includes(action) && unsaved());
        return [title(action, info), labels[action][1], () => confirm(action, target, info, snapshot), !!reason, reason];
      });
      projects.menuAt(event, items);
      for (const hint of $("wsMenu").querySelectorAll("small")) {
        hint.parentElement.title = hint.textContent;
        hint.parentElement.setAttribute("aria-description", hint.textContent);
      }
    } catch (error) {
      if (id === serial && current() === snapshot) message(error.message, true);
    }
  }

  function controls(snapshot, ready) {
    const pending = snapshot?.pending;
    $("gitPending").hidden = !pending;
    if (!pending) return;
    const names = { pick: tr("Перенос коммита"), revert: tr("Отмена коммита") };
    const text = $("gitPendingText");
    text.title = pending.error || "";
    text.textContent = [names[pending.action], ...pending.files, text.title.split("\n")[0]].filter(Boolean).join(" · ");
    const reason = unsaved() || (!ready ? tr("Выполняется операция Git") : "");
    $("gitAbort").title = reason || pending.abortReason || "";
    $("gitAbort").disabled = !!$("gitAbort").title;
    $("gitContinue").title = reason || (pending.files.length
      ? tr("Разрешите конфликты и добавьте файлы в индекс") : "");
    $("gitContinue").disabled = !!$("gitContinue").title;
  }

  function finish(abort) {
    const pending = current()?.pending;
    if (!pending) return;
    return mutate(abort ? "abortHistory" : "finishHistory", { pendingId: pending.id }, {
      title: "Git", text: abort ? tr("Прервать операцию и вернуть файлы в прежнее состояние?")
        : tr("Продолжить операцию с содержимым индекса?"),
      yes: abort ? tr("Прервать") : tr("Завершить", {}, "finish"), danger: abort,
    });
  }
  $("gitAbort").onclick = () => finish(true);
  $("gitContinue").onclick = () => finish(false);
  function unavailable(op, snapshot) {
    if (!snapshot || !["stash", "stashApply", "stashDrop", "fetch"].includes(op)) return "";
    if (snapshot.pending) return tr("Сначала завершите текущую операцию Git");
    if (op === "fetch") return snapshot.remotes.length ? "" : tr("Нет удалённого репозитория");
    if (op !== "stash" && !snapshot.stashes.length) return tr("Нет спрятанных изменений");
    const dirty = snapshot.stagedChanges.length || snapshot.unstagedChanges.length;
    if (op === "stash" && !dirty) return tr("Нет изменений в проекте");
    if (op === "stashApply" && dirty) return tr("Сначала зафиксируйте или спрячьте изменения");
    return "";
  }
  return { menu, controls, unsaved, unavailable, saveDetached };
};
