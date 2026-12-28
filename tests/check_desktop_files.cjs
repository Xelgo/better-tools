// Запускать в Actions с каталогом приложения, который создаёт build_app, или с файлом IDE.
const { _electron } = require("playwright-core");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

async function dialogs(desktop, page, root) {
  // Подменяем только ответ системного окна. Вызовы проходят через страницу, preload и главный процесс.
  await desktop.evaluate(({ BrowserWindow, dialog }) => {
    globalThis.calls = [];
    const capture = (kind, parent, options) => {
      calls.push({ kind, owned: parent === BrowserWindow.getAllWindows()[0], options });
      return globalThis.hold ? new Promise(resolve => { globalThis.release = resolve; }) : globalThis.result;
    };
    dialog.showOpenDialog = (parent, options) => capture("open", parent, options);
    dialog.showSaveDialog = (parent, options) => capture("save", parent, options);
    dialog.showMessageBox = async (parent, options) => {
      capture("question", parent, options);
      return { response: globalThis.response ?? 0 };
    };
  });
  const answer = result => desktop.evaluate((_, value) => { globalThis.result = value; }, result);
  const last = () => desktop.evaluate(() => calls.at(-1));
  const count = () => desktop.evaluate(() => calls.length);
  const file = (mode, name = "") => page.evaluate(args => oneCChooseFile(...args), [mode, name]);
  const folder = value => page.evaluate(value => oneCChooseFolder(value), value);
  const base = path.join(root, "Моя копия");
  await answer({ canceled: false, filePaths: [root] });
  assert.equal(await folder(root), root);
  assert.deepEqual((await last()).options.properties, ["openDirectory", "createDirectory"]);
  assert.equal((await last()).options.defaultPath, root);
  for (const [mode, extensions] of [["processor", ["xml", "epf", "erf"]], ["restore", ["dt"]]]) {
    const selected = base + "." + extensions.at(-1);
    await answer({ canceled: false, filePaths: [selected] });
    assert.equal(await file(mode, selected), selected);
    const { kind, options, owned } = await last();
    assert.ok(owned);
    assert.equal(kind, "open");
    assert.deepEqual(options.properties, ["openFile"]);
    assert.deepEqual(options.filters[0].extensions, extensions);
    assert.equal(options.defaultPath, selected);
    await answer({ canceled: true, filePaths: [selected] });
    assert.equal(await file(mode), "");
  }
  for (const [mode, suffix] of [["cf", ".cf"], ["cfe", ".cfe"], ["backup", ".dt"]]) {
    const selected = base + suffix;
    await answer({ canceled: true, filePath: selected });
    assert.equal(await file(mode, selected), "");
    const { kind, options, owned } = await last();
    assert.ok(owned);
    assert.equal(kind, "save");
    assert.equal(options.defaultPath, selected);
    assert.deepEqual(options.filters[0].extensions, [suffix.slice(1)]);
    assert.ok(options.properties.includes("showOverwriteConfirmation"));
    await answer({ canceled: false, filePath: base });
    assert.equal(await file(mode, selected), selected);
    await answer({ canceled: false, filePath: selected.toUpperCase() });
    assert.equal(await file(mode, selected), selected.toUpperCase());
  }
  if (process.platform === "win32") {
    const unc = String.raw`\\server\share\Общая папка`;
    await answer({ canceled: false, filePaths: [unc] });
    assert.equal(await folder(""), unc);
    await answer({ canceled: false, filePath: unc + "\\Файл" });
    assert.equal(await file("cfe", "Выбор.cfe"), unc + "\\Файл.cfe");
  }
  const settings = JSON.stringify({ format: "better-tools-ide-settings", version: 1 });
  const exportSettings = () => page.evaluate(text => oneCSaveSettings("better-tools-settings.json", text), settings);
  const json = base + ".json";
  await fs.writeFile(json, "old");
  await answer({ canceled: false, filePath: base });
  assert.deepEqual(await exportSettings(), { canceled: true });
  assert.equal((await last()).kind, "question");
  assert.equal((await last()).options.detail, json);
  assert.equal(await fs.readFile(json, "utf8"), "old");
  if (process.platform === "linux") {
    await answer({ canceled: false, filePath: json });
    assert.deepEqual(await exportSettings(), { canceled: true });
    assert.equal((await last()).kind, "question");
    assert.equal((await last()).options.detail, json);
    assert.equal(await fs.readFile(json, "utf8"), "old");
  }
  await desktop.evaluate(() => { globalThis.response = 1; });
  assert.deepEqual(await exportSettings(), {});
  assert.equal(await fs.readFile(json, "utf8"), settings);
  await page.evaluate(() => projects.modal("Git", window.gitAddressField(), "", () => {}));
  const remote = page.locator("#gitAddress");
  const browse = page.locator("#gitAddress + button");
  await remote.fill("https://example.org/project");
  await answer({ canceled: true, filePaths: [] });
  await browse.click();
  await page.waitForSelector("#gitAddress:focus");
  assert.equal(await remote.inputValue(), "https://example.org/project");
  await answer({ canceled: false, filePaths: [root] });
  await browse.click();
  await page.waitForSelector("#gitAddress:focus");
  assert.equal(await remote.inputValue(), root);
  await page.click("#wsCancel");
  const before = await count();
  for (const args of [["other", ""], ["cf", {}], ["cf", "a\0b"], [null, ""], ["backup", "x".repeat(33000)]])
    await assert.rejects(file(...args));
  await assert.rejects(folder({ properties: ["multiSelections"] }));
  await assert.rejects(page.evaluate(() => oneCSaveSettings("other.json", "{}")));
  await page.evaluate(() => history.replaceState(null, "", "/other"));
  await assert.rejects(file("cf"));
  await page.evaluate(() => history.replaceState(null, "", "/"));
  assert.equal(await count(), before);

  await desktop.evaluate(() => { globalThis.hold = true; });
  await page.evaluate(() => { window.first = oneCChooseFile("restore", ""); });
  assert.equal(await folder(""), "");
  assert.equal(await count(), before + 1);
  await desktop.evaluate(() => { globalThis.hold = false; release({ canceled: true, filePaths: [] }); });
  assert.equal(await page.evaluate(() => first), "");
  await answer({ canceled: false, filePaths: [root] });
  assert.equal(await folder(""), root);
  console.log("Проверены пути, фильтры, отмена и повторный вызов", process.platform);
}

