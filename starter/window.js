const $ = (selector) => document.querySelector(selector);
const list = $("#list");
const search = $("#search");
const edit = $("#edit");
const deletion = $("#deletion");
const deleteFolder = $("#deleteFolder");
let entries = [];
let selected, parentFolder, creating;
let pathSeparator = "\\";
let pending = false;
let savedSettings;
let deletedVersion;
let info = { versions: [], releases: [] };
const manager = $("#versions");
const updates = $("#updates");
const foot = $("#versions .foot");
const errorText = foot.querySelector(".error");
const filter = $("#filter");
let analyzer;
const analyzerStates = {
  installed: "Установлен", missing: "Не установлен", damaged: "Файл повреждён",
  disabled: "Отключён", override: "Задан отдельный файл", unsupported: "Нет готовой сборки",
  error: "Не удалось проверить", running: "Идёт установка",
};

function fillVersions(preferred = "") {
  const versions = new Set(info.versions);
  if (preferred) versions.add(preferred);
  const latest = info.versions[0];
  const label = latest ? "Последняя (" + latest + ")" : "Последняя установленная";
  const select = $("#ideVersion");
  select.replaceChildren(new Option(label, ""));
  for (const v of versions) select.add(new Option(v, v));
  select.value = preferred;
}

// A command for the terminal has its own field and button. The output of the IDE is folded when it is not the only hint.
function showError(node, { error, command, details }) {
  node.textContent = error;
  if (command) {
    const code = document.createElement("code");
    const copy = document.createElement("button");
    code.textContent = command;
    copy.type = "button";
    copy.textContent = "Скопировать";
    copy.onclick = async () => {
      const result = await window.starter.command("copyCommand", { command });
      copy.textContent = result.error ? "Не удалось скопировать" : "Скопировано";
      copy.title = result.error || "";
    };
    node.append(code, copy);
  }
  if (details) {
    const block = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Подробности";
    block.open = !command;
    block.append(summary, details);
    node.append(block);
  }
}

function packageRow(name, status, action, title, kind, version) {
  const row = document.createElement("div");
  row.className = "package";
  const caption = document.createElement("strong");
  caption.textContent = name;
  const note = document.createElement("span");
  note.textContent = status;
  row.append(caption, note);
  if (action) {
    const button = document.createElement("button");
    button.className = action;
    button.textContent = title;
    button.onclick = () => action === "uninstall" ? askDeletion("IDE " + version, info.paths[version], version)
      : manage(action, { kind, version });
    row.append(button);
  }
  return row;
}

// Rust sorts each product by its three version numbers.
function newer(version, current) {
  if (!current) return true;
  const parts = current.split(".");
  for (const [index, value] of version.split(".").entries()) {
    const difference = Number(value) - Number(parts[index]);
    if (difference) return difference > 0;
  }
  return false;
}

function activeIDE() {
  const choice = edit.open ? $("#ideVersion").value : entries.find(e => e.path === selected)?.ideVersion;
  if (info.versions.includes(choice)) return choice;
  return info.resolved[choice] || info.versions[0];
}

function displaySummary() {
  $("#installPath").value = $("#installPath").title = info.directory;
  const ide = activeIDE();
  const summary = (label, current, kind) => {
    const next = info.releases.find(r => r.kind === kind);
    if (kind === "starter" && info.update) return label + " · готова " + info.update;
    if (!next) return label;
    if (!newer(next.version, current)) return label + " · нет обновлений";
    return label + " · доступна " + next.version;
  };
  $("#summary").textContent = summary(ide ? "IDE " + ide : "IDE не установлена", ide, "ide") + "\n"
    + summary("Стартер " + info.starterVersion, info.starterVersion, "starter");
}

function chooseVersion(version) {
  if (!edit.open) return manage("useVersion", { version, path: selected });
  $("#ideVersion").value = version;
  updates.close();
  manager.close();
}

function installedRow(version) {
  const active = (selected || edit.open) && activeIDE() === version;
  const row = packageRow("IDE " + version, active ? "Выбрана" : "Установлена", "uninstall", "Удалить", "ide", version);
  const remove = row.lastElementChild;
  const folder = document.createElement("button");
  folder.textContent = "Открыть папку";
  folder.title = info.paths[version];
  folder.onclick = () => manage("ideFolder", { version });
  if (!active && (selected || edit.open)) {
    const choose = document.createElement("button");
    choose.textContent = "Выбрать";
    choose.title = edit.open ? "Для рабочей области в настройках" : "Для " + selected;
    choose.onclick = () => chooseVersion(version);
    row.insertBefore(choose, remove);
  }
  row.insertBefore(folder, remove);
  return row;
}

