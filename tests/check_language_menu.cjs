// Run against a packaged IDE in an isolated display, as in check_menu.cjs.
const { _electron } = require("playwright-core");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");

async function check() {
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), "lang-"));
  const root = path.join(profile, "workspace");
  await fs.mkdir(root);
  const target = path.resolve(process.argv[2]);
  const packaged = (await fs.stat(target)).isFile();
  const desktop = await _electron.launch({
    executablePath: packaged ? target : require("electron"),
    args: packaged ? [] : [target],
    env: { ...process.env, ONEC_NO_LSP: "1",
      ZCODE_DATA_BASE_DIR: profile, ZCODE_1C_ROOT: root },
  });
  try {
    const page = await desktop.firstWindow();
    await page.waitForFunction("window.oneCLanguage && window.openReference");
    const first = await desktop.evaluate(({ app }) => app.getPreferredSystemLanguages()[0]);
    const system = /^ru(-|$)/i.test(first) ? "ru" : "en";
    assert.equal(await page.locator("html").getAttribute("lang"), system);
    if (process.env.BT_STARTER) {
      const html = JSON.parse(execFileSync(process.env.BT_STARTER, ["--cli", "page"], {
        env: { ...process.env, ZCODE_DATA_BASE_DIR: profile }, encoding: "utf8",
      }));
      assert.ok(html.includes(`lang="${system}" data-language="system"`));
      console.log("First preference", first, "IDE and starter", system);
    }
    await desktop.evaluate(({ dialog }) => {
      dialog.showOpenDialog = async (_parent, options) => {
        globalThis.openOptions = options;
        return globalThis.openResult ?? { canceled: true, filePaths: [] };
      };
      dialog.showSaveDialog = async (_parent, options) => {
        globalThis.saveOptions = options;
        return globalThis.saveResult ?? { canceled: true };
      };
    });
    const readMenu = () => desktop.evaluate(({ Menu }) => Menu.getApplicationMenu().items.map(item => ({
      title: item.label, items: item.submenu.items.map(i => i.label),
    })));
    for (const lang of system === "en" ? ["ru", "en"] : ["en", "ru"]) {
      await page.click("#ideSettings");
      await page.click('[data-section="interface"]');
      await page.selectOption("#wsLanguage", lang);
      await page.click("#wsApply");
      await page.waitForSelector(".question");
      // The menu speaks the language of the page: "Later" would leave both as they are.
      const file = title => title === "Файл" || title === "File";
      assert.equal((await readMenu()).find(item => file(item.title)).title, lang === "ru" ? "File" : "Файл");
      await Promise.all([page.waitForEvent("domcontentloaded"), page.click(".question .yes")]);
      await page.waitForFunction("window.oneCLanguage && window.openReference");
      assert.equal(await page.locator("html").getAttribute("lang"), lang);
      const menu = await readMenu();
      assert.ok(menu.some(item => item.title === (lang === "ru" ? "Файл" : "File")));
      const edit = menu.find(item => item.title === (lang === "ru" ? "Правка" : "Edit"));
      assert.ok(edit.items.includes(lang === "ru" ? "Повторить" : "Redo"));
      const debug = lang === "ru" ? "Отладка" : "Debug";
      assert.ok(menu.find(item => item.title === debug).items.includes(lang === "ru" ? "Шаг через" : "Step over"));
      assert.ok(menu.find(item => item.title === debug).items.includes(lang === "ru" ? "Отключить" : "Detach"));
      await page.evaluate(() => oneCChooseFolder());
      await page.evaluate(() => oneCSaveSettings("better-tools-settings.json",
        JSON.stringify({ format: "better-tools-ide-settings", version: 1 })));
      const titles = await desktop.evaluate(() => [globalThis.openOptions, globalThis.saveOptions]
        .map(({ title, buttonLabel }) => [title, buttonLabel]));
      assert.deepEqual(titles, lang === "ru"
        ? [["Выберите папку", "Выбрать"], ["Экспорт настроек IDE", "Сохранить"]]
        : [["Select folder", "Select"], ["Export IDE settings", "Save"]]);
      for (const [mode, extensions] of [["processor", ["xml", "epf", "erf"]], ["restore", ["dt"]]]) {
        await desktop.evaluate(() => { globalThis.openResult = { canceled: false, filePaths: ["selected"] }; });
        assert.equal(await page.evaluate(mode => oneCChooseFile(mode, ""), mode), "selected");
        const options = await desktop.evaluate(() => globalThis.openOptions);
        assert.deepEqual(options.properties, ["openFile"]);
        assert.deepEqual(options.filters[0].extensions, extensions);
      }
      for (const [mode, extension] of [["cf", "cf"], ["cfe", "cfe"], ["backup", "dt"]]) {
        const name = "Проверка." + extension;
        const pick = () => page.evaluate(([mode, file]) => oneCChooseFile(mode, file), [mode, path.join(root, name)]);
        await desktop.evaluate(() => { globalThis.saveResult = { canceled: true }; });
        assert.equal(await pick(), "");
        const options = await desktop.evaluate(() => globalThis.saveOptions);
        assert.equal(options.defaultPath, path.join(root, name));
        assert.deepEqual(options.filters[0].extensions, [extension]);
        await desktop.evaluate(() => { globalThis.saveResult = { canceled: false, filePath: "Проверка" }; });
        assert.equal(await pick(), name);
      }
      await desktop.evaluate(() => { delete globalThis.openResult; delete globalThis.saveResult; });
      if (!process.env.LANGUAGE_SHOTS || process.env.GITHUB_ACTIONS !== "true" || process.platform !== "linux") continue;
      for (const theme of ["light", "dark"]) {
        await page.evaluate(theme => ideTheme.set(theme), theme);
        await desktop.evaluate(({ Menu, BrowserWindow }, label) => {
          Menu.getApplicationMenu().items.find(item => item.label === label).submenu.popup({
            window: BrowserWindow.getAllWindows()[0], x: 175, y: 16,
          });
        }, debug);
        await page.waitForTimeout(450);
        const png = await desktop.evaluate(async ({ desktopCapturer, screen }) => {
          const thumbnailSize = screen.getPrimaryDisplay().size;
          const [display] = await desktopCapturer.getSources({ types: ["screen"], thumbnailSize });
          return display.thumbnail.toPNG().toString("base64");
        });
        await fs.writeFile(path.join(process.env.LANGUAGE_SHOTS, "desktop-" + lang + "-" + theme + ".png"),
          Buffer.from(png, "base64"));
        await desktop.evaluate(({ Menu }, label) =>
          Menu.getApplicationMenu().items.find(item => item.label === label).submenu.closePopup(), debug);
      }
    }
  } finally {
    await desktop.close();
  }
}

check().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