async function sharedProject(profile, env, open) {
  const source = path.join(profile, "Общий проект");
  const areas = ["Первая", "Вторая"].map(name => path.join(profile, name));
  const file = execFileSync("python", ["-B", "-c", `
import sys
from pathlib import Path
sys.path.insert(0, "tests")
from check_forms import project
from app import Dump, Workspace
source, *areas = map(Path, sys.argv[1:])
data = project(source)
for area in areas:
    area.mkdir()
    ws = Workspace(Dump(area))
    try:
        ws.change(dict(op="project", revision=0, kind="configuration", path=str(source)))
    finally:
        ws.close()
print("Documents/" + data["doc"] + "/Ext/ObjectModule.bsl")
`, source, ...areas], { env, encoding: "utf8" }).trim();
  const first = await open(areas[0]);
  try {
    const page = await first.firstWindow();
    const ready = page => page.waitForFunction(root => typeof projects !== "undefined" &&
      projects.nodes.some(n => n.project.path === root), source);
    await ready(page);
    const module = path.join(source, file);
    await first.evaluate(({ app }, file) => app.emit("open-file", { preventDefault() {} }, file), module);
    await page.waitForFunction(file => active?.ready && active.path.endsWith(file), file);
    const second = await open(areas[1]);
    try {
      await ready(await second.firstWindow());
      const message = await first.evaluate(({ app, dialog }, file) => new Promise(resolve => {
        dialog.showErrorBox = (_, text) => resolve(text);
        app.emit("open-file", { preventDefault() {} }, file);
      }), module);
      for (const area of areas) assert.ok(message.includes(area), message);
      assert.match(message, /навигаторе|navigator/);
      await assert.rejects(fs.stat(path.join(source, ".metadata")), { code: "ENOENT" });
    } finally {
      await second.close();
    }
  } finally {
    await first.close();
  }
}