function releaseRow({ kind, version, date }, latest) {
  const ide = kind === "ide";
  const current = ide ? activeIDE() : info.starterVersion;
  const name = (ide ? "IDE " : "Стартер ") + version;
  const present = ide ? info.versions.includes(version) : !newer(version, info.update || current);
  const label = current && newer(version, current) && (latest || !ide) ? "Обновить" : "Установить";
  let status = date ? date.split("-").reverse().join(".") : "";
  if (latest) status = current ? "Сейчас " + current : "Не установлена";
  if (latest && version === current) status = ide ? "Установлена" : "Установлен";
  else if (ide && present) status += " · установлена";
  const row = packageRow(name, status, !present && "install", label, kind, version);
  if (latest && !present) row.lastElementChild.classList.add("primary");
  return row;
}

function displayHistory() {
  const history = $("#history");
  const term = filter.value.trim().toLowerCase();
  history.replaceChildren();
  for (const kind of ["ide", "starter"]) {
    const group = info.releases.filter(r => r.kind === kind);
    for (const release of group.slice(1)) {
      if (kind === "ide" ? info.versions.includes(release.version)
        : [info.starterVersion, info.update].includes(release.version)) continue;
      const row = releaseRow(release, false);
      if (row.textContent.toLowerCase().includes(term)) history.append(row);
    }
  }
  $("#older").hidden = !term && !history.childElementCount;
  if (!history.childElementCount) history.textContent = "Ничего не найдено";
}

function displayPackages() {
  $("#source").textContent = info.source;
  const latest = $("#latest");
  latest.replaceChildren();
  for (const kind of ["ide", "starter"]) {
    const next = info.releases.find(r => r.kind === kind);
    const current = kind === "ide" ? activeIDE() : info.starterVersion;
    if (kind === "starter" && info.update)
      latest.append(packageRow("Стартер " + info.update, "Сейчас " + current, "restart", "Перезапустить"));
    else if (next) latest.append(releaseRow(next, true));
    else latest.append(packageRow(kind === "ide" ? "IDE" : "Стартер", current || "Не установлена"));
  }
  const packages = $("#packages");
  packages.replaceChildren(...info.versions.map(installedRow));
  if (!info.versions.length) packages.textContent = "IDE не установлена.";
  displayHistory();
}

filter.oninput = displayHistory;

function openUpdates(action) {
  if (pending) return;
  filter.value = "";
  $("#older").open = false;
  info = { ...info, releases: [], source: "" };
  displaySummary();
  displayPackages();
  updates.querySelector(".dialogTitle").append(theme.parentElement);
  updates.append(foot);
  updates.showModal();
  updates.dataset.source = action;
  $("#catalog").scrollTop = 0;
  void manage(action);
}

updates.onclose = () => {
  manager.querySelector(".dialogTitle").append(theme.parentElement);
  manager.append(foot);
  errorText.textContent = $("#progress").textContent = "";
  if (manager.open) {
    displayAnalyzer();
    $("#" + updates.dataset.source).focus();
  }
};

function displayPython({ state = "", status = "Проверяем…", note = "", install } = {}) {
  const row = $("#python");
  row.dataset.state = state;
  row.replaceChildren(...packageRow("Python для IDE", status, install && "install", "Установить…").childNodes);
  if (install) {
    const button = row.querySelector("button");
    // The answer can come during another command, which enables all buttons at its end.
    button.disabled = manager.ariaBusy === "true";
    button.onclick = () => askPython({ status, install });
  }
  $("#pythonNote").textContent = note;
}

function displayAnalyzer(retry = false) {
  const row = $("#analyzer");
  const note = $("#analyzerNote");
  row.replaceChildren();
  row.dataset.state = analyzer?.state || "";
  note.textContent = "";
  const { path, state, version, size, message } = analyzer || {};
  const available = ["installed", "missing", "damaged", "running"].includes(state);
  const status = [analyzerStates[state] || "Проверяем…", available && version,
    available && size && Math.round(size / 1048576) + " МБ"].filter(Boolean).join(" · ");
  const action = { missing: "analyzerInstall", damaged: "analyzerInstall", error: "analyzer", running: "analyzer" }[state];
  const title = { error: "Повторить", damaged: "Повторить", running: "Проверить" }[state] || "Скачать";
  row.append(...packageRow("BSL Analyzer", status, action, retry ? "Повторить" : title).childNodes);
  note.textContent = state === "running" ? "" : message || "";
  if (action) row.querySelector("button").onclick = () => manage(action, { path });
}

