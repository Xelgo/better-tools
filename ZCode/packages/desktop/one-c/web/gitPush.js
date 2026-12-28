window.gitAddressField = () => `<label class="wsField"><span>${esc(tr("Адрес репозитория"))}</span>
  <span class="wsInput">
    <input id="gitAddress" required autocomplete="off" placeholder="${esc(tr("HTTPS, SSH или путь к папке"))}">
    <button type="button" data-browse="folder" title="${esc(tr("Выбрать папку репозитория"))}">${icon("folder-open")}</button>
  </span>
</label>`;

window.openGitPush = function ({ head, branch, tracking, target, remotes }, root, submit) {
  const initial = remotes.find((r) => r.name === tracking) ||
    remotes.find((r) => r.name === "origin") || remotes[0];
  const title = head ? tr("Отправить HEAD") : tr("Настроить удалённый репозиторий");
  const apply = head ? tr("Отправить") : tr("Сохранить");
  const source = branch || tr("Отделённый HEAD");
  let offer;
  projects.modal(title, `
    <div id="gitPushForm">
      <div class="gitPushSource">
        <strong>${icon("git-branch")} ${esc(source)}</strong>
        ${head ? '<code>' + esc(head.slice(0, 10)) + '</code>' : ""}
        <div>${esc(root)}</div>
      </div>
      ${head ? "" : `<p>${esc(tr("Для отправки создайте первый коммит. Сейчас можно сохранить адрес репозитория."))}</p>`}
      <label class="wsField" ${remotes.length ? "" : "hidden"}>
        <span>${esc(tr("Репозиторий"))}</span>
        <select id="gitPushRemote">
          ${remotes.map((r) => '<option' + (r === initial ? ' selected' : '') + '>' + esc(r.name) + '</option>').join("")}
          <option value="">${esc(tr("Добавить репозиторий…"))}</option>
        </select>
      </label>
      <div class="wsField" id="gitPushDestination"><span>${esc(tr("Адрес отправки"))}</span><span id="gitPushUrl"></span></div>
      <div id="gitNewRemote">
        <label class="wsField"><span>${esc(tr("Имя репозитория"))}</span>
          <input id="gitRemote" required autocomplete="off" value="${remotes.some((r) => r.name === "origin") ? "" : "origin"}">
        </label>
        ${window.gitAddressField()}
        <p>${esc(tr("Укажите адрес без пароля или токена. Для входа Git использует системные учётные данные или ключ SSH."))}</p>
      </div>
      ${head ? `
        <label class="wsField"><span>${esc(tr("Целевая ветка"))}</span>
          <input id="gitTarget" required autocomplete="off" placeholder="${esc(tr("Имя ветки на сервере"))}">
        </label>
        ${branch ? `<label class="wsCheck"><input type="checkbox" id="gitTrack">${esc(tr("Отслеживать целевую ветку (upstream)"))}</label>` : ""}
        <p>${esc(tr("В отправку войдут только коммиты. Изменения в индексе и рабочей папке останутся локально."))}</p>
        <div id="gitPublish" hidden aria-live="polite">
          <strong id="gitPublishTitle"></strong>
          <p id="gitPublishNote"></p>
          <label class="wsField" id="gitVisibilityField"><span>${esc(tr("Видимость"))}</span>
            <select id="gitVisibility">
              <option value="private">${esc(tr("Приватный"))}</option>
              <option value="public">${esc(tr("Публичный"))}</option>
            </select>
          </label>
          <div id="gitPublicWarning" class="warning" hidden>${esc(tr("Исходники и история коммитов будут доступны всем."))}</div>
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
    $("wsApply").textContent = offer ? tr("Создание и отправка…") : head ? tr("Проверка и отправка…") : tr("Сохранение…");
    try {
      const proposal = await submit(head ? "pushBranch" : "remoteAdd", data);
      if (proposal) {
        offer = proposal;
        const github = offer.method === "github";
        $("gitPublishTitle").textContent = tr("Создать {repository}?", { repository: (offer.repository) + "" });
        $("gitPublishNote").textContent = tr("Проект не найден или скрыт из-за ограничений доступа. {value}",
          { value: (github ? tr("Создание на GitHub от имени {account}.", { account: (offer.account) + "" })
            : tr("GitLab и совместимые серверы могут создать проект при первом push. Видимость задаёт сервер. В GitLab по умолчанию проект приватный.")) + "" });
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
      $("wsApply").textContent = offer ? tr("Создать и отправить") : apply;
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
    $("gitPushUrl").textContent = remote?.url || tr("Требуется один адрес отправки");
    if (head) $("gitTarget").value = remote?.name === tracking && target ? target : branch;
    if ($("gitTrack")) $("gitTrack").checked = !tracking;
    validate();
  }
  $("gitPushForm").oninput = validate;
  $("gitPushRemote").onchange = choose;
  choose();
  (initial ? $("gitPushRemote") : $("gitAddress")).focus();
};
