window.createProcesses = ({ modal, post, progress, refreshProgress, openReview }) => {
  const panel = $("processes");
  const toggle = $("toggleProcesses");
  const history = $("processSteps");
  const states = { running: tr("Выполняется"), done: tr("Готово"), error: tr("Ошибка"), review: tr("Требуется сравнение"),
    question: tr("Ожидает решения"), cancelled: tr("Отменено") };
  const icons = { running: "loader-circle", done: "circle-check", error: "circle-x", question: "circle-pause", cancelled: "circle-x" };
  const prompt = $("sessionQuestion");
  const apply = $("sessionApply");
  const cancel = $("sessionCancel");
  const list = $("processChains");
  const stages = $("processDetails");
  let opening;
  const stopping = new Set();
  const cleared = new Set();
  const deadlines = new Map();
  let expiry;
  let activeJobs = [];
  let selected;
  let expanded = false;
  let snapshot;
  let pending;
  let lastRun;
  let offered;
  let starting;

  async function run(body) {
    // A poll can see the new command before the launch request returns.
    const request = { status: $("status").firstChild };
    starting = request;
    try {
      const result = await post(body);
      progress({ ...result, request });
    } finally {
      if (starting === request) starting = null;
    }
  }

  function show(visible, activate = true) {
    panel.hidden = !visible;
    panelDock.refresh?.(visible && activate ? panel.id : null);
    const apps = $("wsPanel");
    if (!visible && panelDock.isActive(apps) && panelDock.together?.(panel, apps))
      panelDock.refresh(apps.id);
    editor?.layout();
  }
  toggle.onclick = () => show(!panelDock.isActive(panel));
  $("closeProcesses").onclick = () => show(false);

  function stopRequest(job) {
    if (job.state === "running" && job.process?.stopToken)
      return { op: "stopOperation", token: job.process.stopToken };
    if (job.state === "question") return { op: "sessionDecision", token: job.sessions.token, decision: "cancel" };
    if (job.review) return { op: "cancelMerge", token: job.review };
  }

  async function stop(job) {
    const request = stopRequest(job);
    if (!request || stopping.has(request.token)) return;
    stopping.add(request.token);
    render(snapshot);
    try {
      await post(request);
      // Fetch current rows in case another command started while the stop was in flight.
      await refreshProgress();
    } catch (error) {
      stopping.delete(request.token);
      render(snapshot);
      status(error.message, true);
    }
  }

  function items(value) {
    return value.chains || (value.state === "idle" ? [] : [value]);
  }

  // BSL 会复用链 ID，清理旧行时不能隐藏下一次启动。面板只过滤显示，不修改队列或日志。
  const runKey = item => JSON.stringify([item.chainId, item.process?.started]);
  const finished = item => ["done", "error", "cancelled"].includes(item.state);
  function visible(value) {
    clearTimeout(expiry);
    const now = Date.now();
    let next = Infinity;
    const jobs = items(value).filter(item => {
      if (!finished(item)) return true;
      const key = runKey(item);
      if (cleared.has(key)) return false;
      if (item.state !== "done") return true;
      const end = item.process?.ended;
      if (!deadlines.has(key)) deadlines.set(key, (end ? end * 1000 : now) + 60000);
      const due = deadlines.get(key);
      if (due <= now) return false;
      next = Math.min(next, due);
      return true;
    });
    if (next < Infinity) expiry = setTimeout(() => render(snapshot), next - now);
    return jobs;
  }

  const engines = {
    designer: tr("Конфигуратор"),
    designerAgent: tr("Агент Конфигуратора"),
    ibcmd: tr("Автономный сервер (ibcmd)"),
    ibsrv: tr("Агент ibsrv"),
    rac: "rac",
  };
  const fileNumber = count => count.toLocaleString(document.documentElement.lang);
  function stepInfo(step) {
    const parts = [];
    if (step.engine) parts.push(engines[step.engine] || step.engine);
    if (step.threads === 1) parts.push(tr("один поток"));
    if (step.cores) parts.push(tr("доступно ядер: {count}", { count: step.cores }));
    if (step.exporting) parts.push(tr("Выгружено файлов: {count}", { count: fileNumber(step.files) }));
    if (step.state === "running" && step.fileCount > step.files)
      parts.push(tr("Осталось файлов: {count}", { count: fileNumber(step.fileCount - step.files) }));
    else if (step.state === "running" && step.previousFiles > step.files)
      parts.push(tr("Осталось примерно {count} файлов", { count: fileNumber(step.previousFiles - step.files) }));
    return parts.join(" · ");
  }

  function breakdown(run) {
    if (run?.platformMs == null) return "";
    return tr("1С {platform} · IDE {ide}", {
      platform: duration(0, run.platformMs / 1000), ide: duration(0, run.ideMs / 1000),
    });
  }

  function summary(select, run, running) {
    const step = running && run?.steps?.at(-1);
    const live = step?.state === "running";
    const info = live ? stepInfo(step) : breakdown(run);
    const detail = select.lastElementChild;
    detail.hidden = !info && !live;
    detail.replaceChildren();
    if (live) {
      const clock = document.createElement("time");
      clock.textContent = duration(step.started);
      detail.append(clock, " ", step.title);
    }
    if (info) detail.append((live ? " · " : "") + info);
  }

  function render(value, pick) {
    const jobs = visible(value);
    const previous = snapshot;
    const fresh = previous !== value;
    snapshot = value;
    const choice = (fresh && value.selectedChain) || selected;
    const job = pick || jobs.find((item) => item.chainId === choice) ||
      jobs.find((item) => item.chainId === value.chainId) || jobs[0] || {state: "idle", message: ""};
    if (pick) expanded = job.chainId !== selected || !expanded;
    else if (job.chainId !== selected || !jobs.length) expanded = false;
    selected = job.chainId;
    const active = new Set(jobs.map((item) => stopRequest(item)?.token));
    for (const token of stopping) if (!active.has(token)) stopping.delete(token);
    const rows = new Map([...list.querySelectorAll(".processChain")].map((row) => [row.dataset.chain, row]));
    for (const item of jobs) {
      const key = item.chainId || "current";
      let row = rows.get(key);
      if (!row) {
        row = document.createElement("div");
        row.className = "processChain";
        row.dataset.chain = key;
        row.innerHTML = '<button class="chainSelect" aria-controls="processDetails processMessages">' +
          icon("chevron-right") + '<strong></strong><span role="status"></span><time></time><small hidden></small></button>' +
          '<button class="chainStop">' + icon("x") + "</button>";
        list.append(row);
      }
      rows.delete(key);
      const [select, cancel] = row.children;
      let action = row.querySelector(".bslAction");
      const path = item.bslProject && projects.nodes.find(p => p.workspaceId === item.bslProject)?.cfg?.path;
      if (path && ["error", "cancelled"].includes(item.state) && !bslContext.installing) {
        if (!action) {
          action = document.createElement("button");
          action.className = "bslAction";
          row.append(action);
        }
        action.textContent = item.missing ? tr("Установить…") : tr("Подробнее…");
        action.onclick = () => bslContext.details(path);
      } else action?.remove();
      const [, title, state, time] = select.children;
      const run = item.process;
      const name = run?.title || item.message.split("\n")[0];
      const request = stopRequest(item);
      const waiting = item.stopping || stopping.has(request?.token);
      const chosen = item === job;
      const open = chosen && expanded;
      if (open && row.nextElementSibling !== stages) row.after(stages);
      row.toggleAttribute("data-selected", open);
      row.dataset.state = item.state;
      select.setAttribute("aria-expanded", String(open));
      title.id = chosen ? "processTitle" : "";
      state.id = chosen ? "processState" : "";
      title.textContent = item.operation ? item.operation + " · " + name : name;
      select.title = title.textContent;
      state.textContent = waiting ? tr("Остановка…") : states[item.state];
      if (item.bsl && item.state === "running") {
        state.textContent = item.message;
        const percent = run?.steps.at(-1)?.percent;
        if (percent != null) state.textContent += " · " + percent + "%";
      }
      if (item.removal) {
        const count = run.steps.at(-1)?.files ?? 0;
        state.textContent += tr(" · Удалено файлов · {count}", { count: String(count) });
        cancel.hidden = true;
      }
      if (item.missing) state.textContent = tr("Не установлен");
      time.textContent = run ? duration(run.started, run.ended) : "";
      summary(select, run, item.state === "running" && !item.bsl && !item.cache);
      cancel.disabled = (!request && !item.cancel) || waiting;
      cancel.setAttribute("aria-label", tr("Остановить операцию · {textContent}", { textContent: (title.textContent) + "" }));
      cancel.title = item.cancel || item.bsl ? tr("Остановить") : item.cache ? tr("Остановить расчёт кеша") : tr("Остановить принудительно. Возможна частичная запись изменений.");
      if (item.bslProject) cancel.title = tr("Отменить запуск BSL Analyzer");
      cancel.onclick = item.cancel || (() => stop(item));
      select.onclick = () => render(snapshot, item);
      row.oncontextmenu = finished(item) ? event => projects.menuAt(event, [[tr("Очистить"), "trash-2", () => {
        cleared.add(runKey(item));
        render(snapshot);
      }]]) : null;
      if (chosen && (pick || (fresh && value.selectedChain))) row.scrollIntoView({ block: "nearest" });
    }
    for (const row of rows.values()) row.remove();
    indicator(value, jobs, activeJobs, previous);
    const promptAllowed = !stopping.has(stopRequest(job)?.token) && ((pick && expanded) ||
      !jobs.some((other) => other !== job && !other.cache && !other.bsl && !other.removal && ["running", "review", "question"].includes(other.state)));
    details(job, promptAllowed);
    if (pick && expanded) revealSteps();
    if (job.review && promptAllowed) openReview(job.review);
  }

  function revealSteps() {
    opening?.cancel();
    const row = stages.previousElementSibling;
    const height = stages.offsetHeight;
    // Reserve room for the selected header and its steps, even at the bottom of a long list.
    if (stages.getBoundingClientRect().bottom > list.getBoundingClientRect().bottom)
      row.scrollIntoView({ block: "start" });
    if (height && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      opening = stages.animate([{ height: "0px", opacity: 0.4 }, { height: height + "px", opacity: 1 }],
        { duration: 130, easing: "ease-out" });
    }
  }

  function duration(started, ended) {
    const elapsed = Math.max(0, (ended ?? Date.now() / 1000) - started);
    if (ended != null && elapsed > 0 && elapsed < 1) return tr("<1 с");
    const seconds = Math.floor(elapsed);
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }

  function renderSteps(steps) {
    // Keep finished rows and text selections stable across polls.
    for (let i = history.childElementCount; i < steps.length; i++) {
      const row = document.createElement("div");
      row.className = "processRow";
      history.prepend(row);
    }
    for (let i = steps.length - 1; i >= 0; i--) {
      const row = history.children[steps.length - i - 1];
      const step = steps[i];
      if (row.dataset.state && row.dataset.state !== "running") break;
      row.dataset.state = step.state;
      const files = (step.fileCount && !step.exporting ? tr(" · {files} из {fileCount} файлов", { files: (step.files) + "", fileCount: (step.fileCount) + "" }) : "") +
        (step.reused != null ? tr(" · Из кеша: {reused} · Вычислено: {value}", { reused: (step.reused) + "", value: (step.files - step.reused) + "" }) : "");
      const info = step.state === "running" ? "" : stepInfo(step);
      const note = info ? "<small>" + esc(info) + "</small>" : "";
      const command = step.command ? "<code>" + esc(step.command) + "</code>" : "";
      const code = step.code == null ? "<span>—</span>" : '<span class="processCode">' + step.code + "</span>";
      row.innerHTML = '<div class="processAction"><i title="' + states[step.state] + '">' + icon(icons[step.state]) +
        "</i><div>" + esc(step.title) + files + note + command + "</div></div><time>" +
        esc(duration(step.started, step.ended)) + "</time>" + code;
    }
  }

  function details(job, promptAllowed) {
    const run = job.process;
    if (job.state !== "question" && pending) {
      pending = null;
      prompt.close();
    }
    const empty = job.state === "idle";
    $("processEmpty").hidden = !empty;
    $("processBody").hidden = empty;
    stages.hidden = $("processMessages").hidden = empty || !expanded;
    if (empty) return;
    $("processMessages").lastChild.textContent = job.review ? tr("Сравнить…") : tr("Сообщения");
    if (lastRun !== run?.started || history.dataset.chain !== job.chainId) {
      history.dataset.chain = job.chainId;
      history.replaceChildren();
      $("processHistory").scrollTop = 0;
      lastRun = run?.started;
      if (run && panel.hidden && !job.build && !job.cache && !job.bsl) show(true, false);
    }
    panel.dataset.state = job.state;
    $("processMessages").onclick = () => job.review ? openReview(job.review) :
      modal(tr("Сообщения"), "<pre>" + esc(job.message) + "</pre>", tr("Готово"), () => {});
    $("processError").hidden = !["error", "cancelled"].includes(job.state);
    const error = job.message.split("\nВыполнено ранее")[0];
    const prefix = run?.title + " · ";
    $("processError").textContent = error.startsWith(prefix) ? error.slice(prefix.length) : error;
    $("processHistory").hidden = !run;
    const bar = $("processBar");
    bar.parentElement.hidden = !run && job.state !== "running";
    bar.max = run?.total || 1;
    if (run && (run.done || job.state !== "running")) bar.value = run.done;
    else bar.removeAttribute("value");
    $("processCount").textContent = run ? tr("Этапов выполнено {done} из {total}", { done: (run.done) + "", total: (run.total) + "" }) : "";
    if (run?.modules) $("processCount").textContent = job.message;
    if (run) renderSteps(run.steps);
    $("processSessions").hidden = !job.sessions?.rows.length && job.state !== "question";
    if (job.sessions) {
      $("processSessions").textContent = job.state === "question" ? tr("Принять решение…") :
        tr("Сеансы базы ({length})…", { length: (job.sessions.rows.length) + "" });
      $("processSessions").onclick = () => sessions(job.sessions);
      if (!promptAllowed) return;
      if (!panelDock.isActive(panel)) show(true);
      if (job.state === "question") {
        ask(job.sessions);
      } else if (job.sessions.rows.length && offered !== run.started) {
        offered = run.started;
        requestAnimationFrame(() => {
          if (lastRun === run.started && !document.querySelector("dialog[open]")) sessions(job.sessions);
        });
      }
    }
  }

  function ask(data) {
    if (pending?.token === data.token) return;
    pending = data;
    const terminate = data.decision === "terminate";
    const local = data.kind === "file";
    const file = local && !terminate;
    const terminationWarning = local
      ? tr("Будут завершены показанные сеансы. Несохранённые изменения могут быть потеряны.")
      : tr("1С может отключить и тех, кто подключится после показа списка. Несохранённые изменения могут быть потеряны.");
    $("sessionHeading").textContent = tr("Активные сеансы · {name}", { name: (data.name) + "" });
    $("sessionPrompt").textContent = file
      ? tr("В базе работают пользователи. Попросите их выйти и повторите обновление.")
      : terminate
      ? tr("Для обновления нужен монопольный доступ. Завершить сеансы и продолжить?")
      : tr("База по-прежнему занята. После выхода пользователей повторить обновление?");
    $("sessionProject").textContent = data.action + (data.rows.length ? tr(" · Активных сеансов — {length}", { length: (data.rows.length) + "" }) : "");
    $("sessionClients").hidden = !data.rows.length;
    $("sessionClients").replaceChildren(...data.rows.map(text => {
      const item = document.createElement("li");
      item.textContent = text;
      return item;
    }));
    $("sessionNotice").hidden = file;
    $("sessionWarning").textContent = file ? "" : terminate ? terminationWarning
      : tr("Попросите пользователей закрыть 1С. Повторная попытка пройдёт без принудительного завершения сеансов.");
    $("sessionError").textContent = "";
    apply.textContent = file ? tr("Повторить") : terminate ? tr("Завершить сеансы и обновить") : tr("Повторить обновление");
    apply.disabled = cancel.disabled = false;
    if (!prompt.open) prompt.showModal();
    cancel.focus();
  }

  async function answer(decision) {
    if (!pending || apply.disabled) return;
    const current = pending;
    apply.disabled = cancel.disabled = true;
    try {
      const next = await post({ op: "sessionDecision", token: current.token, decision });
      if (pending === current) progress(next);
    } catch (error) {
      if (pending !== current) return;
      $("sessionError").textContent = error.message;
      apply.disabled = cancel.disabled = false;
    }
  }
  apply.onclick = () => answer(pending?.decision);
  cancel.onclick = () => answer("cancel");
  prompt.oncancel = event => {
    event.preventDefault();
    void answer("cancel");
  };

  function sessions(data) {
    if (data.token) return ask(data);
    const rows = data.rows.map(text => "<li>" + esc(text) + "</li>").join("");
    modal(tr("Активные сеансы · {name}", { name: (data.name) + "" }),
      `<p>${esc(tr("На момент блокировки платформа сообщила о сеансах ({count}).", { count: data.rows.length }))}</p>` +
      '<ol class="sessionRows">' + rows + "</ol>", tr("Готово"), () => {});
  }

  function update(job, active) {
    // BSL 独立于平台命令，不能阻止更新、调试或修改工作区。
    const bsl = (job.bslProcesses || []).filter(item => !item.missing || !bslContext.installing);
    const scan = window.bslDiagnostics?.scanProcess();
    if (scan) bsl.push(scan);
    const callers = window.bslDiagnostics?.scanProcess(true);
    if (callers) bsl.push(callers);
    const background = [...(job.removals || []), ...bsl];
    if (background.length) {
      job = {...job, chains: [...items(job), ...background]};
      active = [...active, ...background.filter(item => item.state === "running")];
    }
    const keys = new Set([...items(job), ...(job.bslProcesses || [])].map(runKey));
    for (const key of cleared) if (!keys.has(key)) cleared.delete(key);
    for (const key of deadlines.keys()) if (!keys.has(key)) deadlines.delete(key);
    activeJobs = active;
    render(job);
    // 首次进度快照可能早于 BSL 启动，返回时启动通知已经发出，仍需继续轮询。
    return active.length > 0 || bslContext.installing || bslContext.starting;
  }

  function indicator(job, jobs, active, previous) {
    const indicator = $("wsProgress");
    const current = active.find((item) => !item.cache && !item.bsl) || active[0] ||
      jobs.find(item => item.chainId === job.chainId) || jobs.find(item => item.state === "error") ||
      jobs.find(item => !item.bsl && !item.cache) || {state: "idle", message: ""};
    indicator.hidden = current.state === "idle";
    indicator.classList.toggle("warning", current.state === "error");
    indicator.title = current.message;
    let text = states[current.state];
    if (active.length > 1) text = tr("Выполняется · {length}", { length: (active.length) + "" });
    else if (current.removal)
      text = current.state === "running" ? tr("Удаление исходников…") : states[current.state];
    else if (current.bsl)
      text = current.missing ? tr("Нет BSL Analyzer") : current.state === "error" ? tr("Ошибка BSL") : "BSL…";
    else if (current.state === "running")
      text = current.cache ? tr("Расчёт кеша…") : current.build ? tr("Сборка…") : tr("Команда выполняется…");
    else if (current.review) text = tr("Сравнить изменения базы…");
    else if (current.identical) text = tr("Различий нет");
    else if (current.state === "done") text = current.build ? tr("Сборка завершена") : tr("Команда выполнена");
    else if (current.state === "error") text = current.build ? tr("Ошибка сборки") : tr("Ошибка команды");
    else if (current.state === "cancelled") text = tr("Операция отменена");
    indicator.textContent = text || "";
    if (job === previous || indicator.hidden || current.cache || current.bsl) return;
    const last = previous && items(previous).find(item => item.chainId === current.chainId);
    const request = job.request || starting;
    // status() replaces the text node even if the new text is identical.
    if (!last && request && request.status !== $("status").firstChild) return;
    const message = current.message.split("\n")[0];
    if (current.build && current.state !== "error" && showsSkipped()) return;
    if (!last || last.state !== current.state || last.message.split("\n")[0] !== message)
      status(message, current.state === "error", false);
  }

  return { update, show, run };
};