// The selection can change while another command is running, so check it after every command.
function readAnalyzer() {
  if (pending || !manager.open || (analyzer && analyzer.path === selected)) return;
  analyzer = { path: selected };
  void manage("analyzer", { path: selected });
}

function showManager(result) {
  info = result.info;
  if (result.entries) {
    entries = result.entries;
    search.value = "";
    render(result.selected);
  }
  if (!result.entries) render();
  displaySummary();
  displayPython();
  analyzer = undefined;
  displayAnalyzer();
  $("#progress").textContent = "";
  errorText.textContent = "";
  if (!manager.open) manager.showModal();
  readAnalyzer();
}

async function manage(action, data) {
  if (pending) return;
  pending = true;
  errorText.textContent = "";
  const progress = $("#progress");
  analyzerRuns = action === "analyzerInstall";
  const dialog = updates.open ? updates : manager;
  $("#cancel").textContent = analyzerRuns ? "Остановить" : "Отменить";
  if (analyzerRuns) {
    $("#analyzer").dataset.state = "running";
    $("#analyzer span").textContent = analyzerStates.running;
  }
  let outcome = "";
  progress.textContent = ({
    online: "Проверяем выпуски на GitHub…", uninstall: "Удаляем IDE…",
    install: info.source ? "Проверяем и устанавливаем пакет…" : "Скачиваем и проверяем пакет…",
    analyzer: "Проверяем BSL Analyzer…", analyzerInstall: "Скачиваем BSL Analyzer…",
  })[action] || "";
  const focused = document.activeElement;
  dialog.ariaBusy = "true";
  for (const b of dialog.querySelectorAll("button, input")) b.disabled = true;
  try {
    const result = await window.starter.command(action, data);
    if (result.cancelled) {
      outcome = result.error;
      return;
    }
    if (result.error) throw Error(result.error);
    if (result.analyzer) {
      analyzer = { path: data.path, ...result.analyzer };
      displayAnalyzer();
    }
    if (result.info) {
      info = result.info;
      if (result.entries) entries = result.entries;
      render();
      displaySummary();
      if (updates.open) displayPackages();
      if (edit.open) fillVersions($("#ideVersion").value);
      if (result.refreshed && !info.releases.length) outcome = "Доступных выпусков нет.";
      if (action === "directory") outcome = "Установленные версии остались на прежних местах.";
    }
  } catch (error) {
    errorText.textContent = error.message;
    if (analyzerRuns) displayAnalyzer(true);
    if (action === "analyzer") {
      analyzer = { path: data.path, state: "error" };
      displayAnalyzer();
    }
  } finally {
    pending = false;
    dialog.ariaBusy = "false";
    if (analyzerRuns && $("#analyzer").dataset.state === "running") displayAnalyzer();
    meter.hide();
    $("#cancel").hidden = true;
    progress.textContent = outcome;
    for (const b of dialog.querySelectorAll("button, input")) b.disabled = false;
    const main = ["online", "local"].includes(action) && ($("#latest button") || $("#done"));
    const retry = (analyzerRuns || action === "analyzer" && analyzer?.state === "error") && $("#analyzer button");
    (main || retry || (focused.isConnected && dialog.contains(focused) ? focused : $("#done"))).focus();
    readAnalyzer();
  }
}

