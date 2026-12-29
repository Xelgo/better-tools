// A continuation is local to the initiating window. Never reconstruct it from process history.
window.createDebugLaunch = ({ post, progress, currentApp, selectedExternal, revision, modal, note, busy, alertError }) => {
  let pending;

  function valid(request) {
    const selected = request.externalProject ? selectedExternal() === request.externalProject : currentApp()?.id === request.app.id;
    return revision() === request.revision && selected &&
      !debugTools.connected();
  }

  async function submit(request, command) {
    if (!valid(request)) throw Error(tr("Приложение или сеанс изменились. Повторите запуск отладки."));
    if (pending || busy(request.app)) throw Error(tr("Дождитесь завершения текущей операции."));
    const { app, profile } = request;
    let params = {};
    if (command === "debug") params = debugTools.quickOptions(profile);
    else if (command === "update") params = { syncMode: "auto", confirm: app.id };
    if (request.externalProject) {
      params.externalProject = request.externalProject;
      params.buildId = request.buildId;
    }
    pending = { request, command };
    try {
      const result = await post({ op: "run", id: app.id, command, ...params });
      if (command === "debug") {
        progress(result);
        await debugTools.started(params.debugSettings);
        pending = undefined;
        if (result.openReport) status(tr("Откройте отчёт в клиенте 1С через «Файл → Открыть» · {path}", { path: result.openReport }), true);
      } else {
        if (command === "update" && $("debugSkipUpdate")) $("wsDialog").close();
        pending.chain = result.selectedChain;
        progress(result);
      }
    } catch (error) {
      pending = undefined;
      throw error;
    }
  }

  const unsaved = (app) => unsavedTabs(app.updates).length > 0;

  function offer(request, reason) {
    const ids = request.app.updates, list = unsavedTabs(ids);
    modal(tr("Запуск отладки"), note(request.app.base.name + " · " + reason) +
      note(tr("Обновить базу перед запуском отладки?")) + unsavedList(list, ids) +
      `<button type="button" id="debugSkipUpdate">${esc(tr("Запустить без обновления"))}</button>`,
      list.length ? tr("Сохранить, обновить и запустить") : tr("Обновить и запустить"), async () => {
        await saveTabs(unsavedTabs(ids));
        await submit(request, "update");
      });
    $("debugSkipUpdate").onclick = async () => {
      const button = $("debugSkipUpdate");
      button.disabled = true;
      try {
        await submit(request, "debug");
        if (button.isConnected) $("wsDialog").close();
      } catch (error) {
        button.disabled = false;
        if (button.isConnected) $("wsError").textContent = error.message;
        else alertError(error);
      }
    };
  }

  async function external(app, externalProject) {
    if (pending || debugTools.connected()) return;
    if (!app) throw Error(tr("Проверьте приложение сборки внешнего объекта."));
    if (unsavedTabs([externalProject]).length) throw Error(tr("Сохраните внешний объект перед отладкой."));
    const profile = ideSettings.profile();
    if (profile?.client === "attach") throw Error(tr("Выберите профиль с запуском клиента 1С."));
    if (app.base.kind === "server" && !(app.base.useStandalone && app.base.keepConnection) && !profile?.url) {
      ideSettings.open("debug");
      $("wsError").textContent = tr("Укажите сервер отладки в конфигурации запуска.");
      return;
    }
    const request = { app, profile, externalProject, revision: revision() };
    pending = { request };
    try {
      const job = await post({ op: "buildForDebug", id: app.id, externalProject });
      request.buildId = job.externalBuilds[externalProject].buildId;
      progress(job, true);
    } catch (error) {
      pending = undefined;
      throw error;
    }
  }

  function observe(chains, builds) {
    const launch = pending?.request;
    if (launch?.buildId && !pending.command) {
      const result = builds?.[launch.externalProject];
      if (result?.buildId === launch.buildId && ["queued", "running"].includes(result.state)) return;
      pending = undefined;
      if (result?.buildId !== launch.buildId || result.state !== "done") return;
      if (unsavedTabs([launch.externalProject]).length) {
        alertError(Error(tr("Сохраните внешний объект перед отладкой.")));
        return;
      }
      submit(launch, "debug").catch(alertError);
      return;
    }
    if (!pending?.chain) return;
    const { chain, request, command } = pending;
    const job = chains.find(item => item.chainId === chain);
    if (job && ["running", "question", "review"].includes(job.state)) return;
    pending = undefined;
    if (!job || job.applicationId !== request.app.id || job.state !== "done" || !valid(request)) return;
    if (command === "update" && !job.synchronized) return;
    if (command === "debugCheck" && typeof job.debugReason !== "string") return;
    if (document.querySelector("dialog[open]")) {
      status(tr("Закройте диалог и повторите запуск отладки."), true);
      return;
    }
    if (job.debugReason || unsaved(request.app)) {
      offer(request, job.debugReason || tr("В проекте есть несохранённые изменения."));
    } else {
      submit(request, "debug").catch(alertError);
    }
  }

  function start(app) {
    if (pending || debugTools.connected()) return;
    const profile = ideSettings.profile();
    const request = { app, revision: revision(), profile };
    if (profile?.client === "attach") return submit(request, "debug").catch(alertError);
    if (app.base.kind === "server" && !(app.base.useStandalone && app.base.keepConnection) && !profile?.url) {
      ideSettings.open("debug");
      $("wsError").textContent = tr("Укажите сервер отладки в конфигурации запуска.");
      return;
    }
    if (unsaved(app)) return offer(request, tr("В проекте есть несохранённые изменения."));
    submit(request, "debugCheck").catch(alertError);
  }

  return { start, external, observe };
};
