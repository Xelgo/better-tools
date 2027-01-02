const locale = document.documentElement.lang;
const words = JSON.parse(document.querySelector("#translations")?.textContent || "{}");
function tr(source, values, meaning) {
  const key = meaning ? source + "\u0004" + meaning : source;
  const text = Object.hasOwn(words, key) ? words[key] : source;
  return values ? text.replace(/\{(\w+)\}/g, (_, name) => values[name]) : text;
}

const $ = (selector) => document.querySelector(selector);
const list = $("#list");
const search = $("#search");
if (/Mac/.test(navigator.platform)) {
  $("#folder").title = tr("Открыть папку в Finder");
  search.title = tr("Поиск по имени или пути (⌘F)");
  $("#create").title = tr("Создать рабочую область (⌘N)");
}
const edit = $("#edit");
const deletion = $("#deletion");
const deleteFolder = $("#deleteFolder");
let entries = [];
let selected, parentFolder, creating;
let pathSeparator = "\\";
let pending = false;
let unconfirmed;
let savedSettings;
// The MCP tools that the person has switched in the open dialog: name to on or off.
let switchedTools;
let deletedVersion;
let info = { versions: [], releases: [] };
const manager = $("#versions");
const updates = $("#updates");
const foot = $("#versions .foot");
const errorText = foot.querySelector(".error");
const filter = $("#filter");
let analyzer, ibcmdRs;
const analyzerStates = {
  installed: tr("Установлен"), missing: tr("Не установлен"), damaged: tr("Файл повреждён"),
  disabled: tr("Отключён"), override: tr("Задан отдельный файл"), unsupported: tr("Нет готовой сборки"),
  error: tr("Не удалось проверить"), running: tr("Идёт установка"),
};

function fillVersions(preferred = "") {
  const versions = new Set(info.versions);
  if (preferred) versions.add(preferred);
  const latest = info.versions[0];
  const label = latest ? tr("Последняя ({version})", { version: latest }) : tr("Последняя установленная");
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
    copy.textContent = tr("Скопировать");
    copy.onclick = async () => {
      const result = await window.starter.command("copyCommand", { command });
      copy.textContent = result.error ? tr("Не удалось скопировать") : tr("Скопировано");
      copy.title = result.error || "";
    };
    node.append(code, copy);
  }
  if (details) {
    const block = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = tr("Подробности");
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
  if (!choice) return info.versions[0];
  if (info.versions.includes(choice)) return choice;
  return info.resolved[choice] || info.versions.findLast(v => newer(v, choice)) || info.versions[0];
}

function displaySummary() {
  $("#installPath").value = $("#installPath").title = info.directory;
  const ide = activeIDE();
  const summary = (label, current, kind) => {
    const next = info.releases.find(r => r.kind === kind);
    if (kind === "starter" && info.update) return tr("{label} · готова {version}", { label, version: info.update });
    if (!next) return label;
    if (!newer(next.version, current)) return tr("{label} · нет обновлений", { label });
    return tr("{label} · доступна {version}", { label, version: next.version });
  };
  $("#summary").textContent = summary(ide ? "IDE " + ide : tr("IDE не установлена"), ide, "ide") + "\n"
    + summary(tr("Стартер {version}", { version: info.starterVersion }), info.starterVersion, "starter");
}

function chooseVersion(version) {
  if (!edit.open) return manage("useVersion", { version, path: selected });
  $("#ideVersion").value = version;
  fillTools();
  updates.close();
  manager.close();
}

function installedRow(version) {
  const active = (selected || edit.open) && activeIDE() === version;
  const row = packageRow("IDE " + version, active ? tr("Выбрана") : tr("Установлена"), "uninstall", tr("Удалить"), "ide", version);
  const remove = row.lastElementChild;
  const folder = document.createElement("button");
  folder.textContent = tr("Открыть папку");
  folder.title = info.paths[version];
  folder.onclick = () => manage("ideFolder", { version });
  if (!active && (selected || edit.open)) {
    const choose = document.createElement("button");
    choose.textContent = tr("Выбрать");
    choose.title = edit.open ? tr("Для рабочей области в настройках") : tr("Для {path}", { path: selected });
    choose.onclick = () => chooseVersion(version);
    row.insertBefore(choose, remove);
  }
  row.insertBefore(folder, remove);
  return row;
}

