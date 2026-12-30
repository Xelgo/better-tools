// A server import uses the DBMS login independently of the application's 1C login.
window.mountServerDatabase = (anchor, { field, select, post, changed, request, windowsSupported, suspend, resume }) => {
  const root = document.createElement("div");
  root.id = "wsDatabaseFields";
  root.hidden = true;
  root.innerHTML = `<p class="warning" id="wsDbWarning">${esc(tr("Экспериментальный режим, возможны сбои"))}</p>` +
    select(tr("СУБД"), "Dbms", [
    ["MSSQLServer", "Microsoft SQL Server"], ["PostgreSQL", "PostgreSQL"],
    ]) +
    field(tr("Сервер СУБД"), "DbServer") +
    field(tr("Имя базы в СУБД"), "DbName") +
    `<label class="wsCheck"><input type="checkbox" id="wsDbTrust">${esc(tr("Доверять сертификату сервера"))}</label>` +
    `<label class="wsCheck"><input type="checkbox" id="wsDbWindows">${esc(tr("Вход Windows"))}</label>` +
    field(tr("Пользователь СУБД"), "DbUser") +
    `<label class="wsField"><span>${esc(tr("Пароль СУБД"))}</span><span class="wsInput">` +
    '<input id="wsDbPassword" type="password" autocomplete="new-password" maxlength="1024"></span></label>' +
    `<label class="wsCheck"><input type="checkbox" id="wsKeepDbPassword">${esc(tr("Использовать сохранённый пароль СУБД"))}</label>` +
    `<label class="wsCheck"><input type="checkbox" id="wsDbIsolated">` +
    esc(tr("База отключена от кластера 1С и других автономных серверов")) + "</label>" +
    `<span>${esc(tr("Для ibcmd и ibsrv это обязательно. Одновременная работа с кластером может повредить базу."))}</span>` +
    `<span id="wsDbDebug" hidden>${esc(tr("Для отладки через ibsrv выберите тонкий клиент той же версии. Оставьте адрес и псевдоним пустыми. Для толстого клиента и подключения к запущенному сеансу нужен кластер."))}</span>` +
    `<button type="button" id="wsCheckDatabase">${esc(tr("Проверить подключение"))}</button>` +
    '<span role="status" id="wsDatabaseStatus"></span>';
  anchor.after(root);
  const dbms = $("wsDbms"), server = $("wsDbServer"), name = $("wsDbName"), user = $("wsDbUser");
  const windows = $("wsDbWindows"), password = $("wsDbPassword"), keep = $("wsKeepDbPassword");
  const button = $("wsCheckDatabase"), status = $("wsDatabaseStatus");
  let savedId, sourceId, selected, pending;
  // 返回上一步会在同一个对话框中替换表单，关闭时只能清理本次检查的字段。
  const trust = $("wsDbTrust"), isolated = $("wsDbIsolated");
  const local = () => ["localhost", "127.0.0.1"].includes(server.value.trim().toLowerCase().split(/[,\\/]/)[0]);
  const integrated = () => windowsSupported && dbms.value === "MSSQLServer" && windows.checked;
  function refresh() {
    trust.closest("label").hidden = dbms.value !== "MSSQLServer";
    windows.closest("label").hidden = !windowsSupported || dbms.value !== "MSSQLServer";
    user.closest("label").hidden = password.closest("label").hidden = integrated();
    keep.closest("label").hidden = integrated() || !savedId;
    password.disabled = keep.checked;
    password.placeholder = keep.checked ? tr("Пароль сохранён") : "";
    server.placeholder = dbms.value === "MSSQLServer" ? tr("Хост или хост,порт") : tr("Хост или хост:порт");
    status.textContent = "";
    if (pending) {
      if (pending.sent) {
        pending.cancel = post({ op: "cancelExtensionList", requestId: pending.id }).catch(() => {});
      }
      pending = null;
    }
  }
  function forget() {
    isolated.checked = false;
    savedId = undefined;
    keep.checked = false;
    password.value = "";
    refresh();
  }
  root.oninput = ({ target }) => {
    if (target === server || target === dbms) trust.checked = local();
    if (target === keep || target === windows) password.value = "";
    if ([server, name, dbms, user].includes(target)) forget();
    else refresh();
    changed();
  };
  $("wsFastExport").addEventListener("change", refresh);
  $("wsVersion").addEventListener("input", refresh);
  button.onclick = async () => {
    const check = { id: crypto.randomUUID() };
    const current = () => pending === check && root.isConnected && $("wsDialog").open;
    pending = check;
    button.disabled = true;
    status.textContent = tr("Проверяем подключение…");
    let success = false;
    try {
      // 等待列表停止时可能换库。失效的检查不能读取新表单，也不能恢复旧请求。
      await suspend?.();
      if (!current()) return;
      const base = { ...request(), directRead: true, useStandalone: false };
      check.sent = true;
      const result = await post({ op: "checkDatabase", requestId: check.id, base });
      if (current() && !result.stopped) {
        success = true;
        status.textContent = tr("Подключение установлено. Конфигурация доступна для чтения.");
      }
    } catch (error) {
      if (current()) status.textContent = error.message;
    } finally {
      if (check.cancel) await check.cancel;
      const checked = success && current();
      pending = null;
      button.disabled = false;
      resume?.(checked);
    }
  };
  $("wsDialog").addEventListener("close", forget, { once: true });
  return {
    reset(entry, id) {
      selected = entry?.kind === "server";
      const db = selected && entry.database;
      sourceId = db && id;
      savedId = db?.hasPassword && id;
      dbms.value = db?.dbms || "MSSQLServer";
      server.value = db?.server || (selected && entry.server || "").split(":")[0];
      name.value = db?.name || (selected && entry.ref || "");
      user.value = db?.user || "";
      windows.checked = windowsSupported && (db?.dbms === "MSSQLServer" ? !!db.windowsAuth : true);
      trust.checked = db?.trustServerCertificate ?? local();
      isolated.checked = !!db?.isolated;
      keep.checked = !!savedId;
      password.value = "";
      refresh();
    },
    show(enabled, held) {
      $("wsDbDebug").hidden = !held;
      const hidden = !selected || !enabled;
      if (hidden !== root.hidden) refresh();
      root.hidden = hidden;
    },
    forget,
    refresh,
    values(directRead) {
      if (!selected) return {};
      if (root.hidden) return { directRead: false, database: undefined, databaseFrom: sourceId || undefined };
      const db = { dbms: dbms.value, server: server.value.trim(), name: name.value.trim() };
      if (isolated.checked) db.isolated = true;
      if (db.dbms === "MSSQLServer") db.trustServerCertificate = trust.checked;
      if (integrated()) db.windowsAuth = true;
      else {
        db.user = user.value.trim();
        if (keep.checked) db.passwordFrom = savedId;
        else db.password = password.value;
      }
      return { directRead, database: db };
    },
  };
};