const size = bytes => bytes < 1048576 ? Math.ceil(bytes / 1024) + " КБ"
  : (bytes / 1048576).toLocaleString("ru", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + " МБ";

function timeLeft(seconds) {
  if (seconds < 60) return "осталось " + Math.max(5, Math.ceil(seconds / 5) * 5) + " с";
  return seconds < 3600 ? "осталось " + Math.ceil(seconds / 60) + " мин" : "осталось больше часа";
}

/** The stage of an installation, its bar and the numbers of the download. */
function createMeter(note, bar, cancel) {
  const numbers = bar.nextElementSibling;
  let step, last, samples, timer;
  function count() {
    const { done = 0, total = 0, percent } = last;
    const parts = total ? [Math.floor(done / total * 100) + " %", size(done) + " из " + size(total)]
      : done ? [size(done)] : Number.isFinite(percent) ? [percent + " %"] : [];
    if (done) {
      // The speed of the last five seconds does not jump.
      const now = performance.now();
      samples.push([now, done]);
      while (samples.length > 2 && now - samples[1][0] >= 5000) samples.shift();
      const time = (now - samples[0][0]) / 1000;
      const speed = (done - samples[0][1]) / time;
      if (time >= 1 && done !== total) {
        parts.push(speed ? size(speed) + "/с" : "сервер не отвечает");
        if (speed && total) parts.push(timeLeft((total - done) / speed));
      }
    }
    numbers.textContent = parts.join(" · ");
  }
  return {
    show(event, prefix = "") {
      last = event;
      const { done, total, percent } = event;
      const value = total ? done / total * 100 : percent;
      if (Number.isFinite(value)) bar.value = value;
      else bar.removeAttribute("value");
      bar.hidden = false;
      cancel.hidden = false;
      if (step !== event.step) {
        step = event.step;
        samples = [];
        // The status is a live region: announce the steps, not every percent.
        note.textContent = prefix + step;
        cancel.disabled = false;
        count();
      }
      if (event.cancel === false) cancel.disabled = true;
      // The numbers change less often than the bar, so they can be read.
      timer ??= setInterval(count, 500);
    },
    hide() {
      clearInterval(timer);
      timer = step = undefined;
      note.textContent = numbers.textContent = "";
      bar.hidden = true;
    },
    cancel() {
      cancel.disabled = true;
      note.textContent = "Отменяем…";
      void window.starter.cancel();
    },
  };
}

const pythonSetup = $("#pythonSetup");
const meter = createMeter($("#progress"), $("#percent"), $("#cancel"));
const pythonMeter = createMeter($("#pythonStep"), $("#pythonPercent"), $("#pythonCancel"));
let analyzerRuns = false;
$("#cancel").onclick = meter.cancel;
window.starter.onProgress(event => {
  if (pythonSetup.open) pythonMeter.show(event);
  else meter.show(event, analyzerRuns ? "BSL Analyzer · " : "");
});
let pythonArea;

// With an area the IDE opens right after the installation.
function askPython({ status, install }, area) {
  if (pending && !area) return;
  pythonArea = area;
  $("#pythonTitle").textContent = "Установить Python " + install.version + "?";
  $("#pythonReason").textContent = status;
  $("#pythonSize").textContent = Math.round(install.size / 1048576);
  $("#pythonNext").hidden = !area;
  pythonSetup.querySelector(".error").textContent = "";
  if (!pythonSetup.open) pythonSetup.showModal();
}

function offerPython(result) {
  info = result.info;
  entries = result.entries;
  search.value = "";
  render(result.selected);
  askPython(result.offer, result.selected);
}

async function installPython() {
  if (pending) return;
  pending = true;
  const [button, cancel, error] = ["#pythonInstall", "#pythonCancel", ".error"].map(s => pythonSetup.querySelector(s));
  let ready = false, outcome = "";
  error.textContent = "";
  $("#pythonStep").textContent = "Соединяемся с python.org…";
  button.disabled = true;
  try {
    const result = await window.starter.command("pythonInstall");
    if (result.cancelled) {
      outcome = result.error;
      return;
    }
    if (result.error) throw Error(result.error);
    displayPython(result.python);
    ready = true;
  } catch (err) {
    error.textContent = err.message;
  } finally {
    pending = false;
    pythonMeter.hide();
    $("#pythonStep").textContent = outcome;
    button.disabled = cancel.disabled = false;
    button.focus();
  }
  if (ready) pythonSetup.close();
  if (ready && pythonArea) return void command("launch", { path: pythonArea });
  readAnalyzer();
}

$("#pythonInstall").onclick = installPython;
$("#pythonCancel").onclick = () => {
  if (!pending) return pythonSetup.close();
  pythonMeter.cancel();
};
pythonSetup.oncancel = event => { if (pending) event.preventDefault(); };
// Without a click in between the browser closes the dialog after a few Escapes even if `cancel` is prevented.
document.addEventListener("keydown", event => { if (pending && event.key === "Escape") event.preventDefault(); });
window.starter.onOffer(offerPython);
window.starter.onPython(displayPython);
window.starter.onManage(showManager);
window.starter.onError(result => showError($("#error"), result));
manager.oncancel = event => { if (pending) event.preventDefault(); };
$("#done").onclick = () => (updates.open ? updates : manager).close();
for (const action of ["online", "local"]) $("#" + action).onclick = () => openUpdates(action);
$("#directory").onclick = () => manage("directory");
$("#manager").onclick = $("#editVersions").onclick = () => command("manager");

const theme = $("#theme");
let savedTheme;

// The native starter opens the page already in the saved theme.
function showTheme(name) {
  theme.value = savedTheme = name;
  theme.parentElement.hidden = false;
  $("#dark").media = { light: "not all", dark: "all" }[name] || "(prefers-color-scheme: dark)";
}

// Works during a download too: the window answers by itself.
theme.onchange = async () => {
  const result = await window.starter.command("theme", { theme: theme.value });
  errorText.textContent = result.error || "";
  showTheme(result.theme || savedTheme);
};

const proxy = $("#proxy");
const proxyFields = ["Mode", "Type", "Host", "Port", "Login", "Password"].map(name => $("#proxy" + name));
let savedProxy;

function updateProxy() {
  const [mode, type, host, port, login, password] = proxyFields;
  const manual = mode.value === "manual";
  $("#proxyFields").hidden = !manual;
  $("#proxySystem").hidden = mode.value !== "system";
  // Hidden fields must not stop the form.
  for (const field of proxyFields.slice(1)) field.disabled = !manual;
  // A saved password belongs to one address and one login.
  const same = savedProxy.login && [[type, "type"], [host, "host"], [port, "port"], [login, "login"]]
    .every(([field, name]) => field.value.trim() === savedProxy[name]);
  password.placeholder = same && (savedProxy.secret || savedProxy.session) ? "Сохранён" : "";
  $("#proxyNote").textContent = !same ? ""
    : savedProxy.session ? "В системе нет защищённого хранилища. Пароль не записан на диск и действует до закрытия стартера."
      : savedProxy.reenter && !password.value ? "Стартеру недоступен сохранённый пароль. Введите его снова." : "";
}

async function proxyCommand(action) {
  if (pending) return;
  pending = true;
  const error = (action === "proxy" ? manager : proxy).querySelector(".error");
  const note = $("#proxyNote");
  const form = proxy.querySelector("fieldset");
  const focused = document.activeElement;
  error.textContent = "";
  note.textContent = action === "proxyTest" ? "Проверяем доступ к GitHub…" : "";
  // A closed form is about to open, and a disabled one cannot take the focus.
  form.disabled = action !== "proxy";
  try {
    const [mode, type, host, port, login, password] = proxyFields.map(field => field.value);
    const data = action === "proxy" ? {} : { mode, type, host, port, login, password };
    const result = await window.starter.command(action, data);
    if (result.error) throw Error(result.error);
    if (action === "proxyTest") {
      note.textContent = "GitHub доступен.";
      return;
    }
    savedProxy = result.proxy;
    const { mode: savedMode, type: savedType = "http", host: savedHost = "", port: savedPort = "", login: savedLogin = "" } = savedProxy;
    [savedMode, savedType, savedHost, savedPort, savedLogin, ""].forEach((value, i) => { proxyFields[i].value = value; });
    updateProxy();
    if (action === "proxy") {
      proxy.querySelector(".error").textContent = "";
      proxy.showModal();
    } else if (!savedProxy.session) proxy.close();
  } catch (err) {
    note.textContent = "";
    error.textContent = err.message;
  } finally {
    pending = false;
    form.disabled = false;
    // A disabled element loses the focus.
    focused.focus();
    readAnalyzer();
  }
}

$("#proxyOpen").onclick = () => proxyCommand("proxy");
$("#proxyTest").onclick = () => { if (proxy.querySelector("form").reportValidity()) void proxyCommand("proxyTest"); };
proxy.querySelector("form").onsubmit = event => {
  event.preventDefault();
  void proxyCommand("proxySave");
};
for (const field of proxyFields) field.oninput = updateProxy;
proxy.oncancel = event => { if (pending) event.preventDefault(); };

function lastLaunch(timestamp) {
  if (!timestamp) return "";
  const date = new Date(timestamp);
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString())
    return date.toLocaleTimeString("ru", { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === yesterday.toDateString()) return "Вчера";
  return date.toLocaleDateString("ru", {
    day: "numeric",
    month: "short",
    year: date.getFullYear() !== today.getFullYear() ? "numeric" : undefined,
  });
}

function select(row) {
  const previous = $(".selected");
  previous?.classList.remove("selected");
  previous?.setAttribute("aria-selected", "false");
  selected = row?.dataset.path;
  for (const button of document.querySelectorAll("footer button")) button.disabled = !row;
  if (row) {
    row.classList.add("selected");
    row.setAttribute("aria-selected", "true");
    list.setAttribute("aria-activedescendant", row.id);
    row.scrollIntoView({ block: "nearest" });
  } else {
    list.removeAttribute("aria-activedescendant");
  }
  $("#error").textContent = "";
}

function showVersion(badge, preferred) {
  const version = preferred ? info.resolved[preferred] : info.versions[0];
  if (version) {
    badge.textContent = "IDE " + version;
    badge.title = preferred && preferred !== version
      ? "Выбрана IDE " + preferred + " · Запустится IDE " + version
      : info.paths[version];
  } else {
    badge.textContent = "Нет IDE";
    badge.classList.add("missing");
    badge.title = 'Установить IDE можно в окне "Настройки"';
  }
}

function render(preferred = selected) {
  const term = search.value.toLowerCase().trim();
  const results = entries.filter((item) => (item.name + " " + item.path).toLowerCase().includes(term));
  results.sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.lastUsed - a.lastUsed);
  list.replaceChildren();
  let active;
  results.forEach((item, index) => {
    const row = $("#row").content.firstElementChild.cloneNode(true);
    row.id = "workspace-" + index;
    row.dataset.path = item.path;
    row.setAttribute("aria-selected", "false");
    const avatar = row.querySelector(".avatar");
    const words = item.name.split(/[\s_.-]+/).filter(Boolean);
    avatar.textContent = (
      words.length > 1 ? words[0][0] + words[1][0] : item.name.slice(0, 2)
    ).toUpperCase();
    avatar.dataset.color = [...item.path].reduce((sum, c) => sum + c.codePointAt(0), 0) % 5;
    row.querySelector("strong").textContent = item.name;
    if (!item.pinned) row.querySelector("svg").remove();
    row.querySelector(".path").textContent = item.path;
    showVersion(row.querySelector(".ideBadge"), item.ideVersion);
    row.title = item.name + "\n" + item.path;
    const time = row.querySelector("time");
    time.textContent = lastLaunch(item.lastUsed);
    if (item.lastUsed) time.title = "Последний запуск " + new Date(item.lastUsed).toLocaleString("ru");
    row.onclick = () => {
      list.focus();
      select(row);
    };
    row.ondblclick = () => command("launch");
    list.append(row);
    if (item.path === preferred) active = row;
  });
  $("#empty").hidden = results.length > 0;
  $("#empty strong").textContent = term ? "Ничего не найдено" : "Пока нет рабочих областей";
  $("#empty span").textContent = term
    ? "Измените название или путь в поиске."
    : "Создайте новую область или добавьте существующую папку.";
  select(active || list.firstElementChild);
}

