// End-to-end starter checks. Use a disposable profile and intercept OS handoffs.
const { _electron } = require("../ZCode/node_modules/playwright-core");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");

async function checkExecutable() {
  const prepare = () =>
    execFileSync("py", ["-I", "-X", "utf8", "starter/launcher.pyw", "--prepare"], {
      encoding: "utf8",
      windowsHide: true,
    }).trim();
  const executable = prepare();
  assert.equal(path.basename(executable), "better tools.exe");
  const before = await fs.stat(executable);
  assert.equal(prepare(), executable);
  assert.equal((await fs.stat(executable)).mtimeMs, before.mtimeMs);

  const { Data, NtExecutable, NtExecutableResource, Resource } = require("../ZCode/node_modules/resedit");
  const exe = NtExecutable.from(await fs.readFile(executable));
  const { entries } = NtExecutableResource.from(exe);
  const [info] = Resource.VersionInfo.fromEntries(entries);
  const strings = info.getStringValues(info.getAllLanguagesForStringValues()[0]);
  assert.equal(strings.FileDescription, "better tools");
  assert.equal(strings.ProductName, "better tools");
  assert.equal(strings.OriginalFilename, "better tools.exe");
  const icon = Data.IconFile.from(await fs.readFile("ZCode/packages/desktop/one-c/web/brand/better-tools.ico"));
  const [group] = Resource.IconGroupEntry.fromEntries(entries);
  assert.deepEqual(
    group.getIconItemsFromEntries(entries).map((item) => Buffer.from(item.bin)),
    icon.icons.map(({ data }) => Buffer.from(data.bin)),
  );
  return executable;
}

