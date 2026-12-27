// Run with node tests/check_menu.cjs after building the desktop main process.
const { _electron } = require("../ZCode/node_modules/playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const execFile = require("node:util").promisify(require("node:child_process").execFile);

async function pressAlt(win) {
  // Page keyboard events bypass the Windows menu. Target only this test window.
  const hwnd = await win.evaluate(w => w.getNativeWindowHandle().readUInt32LE());
  await execFile("powershell.exe", ["-NoProfile", "-Command", `
    Add-Type -Name MenuTest -Namespace BetterTools -MemberDefinition '
      [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr key, IntPtr data);
    '
    $window = [IntPtr]${hwnd}
    # WM_SYSKEYDOWN and WM_SYSKEYUP for VK_MENU (left Alt).
    [BetterTools.MenuTest]::PostMessage($window, 0x104, [IntPtr]18, [IntPtr]0x20380001)
    [BetterTools.MenuTest]::PostMessage($window, 0x105, [IntPtr]18, [IntPtr]0xc0380001)
  `], { windowsHide: true });
}

async function checkFolderPicker(desktop, page, win, tmp) {
  const folder = path.join(tmp, "Выгрузка XML");
  await fs.mkdir(folder);
  await fs.writeFile(path.join(folder, "1Cv8.1CD"), "");
  await page.evaluate(folder => projects.post({
    op: "bind", owner: "main", base: { kind: "file", name: "Тест", folder },
  }), folder);
  await page.reload();
  await page.waitForSelector("#wsApps button", { state: "attached" });
  if (!await page.isVisible("#wsApps")) await page.click("#applications");
  let finishList;
  const pending = new Promise(resolve => { finishList = resolve; });
  await page.route("**/api/workspace", async route => {
    if (route.request().postDataJSON()?.op !== "listExtensions") return route.continue();
    await pending;
    await route.fulfill({ json: { extensions: ["Пример"] } });
  });
  let browserRequests = 0;
  await page.route("**/api/browse", route => {
    browserRequests++;
    return route.fulfill({ json: { path: "" } });
  });
  await desktop.evaluate(({ dialog }, { win, folder }) => {
    let calls = 0;
    dialog.showOpenDialog = async (parent, options) => {
      if (parent !== win || !options.properties.includes("openDirectory")) throw Error("Wrong picker");
      calls++;
      if (calls === 2) return { canceled: true, filePaths: [] };
      return { canceled: false, filePaths: [calls === 1 ? folder : folder + " расширения"] };
    };
  }, { win, folder });
  await page.locator("#wsApps button").first().click({ button: "right" });
  await page.getByRole("menuitem", { name: "Выгрузить конфигурацию/расширение в XML…" }).click();
  assert.ok(await page.isChecked("#wsImportConfiguration"));
  await page.click("#wsReadExtensions");
  const browse = page.locator('#wsTarget + [data-browse="folder"]');
  const target = page.locator("#wsTarget");
  try {
    await browse.click();
    await page.waitForSelector('#wsTarget + button:enabled');
    assert.equal(browserRequests, 0, "Electron should own the folder picker");
    assert.equal(await target.inputValue(), folder);
    assert.equal(await page.innerText("#wsReadExtensions"), "Остановить");
    assert.ok(await page.isEnabled("#wsReadExtensions"));
  } finally {
    finishList();
  }
  await page.waitForSelector("#wsExtensions tbody tr");
  await browse.click();
  await page.waitForSelector('#wsTarget + button:enabled');
  assert.equal(await target.inputValue(), folder);
  await page.check("#wsExtensions tbody input[type=checkbox]");
  const extension = page.getByLabel("Папка XML · Пример");
  await page.locator('#wsExtensions button[data-browse="folder"]').click();
  await page.waitForSelector("#wsExtensions button:enabled");
  assert.equal(await extension.inputValue(), folder + " расширения");
  assert.equal(browserRequests, 0);
  assert.ok(await page.isEnabled("#wsApply"));
  await page.click("#wsReadExtensions");
  await page.waitForSelector("#wsExtensions tbody tr");
  assert.equal(await extension.inputValue(), folder + " расширения");
  assert.equal(await page.innerText("#wsError"), "");
  await page.click("#wsCancel");
}

async function checkPanelWindow(desktop,page) {
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.evaluate(() => panelDock.show("dbgMeasurePanel"));
  const slot = "#dbgMeasurePanel";
  const [popup] = await Promise.all([desktop.waitForEvent("window", {timeout:8000}), page.click(slot + " .panelDetach")]);
  popup.setDefaultTimeout(6500);
  await popup.waitForSelector(slot);
  const panelWin = await desktop.browserWindow(popup);
  assert.equal(await panelWin.evaluate(w => w.isResizable() && w.isMaximizable() && w.isMinimizable()),true);
  await popup.click(slot + " .panelPin");
  assert.equal(await panelWin.evaluate(w => w.isAlwaysOnTop()),true);
  await panelWin.evaluate(w => w.maximize());
  await popup.waitForFunction(() => document.querySelector("#dbgMeasurePanel").clientWidth > innerWidth * .93);
  await panelWin.evaluate(w => w.unmaximize());
  await panelWin.evaluate(w => w.minimize());
  await page.evaluate(() => panelDock.show("dbgMeasurePanel"));
  await panelWin.evaluate(w => w.close());
  await page.waitForSelector(slot + " .panelDetach",{timeout:5000});
  assert.equal(await page.locator(slot).count(),1);
  assert.deepEqual(errors,[]);
  await page.evaluate(() => panelDock.show("dbgMeasurePanel",false));
}

async function check(tmp) {
  const root = path.join(tmp, "workspace");
  await fs.mkdir(root);
  await fs.writeFile(path.join(root, "Configuration.xml"),
    "<MetaDataObject><Configuration><Properties><Name>Sample</Name></Properties>" +
    "<ChildObjects/></Configuration></MetaDataObject>");
  const desktop = await _electron.launch({
    executablePath: path.resolve("ZCode/node_modules/electron/dist/electron.exe"),
    args: [path.resolve("ZCode/packages/desktop")],
    cwd: path.resolve("ZCode"),
    env: {
      ...process.env, ONEC_NO_LSP: "1", ZCODE_1C_ROOT: root,
      ZCODE_DESKTOP_USER_DATA_DIR: path.join(tmp, "userdata"),
      ZCODE_DESKTOP_APPLICATION_NAME: "Menu test " + process.pid,
      ZCODE_DISABLE_FIXED_REMOTE_DEBUGGING_PORT: "1",
      ZCODE_DATA_BASE_DIR: path.join(tmp, "profile"),
    },
  });
  try {
    const page = desktop.windows()[0] || await desktop.firstWindow();
    await page.waitForSelector("#addProject", { state: "attached" });
    if (await page.getAttribute("html", "lang") !== "ru") {
      await page.click("#ideSettings");
      await page.click('[data-section="interface"]');
      await page.selectOption("#wsLanguage", "ru");
      await page.click("#wsApply");
      await Promise.all([page.waitForEvent("domcontentloaded"), page.click(".question .yes")]);
    }
    await page.bringToFront();
    const win = await desktop.browserWindow(page);
    await win.evaluate(w => w.focus());
    await checkPanelWindow(desktop, page);
    assert.equal(await win.evaluate(w => w.isMenuBarAutoHide()), false);
    assert.equal(await win.evaluate(w => w.isMenuBarVisible()), true);
    await pressAlt(win);
    assert.equal(await win.evaluate(w => w.isMenuBarVisible()), true, "Alt should keep the menu visible");
    await page.keyboard.press("Escape");
    const readMenu = () => desktop.evaluate(({ Menu }) => {
      const labels = menu => menu.items.filter(i => i.label).flatMap(i =>
        i.submenu ? [i.label, ...labels(i.submenu)] : [i.label]);
      const menu = Menu.getApplicationMenu();
      return { headings: menu.items.map(i => i.label), labels: labels(menu) };
    });
    const initial = await readMenu();
    assert.deepEqual(initial.headings, ["Файл", "Правка", "Вид", "Отладка", "Окно", "Справка"]);
    assert.doesNotMatch(initial.labels.join(" "), /\p{Script=Han}/u);
    assert.ok(initial.labels.includes("Экспортировать журналы ZCode"));
    assert.ok(initial.labels.includes("Очистить все данные ZCode…"));
    await desktop.evaluate(async ({ Menu }, win) => {
      if (!win.isMenuBarVisible()) throw Error("Menu hidden");
      const viewItem = label => Menu.getApplicationMenu().items
        .find(i => i.label === "Вид").submenu.items.find(i => i.label === label);
      const reset = "Фактический размер";
      for (const [label, factor] of [["Увеличить масштаб", 1.1], [reset, 1]]) {
        const item = viewItem(label);
        if (!item.enabled) throw Error("Disabled command " + label);
        item.click({}, win, win.webContents);
        // The menu is rebuilt asynchronously once the zoom setting has been saved.
        const deadline = Date.now() + 5000;
        while (viewItem(reset).enabled !== (factor !== 1)) {
          if (Date.now() >= deadline) throw Error("Menu did not refresh after " + label);
          await new Promise(resolve => setTimeout(resolve, 50));
        }
        if (Math.abs(win.webContents.getZoomFactor() - factor) > 0.001)
          throw Error("Unexpected zoom after " + label);
      }
    }, win);
    assert.deepEqual(await readMenu(), initial);
    assert.equal(await win.evaluate(w => w.isMenuBarVisible()), true);
    await checkFolderPicker(desktop, page, win, tmp);
    // The title bar, the menus and the dialogs of the system follow the button, "Авто" returns them to the system.
    for (const last of [false, false, true]) {
      await page.click("#theme");
      const mode = { "Тема: Авто": "system", "Тема: Светлая": "light", "Тема: Тёмная": "dark" }[await page.getAttribute("#theme", "title")];
      assert.equal(mode === "system", last);
      const deadline = Date.now() + 5000;
      while (await desktop.evaluate(({ nativeTheme }) => nativeTheme.themeSource) !== mode) {
        if (Date.now() > deadline) throw Error("The system theme is not " + mode);
        await page.waitForTimeout(30);
      }
    }
    const debug = label => desktop.evaluate(({ Menu }, { win, label }) => {
      const item = Menu.getApplicationMenu().items.find(i => i.label === "Отладка")
        .submenu.items.find(i => i.label === label);
      if (!item) throw Error("Missing command " + label);
      // Electron passes this flag for a choice with Enter too, not only for a combination.
      if (item.enabled) item.click({ triggeredByAccelerator: true }, win, win.webContents);
      return item.enabled;
    }, { win, label });
    for (const label of ["Продолжить", "Шаг через", "Шаг в", "Шаг из", "Идти до курсора", "Начать замер",
      "Отключить", "Завершить", "Отключить все точки останова", "Включить все точки останова", "Убрать все точки останова"])
      assert.equal(await debug(label), false, label);
    for (const label of ["Предметы отладки", "Точки останова", "Стек вызовов", "Локальные переменные", "Табло", "Замеры"]) {
      assert.ok(await debug(label));
      await page.getByRole("region", { name: label, exact: true }).waitFor();
    }
    const panels = () => desktop.evaluate(({ Menu }) => Menu.getApplicationMenu().items
      .find(i => i.label === "Окно").submenu.items.find(i => i.label === "Показать панель")
      .submenu.items.filter(i => i.label).map(i => {
        if (i.label !== "Другие…" && (!i.icon || i.icon.isEmpty())) throw Error("Missing icon " + i.label);
        return [i.label, i.enabled];
      }));
    const showPanel = label => desktop.evaluate(({ Menu }, { win, label }) => Menu.getApplicationMenu().items
      .find(i => i.label === "Окно").submenu.items.find(i => i.label === "Показать панель")
      .submenu.items.find(i => i.label === label).click({}, win, win.webContents), { win, label });
    const quick = await panels();
    assert.equal(quick.length, 8);
    assert.equal(quick.at(-1)[0], "Другие…");
    // No document is open, so there is nothing to show in the properties.
    assert.deepEqual(quick.filter(([, enabled]) => !enabled).map(([label]) => label), ["Свойства / Структура модуля"]);
    await showPanel("Процессы");
    await page.waitForSelector('.dockTab[data-panel="processes"]:focus');
    await showPanel("Другие…");
    await page.locator("#panelDialog").getByRole("button", { name: "Журнал событий" }).click();
    await page.waitForSelector('.dockTab[data-panel="journal"]:focus');
    await desktop.evaluate(({ Menu }, win) => Menu.getApplicationMenu().items.find(i => i.label === "Окно")
      .submenu.items.find(i => i.label === "Кнопки панели…").click({}, win, win.webContents), win);
    await page.waitForSelector('#toolList [data-tool="save"]:focus');
    await page.keyboard.press("Escape");
    const watchDraft = () => page.evaluate(() => monaco.editor.getEditors()
      .find(input => input.getContainerDomNode().id === "dbgExpression").getValue());
    await page.locator("#dbgExpression .monaco-editor").click();
    await page.keyboard.insertText("2 + 2");
    await page.locator("#dbgStack .dbgClose").click();
    assert.equal(await watchDraft(), "2 + 2");
    assert.equal(await page.locator(".dbgPanel:visible").count(), 5);
    assert.ok(await debug("Конфигурации запуска…"));
    await page.waitForSelector("#profileAdd");
    await page.click("#wsCancel");
    assert.ok(await debug("Остановка по ошибке…"));
    await page.waitForSelector("#dbgRuleAdd");
    await page.click("#wsCancel");
    assert.ok(await debug("Настройки отладки…"));
    await page.waitForSelector("#dbgErrors");
    await page.click("#wsCancel");
    await page.click("#perspective button[value=debug]");
    assert.equal(await page.locator("#dbgStack").isVisible(), true);
    await page.click("#perspective button[value=git]");
    await page.waitForSelector("#gitChanges");
    assert.equal(await page.locator("#dbgStack").isVisible(), false);
    await page.click("#perspective button[value=development]");
    assert.equal(await page.locator("#dbgStack").isVisible(), false);
    assert.equal(await watchDraft(), "2 + 2");
    const calls = [];
    let connected = true;
    await page.route("**/api/debug", route => {
      const { op } = route.request().postDataJSON();
      calls.push(op);
      if (op === "disconnect") connected = false;
      return route.fulfill({ json: connected ? {
        session: "mock", application: "Тест", recording: true, canTerminate: false,
        targets: [{ id: "one", kind: "ManagedClient", connected: true }],
        stops: { one: { id: "pause", frames: [{ name: "Тест", line: 7 }] } },
      } : {} });
    });
    await page.reload();
    await page.waitForSelector("#dbgStack [data-frame]");
    const deadline = Date.now() + 5000;
    while (!(await readMenu()).labels.includes("Завершить замер")) {
      if (Date.now() > deadline) throw Error("Menu state did not update");
      await page.waitForTimeout(30);
    }
    assert.equal(await debug("Завершить"), false);
    await page.click("#ideSettings");
    await page.click('[data-binding="debug"]');
    await page.keyboard.press("F6");
    await page.click("#wsApply");
    await page.waitForSelector("#wsDialog", { state: "hidden" });
    const look = () => desktop.evaluate(({ Menu }) => Menu.getApplicationMenu().items
      .find(i => i.label === "Отладка").submenu.items.filter(i => i.label)
      .map(i => [i.label, i.accelerator ?? "", !!i.icon && !i.icon.isEmpty(), i.registerAccelerator]));
    while ((await look()).find(([label]) => label === "Продолжить")[1] !== "F6") {
      if (Date.now() > deadline + 5000) throw Error("The menu shows an old combination");
      await page.waitForTimeout(30);
    }
    const shown = await look();
    assert.deepEqual(Object.fromEntries(shown.filter(([, key]) => key).map(([label, key]) => [label, key])), {
      "Запустить отладку": "F6", "Продолжить": "F6", "Шаг через": "F10", "Шаг в": "F11", "Шаг из": "Shift+F11",
    });
    assert.ok(shown.every(([, , icon, registered]) => icon && registered === false), "Icons in the menu");
    await page.keyboard.press("F5");
    await page.keyboard.press("F6");
    assert.equal(await debug("Шаг через"), true);
    assert.equal(await debug("Отключить"), true);
    await page.waitForFunction(() => !!document.querySelector("#perspective [value=development][aria-pressed=true]"));
    assert.equal(calls.filter(op => op === "Continue").length, 1);
    assert.ok(calls.includes("Step") && calls.includes("disconnect"));
    console.log("OK", initial.labels);
  } finally {
    await desktop.close();
  }
}

(async () => {
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), "better-tools-menu-"));
  try {
    await check(tmp);
  } finally {
    await fs.rm(tmp, { recursive: true, force: true, maxRetries: 5 });
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
