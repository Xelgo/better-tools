window.openGitPush = function ({ head, branch, tracking, target, remotes }, root, submit) {
  const initial = remotes.find((r) => r.name === tracking) ||
    remotes.find((r) => r.name === "origin") || remotes[0];
  const title = head ? "Отправить HEAD" : "Настроить удалённый репозиторий";
  const apply = head ? "Отправить" : "Сохранить";
  const source = branch || "Отделённый HEAD";
  let offer;
  projects.modal(title, `
    <div id="gitPushForm">
      <div class="gitPushSource">
        <strong>${icon("git-branch")} ${esc(source)}</strong>
        ${head ? '<code>' + esc(head.slice(0, 10)) + '</code>' : ""}
        <div>${esc(root)}</div>
      </div>
      ${head ? "" : "<p>Для отправки создайте первый коммит. Сейчас можно сохранить адрес репозитория.</p>"}
      <label class="wsField" ${remotes.length ? "" : "hidden"}>
        <span>Репозиторий</span>
        <select id="gitPushRemote">
          ${remotes.map((r) => '<option' + (r === initial ? ' selected' : '') + '>' + esc(r.name) + '</option>').join("")}
          <option value="">Добавить репозиторий…</option>
        </select>
      </label>
      <div class="wsField" id="gitPushDestination"><span>Адрес отправки</span><span id="gitPushUrl"></span></div>
      <div id="gitNewRemote">
        <label class="wsField"><span>Имя репозитория</span>
          <input id="gitRemote" required autocomplete="off" value="${remotes.some((r) => r.name === "origin") ? "" : "origin"}">
        </label>
        <label class="wsField"><span>Адрес репозитория</span>
          <span class="wsInput">
            <input id="gitAddress" required autocomplete="off" placeholder="HTTPS, SSH или путь к папке">
            <button type="button" data-browse="folder" title="Выбрать папку репозитория">${icon("folder-open")}</button>
          </span>
        </label>
        <p>Укажите адрес без пароля или токена. Для входа Git использует системные учётные данные или ключ SSH.</p>
      </div>
      ${head ? `
        <label class="wsField"><span>Целевая ветка</span>
          <input id="gitTarget" required autocomplete="off" placeholder="Имя ветки на сервере">
        </label>
        ${branch ? '<label class="wsCheck"><input type="checkbox" id="gitTrack">Отслеживать целевую ветку (upstream)</label>' : ""}
        <p>В отправку войдут только коммиты. Изменения в индексе и рабочей папке останутся локально.</p>
        <div id="gitPublish" hidden aria-live="polite">
          <strong id="gitPublishTitle"></strong>
          <p id="gitPublishNote"></p>
          <label class="wsField" id="gitVisibilityField"><span>Видимость</span>
            <select id="gitVisibility">
              <option value="private">Приватный</option>
              <option value="public">Публичный</option>
            </select>
          </label>
          <div id="gitPublicWarning" class="warning" hidden>Исходники и история коммитов будут доступны всем.</div>
        </div>
      ` : ""}
    </div>`, apply, async () => {
    const remote = selected();
    const data = remote ? { remote: remote.name, stamp: remote.stamp } : {
      remote: $("gitRemote").value.trim(),
      address: $("gitAddress").value.trim(),
    };
    if (head) Object.assign(data, {
      head, source: branch, branch: $("gitTarget").value.trim(), track: !!$("gitTrack")?.checked,
    });
    if (offer) {
      data.createRemote = offer;
      if (offer.method === "github") data.visibility = $("gitVisibility").value;
    }
    $("wsApply").textContent = offer ? "Создание и отправка…" : head ? "Проверка и отправка…" : "Сохранение…";
    try {
      const proposal = await submit(head ? "pushBranch" : "remoteAdd", data);
      if (proposal) {
        offer = proposal;
        const github = offer.method === "github";
        $("gitPublishTitle").textContent = "Создать " + offer.repository + "?";
        $("gitPublishNote").textContent = "Проект не найден или скрыт из-за ограничений доступа. " +
          (github ? "Создание на GitHub от имени " + offer.account + "."
            : "GitLab и совместимые серверы могут создать проект при первом push. Видимость задаёт сервер. В GitLab по умолчанию проект приватный.");
        $("gitVisibilityField").hidden = !github;
        $("gitVisibility").value = "private";
        $("gitPublicWarning").hidden = true;
        $("gitPublish").hidden = false;
        $("gitPublish").scrollIntoView({ block: "nearest" });
        return false;
      }
    } catch (error) {
      resetOffer();
      throw error;
    } finally {
      $("wsApply").textContent = offer ? "Создать и отправить" : apply;
    }
  });

  function selected() {
    return remotes.find((r) => r.name === $("gitPushRemote").value);
  }

  function resetOffer() {
    offer = null;
    if (head) $("gitPublish").hidden = true;
    $("wsApply").textContent = apply;
  }

  function validate(event) {
    if (event?.target.id === "gitVisibility") {
      $("gitPublicWarning").hidden = $("gitVisibility").value !== "public";
      return;
    }
    resetOffer();
    $("wsError").textContent = "";
    const remote = selected();
    $("wsApply").disabled = (head && !$("gitTarget").value.trim()) ||
      (remote ? !head || !remote.stamp : !$("gitRemote").value.trim() || !$("gitAddress").value.trim());
  }

  function choose() {
    const remote = selected();
    $("gitNewRemote").hidden = !!remote;
    $("gitRemote").disabled = $("gitAddress").disabled = !!remote;
    $("gitPushDestination").hidden = !remote;
    $("gitPushUrl").textContent = remote?.url || "Требуется один адрес отправки";
    if (head) $("gitTarget").value = remote?.name === tracking && target ? target : branch;
    if ($("gitTrack")) $("gitTrack").checked = !tracking;
    validate();
  }
  $("gitPushForm").oninput = validate;
  $("gitPushRemote").onchange = choose;
  choose();
  (initial ? $("gitPushRemote") : $("gitAddress")).focus();
};