function releaseRow({ kind, version, date }, latest) {
  const ide = kind === "ide";
  const current = ide ? activeIDE() : info.starterVersion;
  const name = ide ? "IDE " + version : tr("Стартер {version}", { version });
  const present = ide ? info.versions.includes(version) : !newer(version, info.update || current);
  const label = current && newer(version, current) && (latest || !ide) ? tr("Обновить") : tr("Установить");
  let status = date ? date.split("-").reverse().join(".") : "";
  if (latest) status = current ? tr("Сейчас {version}", { version: current }) : tr("Не установлена");
  if (latest && version === current) status = ide ? tr("Установлена") : tr("Установлен");
  else if (ide && present) status = tr("{status} · установлена", { status });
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
  if (!history.childElementCount) history.textContent = tr("Ничего не найдено");
}

function displayPackages() {
  $("#source").textContent = info.source;
  const latest = $("#latest");
  latest.replaceChildren();
  for (const kind of ["ide", "starter"]) {
    const next = info.releases.find(r => r.kind === kind);
    const current = kind === "ide" ? activeIDE() : info.starterVersion;
    if (kind === "starter" && info.update)
      latest.append(packageRow(tr("Стартер {version}", { version: info.update }), tr("Сейчас {version}", { version: current }), "restart", tr("Перезапустить")));
    else if (next) latest.append(releaseRow(next, true));
    else latest.append(packageRow(kind === "ide" ? "IDE" : tr("Стартер"), current || tr("Не установлена")));
  }
  const packages = $("#packages");
  packages.replaceChildren(...info.versions.map(installedRow));
  if (!info.versions.length) packages.textContent = tr("IDE не установлена.");
  const area = !edit.open && info.versions.length > 1 && entries.find(e => e.path === selected);
  $("#choice").textContent = area ? tr('Кнопка "Выбрать" меняет версию для области "{name}".', { name: area.name }) : "";
  displayHistory();
}

filter.oninput = displayHistory;