async function command(action, values = {}) {
  if (pending) return;
  pending = true;
  const modal = $("dialog[open]");
  const error = modal ? modal.querySelector(".error") : $("#error");
  error.textContent = "";
  try {
    const path = selected;
    const result = await window.starter.command(action, { path, ...values });
    if (result.error) {
      showError(error, result);
      return;
    }
    if (result.parent && action === "list") parentFolder = result.parent;
    if (result.separator) pathSeparator = result.separator;
    if (result.info) info = result.info;
    if (result.theme) showTheme(result.theme);
    if (result.manage) return showManager(result);
    if (result.offer) return offerPython(result);
    if (action === "readSettings") {
      if (selected !== path) return;
      savedSettings = result.settings;
      openEditor(false);
      return;
    }
    if (action === "copyMcp") {
      $("#copyMcp").textContent = "JSON скопирован";
      $("#copyMcp").dataset.copied = "";
      return;
    }
    if (action === "choose") {
      if (result.parent) {
        $("#parent").value = result.parent;
        preview();
      }
      return;
    }
    if (result.entries) {
      entries = result.entries;
      if (result.selected) search.value = "";
      modal?.close();
      render(result.selected);
      if (action !== "list") list.focus();
    }
  } catch (err) {
    error.textContent = err.message;
  } finally {
    pending = false;
    readAnalyzer();
  }
}

