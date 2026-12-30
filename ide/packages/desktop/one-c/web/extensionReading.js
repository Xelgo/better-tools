// 读取方式和登录用户可以变，勾选和项目名只属于这一个库。
window.extensionBaseKey = (base) => {
  if (base.kind === "file") return JSON.stringify([base.kind, base.folder]);
  const address = [base.kind, base.server, base.ref];
  if (base.directRead) address.push(base.database.dbms, base.database.server, base.database.name);
  return JSON.stringify(address);
};

window.createExtensionTable = ({ app, box, bindBrowse, changed, address }) => {
  let rows = [];
  const lists = new Map();
  box.oninput = () => {
    for (const { item, box: pick, input } of rows) {
      item.checked = pick.checked;
      item.label = input.value;
    }
    changed();
  };
  function hide() {
    rows = [];
    box.replaceChildren();
  }
  function render(names) {
    const id = address();
    const previous = new Map(lists.get(id)?.map(item => [item.name, item]));
    lists.set(id, names.map(name => previous.get(name) || { name, checked: false, label: app ? "" : name }));
    display();
  }
  function display() {
    const items = lists.get(address());
    if (!items) return;
    if (!items.length) {
      box.textContent = tr("Расширений нет");
      return;
    }
    box.innerHTML =
      '<table><thead><tr><th scope="col"><label><input type="checkbox" id="wsAllExtensions" ' +
      `aria-label="${esc(tr("Выбрать все расширения"))}">${esc(tr("Имя расширения"))}</label></th>` +
      '<th scope="col">' + (app ? tr("Папка XML") : tr("Имя проекта")) + '</th></tr></thead><tbody></tbody></table>';
    $("wsAllExtensions").oninput = (e) => {
      for (const row of rows) row.box.checked = e.target.checked;
    };
    columnWidths.table(box);
    const table = box.querySelector("tbody");
    rows = items.map((item, i) => {
      const { name } = item;
      const row = table.insertRow();
      row.innerHTML = '<td><label><input type="checkbox">' + esc(name) + '</label></td>' +
        '<td>' + (app ? `<span class="wsInput"><input aria-label="${esc(tr("Папка XML ·"))} ` + esc(name) +
          `" autocomplete="off"><button type="button" data-browse="folder" title="${esc(tr("Обзор…"))}">` +
          icon("folder-open") + '</button></span>' : `<input aria-label="${esc(tr("Имя проекта расширения"))}">`) +
        '<div class="warning" role="alert" id="wsExtError' + i + '"></div></td>';
      const [pick, input] = row.querySelectorAll("input");
      pick.value = name;
      pick.checked = item.checked;
      input.value = item.label;
      input.setAttribute("aria-describedby", "wsExtError" + i);
      return { item, box: pick, input, error: row.querySelector(".warning") };
    });
    if (app) bindBrowse(box);
  }
  function restore() {
    if (!app && !rows.length) display();
    changed();
  }
  return {
    hide, render, restore,
    get rows() { return rows; },
    // 进度会替换表格。导入和校验始终读同一份选择，XML 只发送可见的行。
    get items() { return app && !rows.length ? [] : lists.get(address()) || []; },
  };
};

window.createExtensionReading = ({ button, box, post, prepare, table, changed }) => {
  const { hide, render, restore } = table;
  const dialog = $("wsDialog");
  const open = () => box.isConnected && dialog.open;
  const failed = new Set();
  let wanted = null, worker = null, suspended = false;
  let press;

  function progress() {
    const start = Date.now();
    const tick = () => {
      box.textContent = tr("Получение списка расширений… {value} с", { value: String(Math.floor((Date.now() - start) / 1000)) });
    };
    tick();
    return setInterval(tick, 1000);
  }

  // 等待旧请求和取消的两个答复后再取最新选择，避免 A 停止期间选了 C 仍启动 B。
  async function run() {
    try {
      while (wanted?.source && open()) {
        const job = wanted;
        if (!job.manual && !job.checked && failed.has(job.login)) break;
        job.requestId = crypto.randomUUID();
        job.timer = progress();
        let result, error;
        try {
          result = await post({ op: "listExtensions", requestId: job.requestId, ...job.source });
        } catch (e) {
          // 接口只返回错误文本。所有失败都禁止用同一组凭据自动重试。
          failed.add(job.login);
          error = e;
        } finally {
          clearInterval(job.timer);
        }
        if (job.cancel) {
          await job.cancel;
          continue;
        }
        if (!open()) break;
        box.replaceChildren();
        if (error) $("wsError").textContent = error.message;
        else if (!result.stopped) {
          render(result.extensions);
        }
        break;
      }
    } finally {
      dialog.removeEventListener("close", close);
      worker = null;
      if (!wanted?.pending) wanted = null;
      if (open()) {
        idle();
        changed();
      }
    }
  }

  function idle() {
    button.textContent = tr("Обновить список");
    box.setAttribute("aria-busy", String(!!worker));
  }

  function replace(next) {
    if (wanted?.requestId) {
      // 已撤销的请求不再拥有窗口，取消失败也不能覆盖新库的提示。
      clearInterval(wanted.timer);
      wanted.cancel = post({ op: "cancelExtensionList", requestId: wanted.requestId }).catch(() => {});
    }
    if (wanted && !next && open()) {
      idle();
      box.replaceChildren();
    }
    wanted = next;
    if (next?.source) {
      hide();
      $("wsError").textContent = "";
      button.textContent = tr("Остановить");
      box.setAttribute("aria-busy", "true");
      if (!worker) {
        dialog.addEventListener("close", close);
        worker = run();
      }
    }
    if (open()) changed();
    return worker;
  }

  function close() {
    replace(null);
  }

  function start(manual = false, checked = false) {
    if (!open()) return;
    const job = prepare(manual, checked);
    if (!job || (!manual && !job.checked && failed.has(job.login))) return;
    if (job.pending) return replace(job);
    if (suspended) return;
    if (press) press.handled = true;
    replace({ ...job, manual });
  }

  // 选择后可能还在恢复导入方式，期间的 input 会清空同一个 wanted。
  function ready() {
    if (!wanted?.pending || suspended) return;
    wanted = null;
    start();
  }

  // pointerdown 之后失焦才提交密码。即使读取在 click 前已完成，也只执行一次。
  button.onpointerdown = () => { press = { job: wanted }; };
  button.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") press = { job: wanted };
  };
  button.onpointercancel = button.onblur = () => { press = undefined; };
  button.onclick = () => {
    const down = press;
    press = undefined;
    if (down && (down.handled || down.job !== wanted)) return;
    if (!wanted) return start(true);
    replace(null);
    restore();
  };

  return {
    get busy() { return !!worker; },
    get suspended() { return suspended; },
    auto: () => start(),
    ready,
    manual: () => start(true),
    close,
    invalidate() {
      hide();
      $("wsError").textContent = "";
      replace(null);
    },
    suspend() {
      suspended = true;
      const interrupted = !!wanted;
      const stopped = replace(null);
      if (interrupted) restore();
      return stopped;
    },
    resume(checked = false) {
      suspended = false;
      if (!open()) return;
      changed();
      if (checked) start(false, true);
      else ready();
    },
  };
};