async function openUpdates(action) {
  if (pending) return;
  const before = info;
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
  if (await manage(action) !== false) return;
  info = before;
  displaySummary();
  updates.close();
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

function displayPython({ state = "", status = tr("Проверяем…"), note = "", install } = {}) {
  const row = $("#python");
  row.dataset.state = state;
  const update = state === "installed";
  row.replaceChildren(...packageRow(tr("Python для IDE"), status, install && "install", update ? tr("Обновить…") : tr("Установить…")).childNodes);
  if (install) {
    const button = row.querySelector("button");
    // The answer can come during another command, which enables all buttons at its end.
    button.disabled = manager.ariaBusy === "true";
    button.onclick = () => askPython({ status, install, update });
  }
  $("#pythonNote").textContent = note;
}

function displayIbcmd(retry = false) {
  const row = $("#ibcmdRs");
  row.replaceChildren();
  if (!ibcmdRs) return;
  const { state, version } = ibcmdRs;
  row.dataset.state = state;
  const status = [analyzerStates[state], version].filter(Boolean).join(" · ");
  const action = ["missing", "damaged"].includes(state) && "ibcmdInstall";
  const title = retry ? tr("Повторить") : tr("Скачать");
  row.append(...packageRow(tr("ibcmd-rs · быстрая выгрузка"), status, action, title).childNodes);
  if (action) row.querySelector("button").onclick = () => manage(action, { path: selected });
}

function displayAnalyzer(retry = false) {
  const row = $("#analyzer");
  const note = $("#analyzerNote");
  row.replaceChildren();
  row.dataset.state = analyzer?.state || "";
  note.textContent = "";
  const { path, state, version, size, message } = analyzer || {};
  const available = ["installed", "missing", "damaged", "running"].includes(state);
  const status = [analyzerStates[state] || tr("Проверяем…"), available && version,
    available && size && tr("{size} МБ", { size: Math.round(size / 1048576) })].filter(Boolean).join(" · ");
  const action = { missing: "analyzerInstall", damaged: "analyzerInstall", error: "analyzer", running: "analyzer" }[state];
  const title = { error: tr("Повторить"), damaged: tr("Повторить"), running: tr("Проверить") }[state] || tr("Скачать");
  row.append(...packageRow("BSL Analyzer", status, action, retry ? tr("Повторить") : title).childNodes);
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
  analyzer = ibcmdRs = undefined;
  displayAnalyzer();
  displayIbcmd();
  $("#progress").textContent = "";
  errorText.textContent = "";
  $("#languageField").hidden = edit.open;
  if (!manager.open) manager.showModal();
  readAnalyzer();
}

async function manage(action, data) {
  if (pending) return;
  pending = true;
  errorText.textContent = "";
  const progress = $("#progress");
  analyzerRuns = action === "analyzerInstall";
  ibcmdRuns = action === "ibcmdInstall";
  const dialog = updates.open ? updates : manager;
  $("#cancel").textContent = analyzerRuns || ibcmdRuns ? tr("Остановить") : tr("Отменить");
  if (analyzerRuns || ibcmdRuns) {
    const row = $(ibcmdRuns ? "#ibcmdRs" : "#analyzer");
    row.dataset.state = "running";
    row.querySelector("span").textContent = analyzerStates.running;
  }
  let outcome = "";
  progress.textContent = ({
    online: tr("Проверяем выпуски на GitHub…"), uninstall: tr("Удаляем IDE…"),
    install: info.source ? tr("Проверяем и устанавливаем пакет…") : tr("Скачиваем и проверяем пакет…"),
    ibcmdInstall: tr("Скачиваем ibcmd-rs…"),
    analyzer: tr("Проверяем BSL Analyzer…"), analyzerInstall: tr("Скачиваем BSL Analyzer…"),
  })[action] || "";
  const focused = document.activeElement;
  dialog.ariaBusy = "true";
  for (const b of dialog.querySelectorAll("button, input, #language")) b.disabled = true;
  try {
    const result = await window.starter.command(action, data);
    if (result.cancelled) {
      outcome = result.error;
      return;
    }
    if (result.error) throw Error(result.error);
    // The user has closed the choice of the folder.
    if (action === "local" && !result.info) return false;
    if (result.ibcmdRs) {
      ibcmdRs = result.ibcmdRs;
      displayIbcmd();
    }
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
      if (edit.open) {
        fillVersions($("#ideVersion").value);
        fillTools();
      }
      if (result.refreshed && !info.releases.length) outcome = tr("Доступных выпусков нет.");
      if (action === "directory") outcome = tr("Установленные версии остались на прежних местах.");
    }
  } catch (error) {
    errorText.textContent = error.message;
    if (analyzerRuns) displayAnalyzer(true);
    if (ibcmdRuns) displayIbcmd(true);
    if (action === "analyzer") {
      analyzer = { path: data.path, state: "error" };
      displayAnalyzer();
    }
  } finally {
    pending = false;
    dialog.ariaBusy = "false";
    if (analyzerRuns && $("#analyzer").dataset.state === "running") displayAnalyzer();
    if (ibcmdRuns && $("#ibcmdRs").dataset.state === "running") displayIbcmd();
    meter.hide();
    $("#cancel").hidden = true;
    progress.textContent = outcome;
    for (const b of dialog.querySelectorAll("button, input, #language")) b.disabled = false;
    const main = ["online", "local"].includes(action) && ($("#latest button") || $("#done"));
    const retry = ibcmdRuns ? $("#ibcmdRs button") : (analyzerRuns || action === "analyzer" && analyzer?.state === "error") && $("#analyzer button");
    (main || retry || (focused.isConnected && dialog.contains(focused) ? focused : $("#done"))).focus();
    readAnalyzer();
  }
}