async function checkHtml(page) {
  const symbols = await page.evaluate(async () => {
    const model = monaco.editor.createModel("<div><style>a{color:red}</style><script>let a = 1;</script></div>", "html");
    const worker = monaco.editor.createWebWorker({
      moduleId: "vs/language/html/htmlWorker", label: "html",
      createData: { languageId: "html", languageSettings: {} },
    });
    try {
      const proxy = await worker.withSyncedResources([model.uri]);
      return await proxy.findDocumentSymbols(model.uri.toString());
    } finally {
      worker.dispose();
      model.dispose();
    }
  });
  assert.ok(symbols.some(symbol => symbol.name === "div"));
  await page.waitForFunction(() => {
    const html = "<style>a{color:red}</style><script>let a = 1;</script>";
    const languages = monaco.editor.tokenize(html, "html").flat().map(token => token.language);
    return ["html", "css", "javascript"].every(lang => languages.includes(lang));
  });
}

async function check() {
  const profile = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), "bt-files-")));
  const root = path.join(profile, "Мой проект");
  const data = JSON.parse(execFileSync("python", ["-B", "-c",
    'import json,sys; from pathlib import Path; sys.path.insert(0, "tests"); from check_forms import project; print(json.dumps(project(Path(sys.argv[1]))))',
    root], { encoding: "utf8" }));
  const module = "Documents/" + data.doc + "/Ext/ObjectModule.bsl";
  const form = data.path + "/Ext/Form.xml";
  const target = path.resolve(process.argv[2]);
  const packaged = (await fs.stat(target)).isFile();
  const exe = packaged ? target : require("electron");
  const args = packaged ? [] : [target];
  const env = { ...process.env, ONEC_NO_LSP: "1", ZCODE_DATA_BASE_DIR: profile };
  delete env.ZCODE_1C_ROOT;
  delete env.ZCODE_DESKTOP_USER_DATA_DIR;
  const open = (file, ...flags) => _electron.launch({ executablePath: exe, args: [...args, ...flags, file], env });
  const desktop = await open(path.join(root, module), "--lang=de");
  try {
    const page = await desktop.firstWindow();
    await fs.access(path.join(profile, "one-c/direct"));
    const [userData, sessionData] = await desktop.evaluate(({ app }) =>
      [app.getPath("userData"), app.getPath("sessionData")]);
    assert.equal(path.dirname(userData), path.join(profile, "one-c/windows"));
    assert.equal(sessionData, userData);
    page.on("pageerror", error => console.error(error));
    const activeTab = (file, mode) => page.waitForFunction(([file, mode]) =>
      typeof active !== "undefined" && active?.ready && active.path === file && active.mode === mode, [file, mode]);
    await page.waitForFunction("typeof projects !== 'undefined' && window.openReference");
    await page.waitForFunction(root => projects.nodes.some(n => n.project.path === root), root);
    await activeTab(module, "bsl");
    assert.equal(await desktop.evaluate(({ app }) => app.commandLine.getSwitchValue("lang")), "en-US");
    await checkHtml(page);
    const again = file => execFileSync(exe, [...args, file], { env, cwd: root, timeout: 20000 });
    const original = await page.evaluate(() => editor.getValue());
    await page.evaluate(() => editor.executeEdits("test", [
      { range: editor.getModel().getFullModelRange(), text: "// Черновик" },
    ]));
    again(form);
    await activeTab(form, "xml");
    again(module);
    await activeTab(module, "bsl");
    assert.equal(await page.evaluate(name => tabs.filter(t => t.path === name).length, module), 1);
    assert.equal(await page.evaluate(() => editor.getValue()), "// Черновик");
    await page.evaluate(() => active.model.undo());
    assert.equal(await page.evaluate(() => editor.getValue()), original);
    assert.equal(desktop.windows().length, 1);
    const [panel] = await Promise.all([
      desktop.waitForEvent("window"), page.click("#navigator .panelDetach"),
    ]);
    await panel.waitForSelector("#navigator");
    const owner = await desktop.browserWindow(page);
    await owner.evaluate(win => {
      const focus = win.focus.bind(win);
      win.focus = () => { globalThis.activated = true; focus(); };
    });
    again(form);
    await activeTab(form, "xml");
    assert.equal(await desktop.evaluate(() => globalThis.activated), true);
    await owner.evaluate(win => {
      globalThis.activated = false;
      win.isMinimized = () => true;
      win.restore = () => { globalThis.restored = true; };
    });
    const legacy = await desktop.evaluate(({ app, dialog }) => {
      const original = dialog.showErrorBox;
      const errors = [];
      dialog.showErrorBox = (_, text) => errors.push(text);
      try {
        return [undefined, {}].map(data => {
          globalThis.activated = globalThis.restored = false;
          app.emit("second-instance", {}, [], "", data);
          return [globalThis.restored, globalThis.activated, errors.length];
        });
      } finally {
        dialog.showErrorBox = original;
      }
    });
    assert.deepEqual(legacy, [[true, true, 0], [true, true, 0]]);
    await owner.evaluate(win => { delete win.isMinimized; delete win.restore; });
    await activeTab(form, "xml");
    // Кнопка закрывает собственное окно. Дожидаемся результата команды из главного окна.
    await Promise.all([
      panel.waitForEvent("close"),
      page.evaluate(() => panelDock.findDetached("navigator").querySelector(".panelDetach").click()),
    ]);
    await page.waitForSelector("#navigator .panelDetach");
    again(module);
    await activeTab(module, "bsl");
    console.log("При откреплённом навигаторе вызвано главное окно IDE");
    const epf = path.join(root, "Обработка.epf");
    await fs.writeFile(epf, "");
    const hint = await desktop.evaluate(({ app, dialog }, file) => new Promise(resolve => {
      dialog.showErrorBox = (_title, message) => resolve(message);
      app.emit("open-file", { preventDefault() {} }, file);
    }), epf);
    assert.match(hint, /EPF/);
    assert.doesNotMatch(hint, /Python/);
    if (process.platform === "linux") {
      const slow = path.join(profile, "slow");
      await fs.writeFile(slow, '#!/bin/sh\ntouch "$ZCODE_DATA_BASE_DIR/started"\nexec sleep 45\n', { mode: 0o700 });
      const timeout = await desktop.evaluate(async ({ app, dialog }, [slow, file]) => {
        const original = process.env.ONEC_PYTHON;
        process.env.ONEC_PYTHON = slow;
        try {
          return await new Promise(resolve => {
            const deadline = setTimeout(() => resolve("timeout"), 25000);
            dialog.showErrorBox = (_, message) => { clearTimeout(deadline); resolve(message); };
            app.emit("open-file", { preventDefault() {} }, file);
          });
        } finally {
          if (original) process.env.ONEC_PYTHON = original;
          else delete process.env.ONEC_PYTHON;
        }
      }, [slow, path.join(root, module)]);
      await fs.access(path.join(profile, "started"));
      assert.equal(timeout, hint);
    }
    await activeTab(module, "bsl");
    await dialogs(desktop, page, root);
    console.log("Проверены запуск с модулем и передача XML формы в то же окно");
  } finally {
    await desktop.close();
  }
  const group = path.join(profile, "Папка отчётов");
  const name = "Проверка";
  const report = path.join(group, name, name + ".xml");
  await fs.mkdir(path.dirname(report), { recursive: true });
  await fs.mkdir(path.join(group, ".BetterTools"));
  await fs.writeFile(path.join(group, ".BetterTools/external-folder.json"), JSON.stringify({ format: 1, version: "2.20" }));
  await fs.writeFile(report, '<MetaDataObject version="2.20"><ExternalReport uuid="' + crypto.randomUUID() +
    '"><Properties><Name>' + name + '</Name></Properties><ChildObjects/></ExternalReport></MetaDataObject>');
  const reports = await open(report);
  try {
    const page = await reports.firstWindow();
    await page.waitForFunction(name => typeof active !== "undefined" && active?.ready &&
      active.n.kind === "ExternalReport" && active.mode === "object" && active.path.endsWith("/" + name + ".xml"), name);
    console.log("Проверено открытие XML внешнего отчёта");
    const project = await open(pathToFileURL(path.join(root, module)).href);
    try {
      const other = await project.firstWindow();
      const inTab = file => other.waitForFunction(file =>
        typeof active !== "undefined" && active?.ready && active.path === file, file);
      await inTab(module);
      await reports.evaluate(({ app }, file) => {
        app.emit("open-file", { preventDefault() {} }, file);
      }, pathToFileURL(path.join(root, form)).href);
      await inTab(form);
      assert.equal(await page.evaluate(() => active.n.kind), "ExternalReport");
      console.log("Событие открытия файла передано окну другой рабочей области");
    } finally {
      await project.close();
    }
  } finally {
    await reports.close();
  }
  await sharedProject(profile, env, open);
}

check().catch(error => { console.error(error); process.exitCode = 1; });