function preview() {
  const folder = $("#parent")
    .value.trim()
    .replace(/[\\/]+$/, "");
  $("#preview").textContent = folder + pathSeparator + $("#name").value.trim();
}

function showEditor(create) {
  if (pending) return;
  if (!create) return command("readSettings");
  openEditor(true);
}

function updateMcp() {
  const enabled = $("#mcpEnabled").checked;
  const port = $("#mcpPort");
  port.required = !creating;
  const changed = !creating && (port.valueAsNumber !== savedSettings.port || enabled !== savedSettings.enabled);
  const copy = $("#copyMcp");
  copy.hidden = creating;
  copy.disabled = changed || !enabled;
  copy.textContent = "Скопировать JSON для MCP";
  delete copy.dataset.copied;
  $("#mcpHint").textContent = creating
    ? "Оставьте порт пустым для автоматического выбора."
    : changed
      ? "Сохраните настройки и перезапустите рабочую область."
      : "Локальный порт для MCP-клиента с Node.js. Клиент может читать и изменять файлы проекта.";
}

function openEditor(create) {
  creating = create;
  const item = entries.find((entry) => entry.path === selected);
  $("#heading").textContent = create ? "Новая рабочая область" : "Настройки рабочей области";
  $("#name").value = create ? "" : item.name;
  fillVersions(create ? "" : item.ideVersion);
  $("#pin").checked = !create && item.pinned;
  $("#hashThreads").value = create ? 16 : savedSettings.hashThreads;
  $("#mcpEnabled").checked = create || savedSettings.enabled;
  $("#mcpPort").value = create ? "" : savedSettings.port;
  updateMcp();
  $("#location").hidden = !create;
  $("#preferences").hidden = create;
  $("#current").textContent = create ? "" : item.path;
  $("#parent").value = parentFolder;
  $("#save").textContent = create ? "Создать" : "Сохранить";
  edit.querySelector(".error").textContent = "";
  preview();
  edit.showModal();
  $("#name").select();
}