// Application properties have their own selector for reading a server base.
window.serverApplication = ({ field, select, post, val, login, windowsSupported, entry, id }) => {
  const label = document.createElement("label");
  label.className = "wsCheck";
  label.innerHTML = `<input type="checkbox" id="wsReadServer">${esc(tr("Импортировать через автономный сервер"))}`;
  $("wsUseStandalone").closest("label").before(label);
  const read = $("wsReadServer"), work = $("wsUseStandalone");
  const request = () => ({
    name: val("BaseName"), kind: val("Storage"), folder: val("Folder"),
    server: val("Server"), ref: val("Ref"), version: val("Version"), ...login.values(), ...db.values(read.checked),
  });
  const db = window.mountServerDatabase(label, {
    field, select, post, request, windowsSupported, changed: () => { $("wsError").textContent = ""; },
  });
  const keep = $("wsKeepConnection");
  const show = () => {
    login.show();
    read.disabled = work.disabled && !login.fastSupported;
    $("wsCheckDatabase").hidden = read.disabled;
    db.show(read.checked || work.checked, work.checked && keep.checked);
  };
  function reset() {
    label.hidden = val("Storage") !== "server";
    const same = entry.kind === val("Storage") && entry.server === val("Server") && entry.ref === val("Ref");
    read.checked = same && !!entry.directRead;
    db.reset(same ? entry : { kind: val("Storage"), server: val("Server"), ref: val("Ref") }, same && id);
    show();
  }
  $("wsVersion").addEventListener("input", show);
  read.onchange = show;
  work.addEventListener("change", show);
  keep.addEventListener("change", show);
  $("wsStorage").addEventListener("change", reset);
  for (const [from, to] of [["Server", "DbServer"], ["Ref", "DbName"]]) {
    const source = $("ws" + from), target = $("ws" + to);
    const guess = () => source.value.split(":")[0];
    let previous = guess();
    source.addEventListener("input", () => {
      if (target.value === previous) {
        target.value = guess();
        target.dispatchEvent(new Event("input", { bubbles: true }));
      } else db.forget();
      previous = guess();
    });
  }
  reset();
  return request;
};