const size = bytes => bytes < 1048576 ? tr("{size} КБ", { size: Math.ceil(bytes / 1024) })
  : tr("{size} МБ", { size: (bytes / 1048576).toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) });

function timeLeft(seconds) {
  if (seconds < 60) return tr("осталось {count} с", { count: Math.max(5, Math.ceil(seconds / 5) * 5) });
  return seconds < 3600 ? tr("осталось {count} мин", { count: Math.ceil(seconds / 60) }) : tr("осталось больше часа");
}

/** The stage of an installation, its bar and the numbers of the download. */
function createMeter(note, bar, cancel) {
  const numbers = bar.nextElementSibling;
  let step, last, samples, timer;
  function count() {
    const { done = 0, total = 0, percent } = last;
    const parts = total ? [Math.floor(done / total * 100) + " %", tr("{done} из {total}", { done: size(done), total: size(total) })]
      : done ? [size(done)] : Number.isFinite(percent) ? [percent + " %"] : [];
    if (done) {
      // The speed of the last five seconds does not jump.
      const now = performance.now();
      samples.push([now, done]);
      while (samples.length > 2 && now - samples[1][0] >= 5000) samples.shift();
      const time = (now - samples[0][0]) / 1000;
      const speed = (done - samples[0][1]) / time;
      if (time >= 1 && done !== total) {
        parts.push(speed ? tr("{size}/с", { size: size(speed) }) : tr("сервер не отвечает"));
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
      note.textContent = tr("Отменяем…");
      void window.starter.cancel();
    },
  };
}

const pythonSetup = $("#pythonSetup");
const meter = createMeter($("#progress"), $("#percent"), $("#cancel"));
const pythonMeter = createMeter($("#pythonStep"), $("#pythonPercent"), $("#pythonCancel"));
let analyzerRuns = false, ibcmdRuns = false;
$("#cancel").onclick = meter.cancel;
window.starter.onProgress(event => {
  if (pythonSetup.open) pythonMeter.show(event);
  else meter.show(event, ibcmdRuns ? "ibcmd-rs · " : analyzerRuns ? "BSL Analyzer · " : "");
});
let pythonArea;

// With an area the IDE opens right after the installation.
function askPython({ status, install, update }, area) {
  if (pending && !area) return;
  pythonArea = area;
  $("#pythonTitle").textContent = update ? tr("Обновить Python до {version}?", install) : tr("Установить Python {version}?", install);
  $("#pythonReason").textContent = update ? tr("Копия Python {version} в профиле будет заменена.", { version: status }) : status;
  $("#pythonSize").textContent = tr("Стартер скачает сборку Astral с GitHub ({size} МБ), проверит её и распакует в профиль Better Tools. Права администратора не нужны. Системный Python не изменится. Лицензия Python — PSF.",
    { size: Math.round(install.size / 1048576) });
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
  $("#pythonStep").textContent = tr("Соединяемся с GitHub…");
  button.disabled = true;
  try {
    const result = await window.starter.command("pythonInstall", { path: pythonArea });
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
window.starter.onError(result => {
  if (result.unconfirmed) {
    entries = result.entries;
    unconfirmed = result.unconfirmed;
    search.value = "";
    render(unconfirmed);
  } else showError($("#error"), result);
});
manager.oncancel = event => { if (pending) event.preventDefault(); };
$("#done").onclick = () => (updates.open ? updates : manager).close();
for (const action of ["online", "local"]) $("#" + action).onclick = () => openUpdates(action);
$("#directory").onclick = () => manage("directory");
$("#manager").onclick = $("#editVersions").onclick = () => command("manager");

const language = $("#language"), reload = $("#reloadLanguage");
language.value = document.documentElement.dataset.language || "system";
language.onchange = () => {
  reload.returnValue = "";
  reload.showModal();
};
reload.onclose = async () => {
  if (reload.returnValue === "reload") {
    const result = await window.starter.command("language", { language: language.value });
    if (!result.error) return location.reload();
    errorText.textContent = result.error;
  }
  language.value = document.documentElement.dataset.language;
};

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
  password.placeholder = same && (savedProxy.secret || savedProxy.session) ? tr("Сохранён") : "";
  $("#proxyNote").textContent = !same ? ""
    : savedProxy.session ? tr("В системе нет защищённого хранилища. Пароль не записан на диск и действует до закрытия стартера.")
      : savedProxy.reenter && !password.value ? tr("Стартеру недоступен сохранённый пароль. Введите его снова.") : "";
}

async function proxyCommand(action) {
  if (pending) return;
  pending = true;
  const error = (action === "proxy" ? manager : proxy).querySelector(".error");
  const note = $("#proxyNote");
  const form = proxy.querySelector("fieldset");
  const focused = document.activeElement;
  error.textContent = "";
  note.textContent = action === "proxyTest" ? tr("Проверяем доступ к GitHub…") : "";
  // A closed form is about to open, and a disabled one cannot take the focus.
  form.disabled = action !== "proxy";
  try {
    const [mode, type, host, port, login, password] = proxyFields.map(field => field.value);
    const data = action === "proxy" ? {} : { mode, type, host, port, login, password };
    const result = await window.starter.command(action, data);
    if (result.error) throw Error(result.error);
    if (action === "proxyTest") {
      note.textContent = tr("GitHub доступен.");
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
    return date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === yesterday.toDateString()) return tr("Вчера");
  return date.toLocaleDateString(locale, {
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
      ? tr("Выбрана IDE {preferred} · Запустится IDE {version}", { preferred, version })
      : info.paths[version];
  } else {
    badge.textContent = tr("Нет IDE");
    badge.classList.add("missing");
    badge.title = tr('Установить IDE можно в окне "Настройки"');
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
    time.textContent = item.path === unconfirmed ? tr("Окно IDE не подтвердило запуск") : lastLaunch(item.lastUsed);
    if (item.lastUsed) time.title = tr("Последний запуск {time}", { time: new Date(item.lastUsed).toLocaleString(locale) });
    row.onclick = () => {
      list.focus();
      select(row);
    };
    row.ondblclick = () => command("launch");
    list.append(row);
    if (item.path === preferred) active = row;
  });
  $("#empty").hidden = results.length > 0;
  $("#empty strong").textContent = term ? tr("Ничего не найдено") : tr("Пока нет рабочих областей");
  $("#empty span").textContent = term
    ? tr("Измените название или путь в поиске.")
    : tr("Создайте новую область или добавьте существующую папку.");
  select(active || list.firstElementChild);
}

function launching() {
  const row = $(".selected");
  const time = row.querySelector("time");
  const button = $("#launch");
  const label = tr("Запускаем…");
  const previous = time.textContent;
  const content = [...button.childNodes];
  const controls = [...document.querySelectorAll("nav input, nav button, footer button")].filter(e => !e.disabled);
  for (const control of controls) control.disabled = true;
  list.inert = true;
  row.setAttribute("aria-busy", "true");
  time.textContent = label;
  button.textContent = label;
  button.setAttribute("aria-busy", "true");
  const notice = $("#slowLaunch");
  const timer = setTimeout(() => {
    notice.hidden = false;
    $("#launchDetails").textContent = tr("Ждём окно IDE. Повторно запускать область не нужно.") +
      "\n" + row.querySelector(".ideBadge").textContent + " · " + row.dataset.path;
  }, 15000);
  return () => {
    clearTimeout(timer);
    notice.hidden = true;
    notice.querySelector("details").open = false;
    time.textContent = previous;
    button.replaceChildren(...content);
    button.removeAttribute("aria-busy");
    row.removeAttribute("aria-busy");
    list.inert = false;
    for (const control of controls) control.disabled = false;
  };
}

async function command(action, values = {}) {
  if (pending) return;
  pending = true;
  const restore = action === "launch" && $(".selected") ? launching() : null;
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
      $("#copyMcp").textContent = tr("JSON скопирован");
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
      unconfirmed = result.unconfirmed;
      entries = result.entries;
      if (result.selected) search.value = "";
      modal?.close();
      render(result.selected);
      if (action !== "list") list.focus();
    }
  } catch (err) {
    error.textContent = err.message;
  } finally {
    restore?.();
    pending = false;
    readAnalyzer();
  }
}

function preview() {
  const value = $("#parent").value.trim();
  const folder = value.replace(/[\\/]+$/, "");
  const name = $("#name").value.trim();
  const absolute = pathSeparator === "/" ? value.startsWith("/") : /^(?:[a-z]:[\\/]|[\\/]{2}[^\\/]+[\\/][^\\/]+)/i.test(value);
  $("#preview").textContent = !value ? ""
    : !absolute || value.split(/[\\/]/).includes("..") ? tr('Укажите полный путь к папке без "..".')
    : name ? tr("Создадим папку {path}.", { path: folder + pathSeparator + name }) : "";
}

function showEditor(create) {
  if (pending) return;
  if (!create) return command("readSettings");
  openEditor(true);
}

// The tools of the IDE that will open the workspace. An IDE without the list keeps only the two permissions.
function fillTools() {
  const sections = info.mcpTools?.[activeIDE()]?.sections ?? [];
  const debug = $("#mcpDebugStart").parentElement;
  const sessions = $("#mcpTerminateSessions").parentElement;
  // Back to their place first: the sections that hold them are built again.
  $("#mcpPermissions").append(debug, sessions);
  const permissions = { debugStart: debug, terminateSessions: sessions };
  $("#mcpSections").replaceChildren(...sections.map((section) => toolSection(section, permissions[section.permission])));
  $("#mcpTools").hidden = !sections.length;
}

function toolSection(section, permission) {
  const title = (item) => (locale === "en" && item.en) || item.title;
  const off = new Set(creating ? [] : savedSettings.mcpDisabledTools);
  const node = (tag, ...children) => {
    const element = document.createElement(tag);
    element.append(...children);
    return element;
  };
  const checkbox = () => Object.assign(document.createElement("input"), { type: "checkbox" });
  const all = checkbox();
  all.setAttribute("aria-label", title(section));
  const count = node("span");
  const chosen = (name) => switchedTools[name] ?? !off.has(name);
  const boxes = [];
  const reasons = new Map();
  const rows = section.tools.map((tool) => {
    const box = checkbox();
    box.value = tool.name;
    boxes.push(box);
    const label = node("label", box, node("span", title(tool)));
    label.className = "check";
    label.title = tool.name;
    if (tool.changes) label.append(node("small", tr("изменяет")));
    const reason = Object.assign(node("small"), { hidden: true });
    reasons.set(box, reason);
    label.append(reason);
    return label;
  });
  const update = () => {
    // A tool that is on keeps the tools of its "needs": they are checked and cannot be switched.
    const needed = new Map();
    for (const tool of section.tools) if (chosen(tool.name)) {
      for (const name of tool.needs ?? []) if (!needed.has(name)) needed.set(name, title(tool));
    }
    for (const box of boxes) {
      const by = needed.get(box.value);
      box.disabled = by !== undefined;
      box.checked = box.disabled || chosen(box.value);
      const reason = reasons.get(box);
      reason.hidden = !box.disabled;
      reason.textContent = box.disabled ? tr('нужен для "{tool}"', { tool: by }) : "";
    }
    const on = boxes.filter((box) => box.checked).length;
    all.checked = on === boxes.length;
    all.indeterminate = on > 0 && on < boxes.length;
    count.textContent = on + "/" + boxes.length;
  };
  const turn = (box, on) => {
    switchedTools[box.value] = on;
  };
  all.onchange = () => {
    for (const box of boxes) turn(box, all.checked);
    update();
  };
  for (const box of boxes) box.onchange = () => {
    turn(box, box.checked);
    update();
  };
  update();
  const details = node("details", node("summary", title(section), count), ...(permission ? [permission] : []), ...rows);
  const element = node("div", all, details);
  element.className = "toolSection";
  return element;
}

function updateMcp() {
  const enabled = $("#mcpEnabled").checked;
  const port = $("#mcpPort");
  port.required = !creating;
  const changed = !creating && (port.valueAsNumber !== savedSettings.port || enabled !== savedSettings.enabled);
  const copy = $("#copyMcp");
  copy.hidden = creating;
  copy.disabled = changed || !enabled;
  copy.textContent = tr("Скопировать JSON для MCP");
  delete copy.dataset.copied;
  $("#mcpHint").textContent = creating
    ? tr("Оставьте порт пустым для автоматического выбора.")
    : changed
      ? tr("Сохраните настройки и перезапустите рабочую область.")
      : tr("Локальный порт для MCP-клиента с Node.js. Клиент может читать и изменять файлы проекта.");
}

function openEditor(create) {
  creating = create;
  const item = entries.find((entry) => entry.path === selected);
  $("#heading").textContent = create ? tr("Новая рабочая область") : tr("Настройки рабочей области");
  $("#name").value = create ? "" : item.name;
  fillVersions(create ? "" : item.ideVersion);
  $("#pin").checked = !create && item.pinned;
  $("#hashThreads").value = create ? 16 : savedSettings.hashThreads;
  $("#designerPasswordInArgs").checked = !create && savedSettings.designerPasswordInArgs === true;
  $("#mcpEnabled").checked = create || savedSettings.enabled;
  $("#mcpDebugLabel").textContent = tr("Разрешить агентам MCP запускать отладку");
  $("#mcpDebugStart").checked = !create && savedSettings.mcpPermissions?.debugStart === true;
  $("#mcpSessionsLabel").textContent = tr("Разрешить агентам MCP завершать сеансы при обновлении базы");
  $("#mcpTerminateSessions").checked = !create && savedSettings.mcpPermissions?.terminateSessions === true;
  $("#mcpPort").value = create ? "" : savedSettings.port;
  updateMcp();
  $("#location").hidden = !create;
  $("#preferences").hidden = create;
  $("#current").textContent = create ? "" : item.path;
  $("#parent").value = parentFolder;
  $("#save").textContent = create ? tr("Создать") : tr("Сохранить");
  edit.querySelector(".error").textContent = "";
  preview();
  edit.showModal();
  switchedTools = {};
  fillTools();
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
    $("#question").textContent = tr("Удалить версию IDE?");
    $("#deletionHint").textContent = tr("Рабочие области и проекты сохранятся.");
    $("#confirm").textContent = tr("Удалить");
    return;
  }
  const permanent = deleteFolder.checked;
  $("#question").textContent = permanent ? tr("Удалить рабочую область?") : tr("Удалить из списка?");
  $("#deletionHint").textContent = permanent
    ? tr("Папка и всё её содержимое будут удалены безвозвратно. Репозитории и исходники вне этой папки сохранятся.")
    : tr("Папка, проекты и настройки IDE сохранятся. Область можно будет добавить снова.");
  $("#confirm").textContent = permanent ? tr("Удалить навсегда") : tr("Удалить из списка");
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
$("#ideVersion").onchange = fillTools;
$("#copyMcp").onclick = () => command("copyMcp");
$("form").onsubmit = (event) => {
  event.preventDefault();
  return command(creating ? "create" : "settings", {
    name: $("#name").value,
    parent: $("#parent").value,
    ideVersion: $("#ideVersion").value,
    pinned: $("#pin").checked,
    hashThreads: $("#hashThreads").value,
    designerPasswordInArgs: $("#designerPasswordInArgs").checked,
    port: $("#mcpPort").value,
    enabled: $("#mcpEnabled").checked,
    mcpPermissions: {
      debugStart: $("#mcpDebugStart").checked,
      terminateSessions: $("#mcpTerminateSessions").checked,
    },
    mcpTools: switchedTools,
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
  button.textContent = tr("Удаление…");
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