// The same question for a workspace and, with `version`, for an installed IDE.
function askDeletion(name, path, version) {
  deletedVersion = version;
  $("#target").textContent = name;
  $("#targetPath").textContent = path;
  deleteFolder.checked = false;
  deleteFolder.parentElement.hidden = !!version;
  updateDeletion();
  deletion.showModal();
}

function updateDeletion() {
  deletion.querySelector(".error").textContent = "";
  if (deletedVersion) {
    $("#question").textContent = "Удалить версию IDE?";
    $("#deletionHint").textContent = "Рабочие области и проекты сохранятся.";
    $("#confirm").textContent = "Удалить";
    return;
  }
  const permanent = deleteFolder.checked;
  $("#question").textContent = permanent ? "Удалить рабочую область?" : "Удалить из списка?";
  $("#deletionHint").textContent = permanent
    ? "Папка и всё её содержимое будут удалены безвозвратно. Репозитории и исходники вне этой папки сохранятся."
    : "Папка, проекты и настройки IDE сохранятся. Область можно будет добавить снова.";
  $("#confirm").textContent = permanent ? "Удалить навсегда" : "Удалить из списка";
}

$("#create").onclick = () => showEditor(true);
$("#settings").onclick = () => showEditor(false);
$("#remove").onclick = () => {
  const item = entries.find((entry) => entry.path === selected);
  askDeletion(item.name, item.path);
};
deleteFolder.onchange = updateDeletion;
deletion.oncancel = (event) => {
  if (pending) event.preventDefault();
};
for (const button of document.querySelectorAll(".cancel")) {
  button.onclick = () => button.closest("dialog").close();
}
$("#name").oninput = $("#parent").oninput = preview;
$("#mcpEnabled").onchange = $("#mcpPort").oninput = updateMcp;
$("#copyMcp").onclick = () => command("copyMcp");
$("form").onsubmit = (event) => {
  event.preventDefault();
  return command(creating ? "create" : "settings", {
    name: $("#name").value,
    parent: $("#parent").value,
    ideVersion: $("#ideVersion").value,
    pinned: $("#pin").checked,
    hashThreads: $("#hashThreads").value,
    port: $("#mcpPort").value,
    enabled: $("#mcpEnabled").checked,
  });
};
$("#confirm").onclick = async (event) => {
  if (deletedVersion) {
    deletion.close();
    return manage("uninstall", { kind: "ide", version: deletedVersion });
  }
  const button = event.currentTarget;
  const label = button.textContent;
  const controls = deletion.querySelectorAll("input, button");
  for (const control of controls) control.disabled = true;
  button.textContent = "Удаление…";
  try {
    await command("remove", { deleteFolder: deleteFolder.checked });
  } finally {
    button.textContent = label;
    for (const control of controls) control.disabled = false;
  }
};
for (const id of ["add", "choose", "folder", "launch"]) {
  $("#" + id).onclick = () => command(id);
}