async function check(base) {
  const executablePath = await checkExecutable();
  const profile = path.join(base, "profile");
  const saved = path.join(profile, "one-c", "workspaces");
  const legacy = path.join(base, "Выгрузка");
  const root = path.join(base, "Пустая область");
  for (const dir of [saved, legacy, root]) await fs.mkdir(dir, { recursive: true });
  const source = path.join(legacy, "Configuration.xml");
  await fs.writeFile(source, "external source");
  const hash = createHash("sha256").update(root.toLowerCase()).digest("hex");
  const index = path.join(saved, hash + ".json");
  const projects = [{ path: legacy }];
  await fs.writeFile(path.join(saved, "old.json"), JSON.stringify({ projects }));
  await fs.writeFile(index, JSON.stringify({ workspacePath: root, projects }));
  const catalog = () =>
    fs.readFile(path.join(profile, "one-c", "launcher.json"), "utf8").then(JSON.parse);
  const row = ".workspace";
  let app, page;
  async function start() {
    app = await _electron.launch({
      executablePath,
      args: [path.resolve("starter/main.cjs")],
      env: { ...process.env, ZCODE_DATA_BASE_DIR: profile, ZCODE_1C_ROOT: "" },
    });
    page = await app.firstWindow();
    page.setDefaultTimeout(4000);
    await page.waitForSelector(row);
    assert(await page.isHidden("#empty"));
    assert.equal(await app.evaluate(({ app }) => app.getName()), "better tools");
    assert.equal(await app.evaluate(() => process.execPath), executablePath);
    assert.equal(await page.title(), "Рабочие области · better tools");
    assert.equal(await page.locator("header strong").textContent(), "better tools");
    assert(await page.locator("header img").evaluate((img) => img.naturalWidth > 0));
    await app.evaluate(({ dialog, shell, clipboard }, legacy) => {
      clipboard.writeText = (value) => { global.mcpCopy = value; };
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [legacy] });
      shell.openPath = async (p) => {
        global.opened = p;
        return "";
      };
    }, legacy);
  }
  try {
    await start();
    assert.equal(await page.locator(row).count(), 2);
    await page.click("#add");
    await page.locator(".selected").filter({ hasText: "Выгрузка" }).waitFor();
    assert.equal(await page.locator(row).count(), 2);
    await page.click("#folder");
    assert.equal(await app.evaluate(() => global.opened), legacy);
    await page.click("#create");
    await page.fill("#parent", base);
    await page.fill("#name", "Выгрузка");
    await page.click("#save");
    await page.waitForSelector("dialog .error:not(:empty)");
    await page.fill("#name", "Тестовая база");
    assert.equal(await page.inputValue("#hashThreads"), "16");
    await page.fill("#hashThreads", "7");
    await page.click("#save");
    await page.locator(".selected").filter({ hasText: "Тестовая база" }).waitFor();
    const created = path.join(base, "Тестовая база");
    assert.deepEqual(await fs.readdir(created), []);
    await page.click("#settings");
    await page.waitForSelector("#edit[open]");
    assert.equal(await page.inputValue("#hashThreads"), "7");
    await page.waitForSelector("#mcpPort:enabled");
    const port = Number(await page.inputValue("#mcpPort"));
    assert(port > 0 && port <= 65535);
    assert(await page.isChecked("#mcpEnabled"));
    await page.click("#copyMcp");
    await page.waitForSelector("#copyMcp[data-copied]");
    const json = JSON.parse(await app.evaluate(() => global.mcpCopy));
    assert.equal(json.mcpServers["better-tools"].args[1], "http://127.0.0.1:" + port);
    const occupied = require("node:net").createServer();
    await new Promise((resolve) => occupied.listen(0, "127.0.0.1", resolve));
    const manual = occupied.address().port;
    try {
      await page.fill("#mcpPort", String(manual));
      assert(await page.isDisabled("#copyMcp"));
      await page.click("#save");
      await page.waitForSelector("#edit .error:not(:empty)");
      assert.match(await page.textContent("#edit .error"), /занят/);
    } finally {
      await new Promise((resolve) => occupied.close(resolve));
    }
    await page.uncheck("#mcpEnabled");
    await page.fill("#hashThreads", "33");
    await page.click("#save");
    assert(await page.isVisible("#hashThreads:invalid"));
    await page.fill("#hashThreads", "4");
    await page.fill("#name", "Моя область");
    await page.check("#pin");
    await page.click("#save");
    await page.locator(row).first().filter({ hasText: "Моя область" }).waitFor();
    await page.fill("#search", "тестовая");
    assert.equal(await page.locator(row).count(), 1);
    await page.fill("#search", "нет совпадений");
    assert(await page.isDisabled("#launch"));
    assert(await page.isVisible("#empty"));
    await page.fill("#search", "");
    await page.locator(row).filter({ hasText: "Выгрузка" }).click();
    await page.click("#remove");
    assert.equal(await page.textContent("#targetPath"), legacy);
    assert.equal(await page.isChecked("#deleteFolder"), false);
    await page.check("#deleteFolder");
    assert.equal(await page.textContent("#confirm"), "Удалить навсегда");
    assert.match(await page.textContent("#deletionHint"), /безвозвратно/);
    await page.keyboard.press("Escape");
    assert.equal(await page.locator(row).count(), 3);
    await page.click("#remove");
    assert.equal(await page.isChecked("#deleteFolder"), false);
    assert.equal(await page.textContent("#confirm"), "Удалить из списка");
    await page.click("#confirm");
    await page.waitForFunction(() => document.querySelectorAll(".workspace").length === 2);
    assert.equal(await fs.readFile(source, "utf8"), "external source");
    assert.equal((await fs.readdir(saved)).length, 2);
    await app.close();
    await start();
    assert.equal(await page.locator(row).count(), 2);
    assert.match(await page.locator(row).first().innerText(), /Моя область/);
    await page.keyboard.press("F2");
    await page.waitForSelector("#edit[open]");
    assert.equal(await page.inputValue("#hashThreads"), "4");
    assert.equal(Number(await page.inputValue("#mcpPort")), manual);
    assert.equal(await page.isChecked("#mcpEnabled"), false);
    await page.keyboard.press("Escape");
    await fs.rmdir(root);
    await page.locator(row).last().dblclick();
    await page.waitForSelector("#error:not(:empty)");
    await page.keyboard.press("Delete");
    await page.check("#deleteFolder");
    // A junction substituted for the selected directory must never redirect deletion.
    await fs.symlink(legacy, root, "junction");
    await page.click("#confirm");
    await page.waitForSelector("#deletion .error:not(:empty)");
    assert.match(await page.textContent("#deletion .error"), /ссылке/);
    await page.uncheck("#deleteFolder");
    assert.equal(await page.textContent("#confirm"), "Удалить из списка");
    assert(await page.isHidden("#deletion .error"));
    assert.equal((await catalog()).length, 2);
    assert((await fs.lstat(root)).isSymbolicLink());
    assert.equal(await fs.readFile(source, "utf8"), "external source");
    await page.click("#deletion .cancel");
    await fs.unlink(root);

    // A junction inside a real workspace is removed with the tree, leaving its target intact.
    const nested = path.join(root, ".BetterTools");
    await fs.mkdir(nested, { recursive: true });
    await fs.writeFile(path.join(nested, "workspace.json"), JSON.stringify({ projects }));
    await fs.writeFile(path.join(root, "local.txt"), "local source");
    await fs.symlink(legacy, path.join(root, "linked"), "junction");
    await page.click("#remove");
    assert.equal(await page.textContent("#targetPath"), root);
    await page.check("#deleteFolder");
    await page.click("#confirm");
    await page.waitForSelector("#deletion", { state: "hidden" });
    await assert.rejects(fs.lstat(root), { code: "ENOENT" });
    assert.deepEqual(await fs.readdir(saved), ["old.json"]);
    assert.equal(await fs.readFile(source, "utf8"), "external source");
    assert.deepEqual((await catalog()).map((entry) => entry.path), [created]);
    await app.close();
    await start();
    assert.equal(await page.locator(row).count(), 1);
    // A new workspace can have a custom display name and no recovery index yet.
    await page.click("#remove");
    assert.equal(await page.textContent("#target"), "Моя область");
    assert.equal(await page.textContent("#targetPath"), created);
    await page.check("#deleteFolder");
    await page.click("#confirm");
    await page.waitForSelector("#empty");
    await assert.rejects(fs.lstat(created), { code: "ENOENT" });
    assert.deepEqual(await catalog(), []);
    await page.click("#add");
    await page.locator(".selected").filter({ hasText: "Выгрузка" }).waitFor();
    await app.evaluate(({ app }) => {
      const cp = process.getBuiltinModule("child_process");
      cp.spawn = (executable, args, options) => {
        const child = new (process.getBuiltinModule("events").EventEmitter)();
        child.unref = () => {};
        global.handoff = {
          executable,
          args,
          root: options.env.ZCODE_1C_ROOT,
          profile: options.env.ZCODE_DATA_BASE_DIR,
        };
        process.nextTick(() => child.emit("spawn"));
        return child;
      };
      app.on("before-quit", (e) => e.preventDefault());
    });
    const closed = page.waitForEvent("close", { timeout: 5000 });
    await page.keyboard.press("Enter");
    await closed;
    const handoff = await app.evaluate(() => global.handoff);
    assert.equal(handoff.executable, executablePath);
    assert.equal(handoff.root, legacy);
    assert.equal(handoff.profile, profile);
    assert.equal(handoff.args[0], path.resolve("ZCode/packages/desktop"));
    assert((await catalog()).find((item) => item.path === legacy).lastUsed > 0);
  } finally {
    await app?.evaluate(({ app }) => app.exit(0)).catch(() => {});
  }
}

(async () => {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), "zcode-starter-"));
  try {
    await check(base);
    console.log("Workspace starter OK");
  } finally {
    await fs.rm(base, { recursive: true, force: true, maxRetries: 8 });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
