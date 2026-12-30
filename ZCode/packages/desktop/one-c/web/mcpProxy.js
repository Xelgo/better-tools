(() => {
  const field = id => document.getElementById("proxy" + id);
  const dialog = field("Dialog");
  const message = field("Message");
  const token = field("Token");
  const access = field("Access");
  const diagnostics = {
    stopped: tr("Подключение через прокси отключено"),
    connecting: tr("Подключение к прокси…"),
    connected: tr("Прокси на связи"),
    busy: tr("Выполняется запрос MCP"),
    network: tr("Сеть недоступна. Повтор через 3 секунды."),
    certificate: tr("Ошибка TLS. Проверьте имя узла, срок и цепочку сертификата."),
    unauthorized: tr("Ключ Better Tools неверен или отозван."),
    occupied: tr("Канал занят другой рабочей областью."),
    protocol: tr("Некорректный ответ прокси. Проверьте адрес."),
    timeout: tr("Истекло время ответа MCP. Проверьте операцию перед повтором."),
    adapter: tr("Адаптер MCP завершил работу."),
  };
  let timer, busy = false;

  function connectionCode() {
    const value = token.value.trim();
    if (!value.startsWith("BT1|")) return null;
    const parts = value.split("|");
    if (parts.length !== 4 || !/^https:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?$/.test(parts[1])) return null;
    return { address: parts[1], token: parts[2], certificate: parts[3] };
  }
  token.oninput = () => {
    const code = connectionCode();
    if (code) {
      field("Address").value = code.address;
      field("CA").value = "";
    }
    field("Address").readOnly = !!code;
    field("Trust").hidden = !!code?.certificate;
  };
  function clearToken() {
    token.value = "";
    token.oninput();
  }
  access.onchange = () => { field("Warning").hidden = access.value !== "full"; };
  function render(state) {
    const { running, status, lastPoll } = state;
    field("Open").toggleAttribute("data-connected", ["connected", "busy"].includes(status));
    field("Open").title = diagnostics[status];
    field("Start").hidden = running;
    field("Stop").hidden = !running;
    field("Secret").hidden = running;
    field("Trust").hidden = running || !!connectionCode()?.certificate;
    for (const id of ["Address", "CA", "Access"]) field(id).disabled = running;
    if (running) {
      field("Address").value = state.address;
      access.value = state.full ? "full" : "metadata";
      access.onchange();
    }
    field("State").textContent = [diagnostics[status],
      lastPoll && tr("Последний опрос · {time}", { time: new Date(lastPoll).toLocaleString() }),
    ].filter(Boolean).join(" · ");
  }
  async function run(op) {
    if (busy) return;
    busy = true;
    clearTimeout(timer);
    const body = { op };
    if (op !== "status") message.textContent = "";
    try {
      if (op === "start") {
        const code = connectionCode();
        if (!code && token.value.trim().startsWith("BT1|")) throw Error(tr("Проверьте код подключения и адрес HTTPS."));
        body.address = code?.address ?? field("Address").value.trim();
        if (!body.address.startsWith("https://")) throw Error(tr("Для подключения требуется HTTPS."));
        body.ca = field("CA").value.trim();
        body.full = access.value === "full";
        body.token = code?.token ?? token.value.trim();
        body.certificate = code?.certificate ?? "";
        clearToken();
      }
      const response = await apiFetch("mcp-proxy", {
        method: "POST", headers: { "X-1C-Editor": "1", "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (response.status === 403) throw Error(tr("MCP отключён"));
      const state = await response.json();
      if (!response.ok) throw Error(tr(state.error));
      render(state);
    } catch (error) {
      message.textContent = error.message;
      if (op === "status") field("State").textContent = tr("MCP недоступен");
    } finally {
      busy = false;
      if (dialog.open || field("Start").hidden) timer = setTimeout(() => run("status"), 2000);
    }
  }
  field("Open").onclick = () => {
    message.textContent = "";
    dialog.showModal();
    return run("status");
  };
  field("Start").onclick = () => run("start");
  field("Stop").onclick = () => run("stop");
  field("Close").onclick = () => dialog.close();
  dialog.onclose = clearToken;
})();