search.oninput = () => render();
document.addEventListener("keydown", (event) => {
  if ($("dialog[open]") || pending || event.isComposing) return;
  const active = $(".selected");
  if ((event.ctrlKey || event.metaKey) && event.code === "KeyF") {
    search.focus();
    search.select();
  } else if ((event.ctrlKey || event.metaKey) && event.code === "KeyN") {
    void showEditor(true);
  } else if (event.key === "Escape") {
    search.value = "";
    render();
    list.focus();
  } else if (active && ["ArrowDown", "ArrowUp"].includes(event.key)) {
    const next = event.key === "ArrowDown" ? active.nextElementSibling : active.previousElementSibling;
    if (next) select(next);
  } else if (active && event.key === "Enter" && !event.target.closest("button, summary")) {
    void command("launch");
  } else if (active && event.key === "F2") {
    void showEditor(false);
  } else if (active && event.key === "Delete" && event.target !== search) {
    $("#remove").click();
  } else return;
  event.preventDefault();
});

select(null);
// command 在窗口内处理失败；首次加载不阻塞事件注册。
void command("list");

// Only the screenshot branch simulates catalog replies and installs.
(async () => {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const snap = async name => {
    await sleep(420);
    window.ipc.postMessage(JSON.stringify({ action: "shot", data: [name, innerWidth, innerHeight, devicePixelRatio] }));
    await sleep(900);
  };
  while (!info.starterVersion) await sleep(100);
  $("#manager").click();
  while (!analyzer?.state || pending) await sleep(100);
  const original = { ...analyzer, state: "missing", message: "" };
  const releases = Array.from({ length: 61 }, (_, i) => ({
    version: "1.0." + (61 - i), kind: "ide", date: "2026-12-" + String(25 - Math.floor(i / 3)).padStart(2, "0"),
  }));
  releases.push({ kind: "starter", version: "1.1.11", date: "2026-12-23" });
  const command = window.starter.command.bind(window.starter);
  let fail;
  window.starter.command = async (action, data) => {
    if (action === "online") return { info: { ...info, releases }, refreshed: true };
    if (action === "analyzerInstall") {
      starter.receive(0, { progress: { step: "Скачивание с GitHub", done: 37877541, total: original.size } });
      return new Promise(resolve => { fail = resolve; });
    }
    return command(action, data);
  };
  await sleep(1200);
  displayPython({ state: "installed", status: "3.14.2", note: "Python314/python" });
  info.directory = "BetterTools/one-c/IDE";
  for (const mode of ["light", "dark"]) {
    theme.value = mode;
    await theme.onchange();
    info.versions = [];
    info.releases = [];
    displaySummary();
    for (const [state, message] of Object.entries({
      missing: "", installed: "", unsupported: "Для этой системы нет готовой сборки BSL Analyzer 0.4.10.",
      disabled: "Анализатор отключён переменной ONEC_NO_LSP.",
      override: "Файл анализатора задан переменной ONEC_BSL_ANALYZER.",
      running: "Установка BSL Analyzer уже выполняется.",
      damaged: "Размер файла не совпадает с выпуском. Переместите файл из папки установки и повторите попытку.",
      error: "Не удалось прочитать файл.",
    })) {
      analyzer = { ...original, state, message };
      displayAnalyzer();
      await snap(mode + "-" + state);
    }
    analyzer = original;
    displayAnalyzer();
    $("#analyzer button").click();
    await snap(mode + "-progress");
    fail({ error: "Не удалось скачать BSL Analyzer с GitHub. Прокси требует вход." });
    await snap(mode + "-retry");
    info.versions = ["1.0.20", "1.0.19"];
    displaySummary();
    $("#online").click();
    await snap(mode + "-versions");
    $("#older").open = true;
    $("#older").scrollIntoView();
    await snap(mode + "-history");
    $("#done").click();
    await snap(mode + "-settings");
  }
  await snap("done");
})();
