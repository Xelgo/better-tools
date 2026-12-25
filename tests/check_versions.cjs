// node tests/check_versions.cjs [directory with the 1.0.0 packages] [optional 1.0.1 starter directory]
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const { execFileSync } = require("node:child_process");
const { choose, valid } = require("../starter/versions.cjs");

const versions = { "2.0.0": "", "1.2.0": "", "1.10.0": "", "1.11.0": "" };
assert.equal(choose("1.2.0", versions), "1.2.0");
assert.equal(choose("1.2.1", versions), "1.10.0");
assert.equal(choose("1.9.0", versions), "1.10.0");
assert.equal(choose("2.0.1", versions), "2.0.0");
assert.equal(choose(undefined, versions), "2.0.0");
assert.equal(choose("2.0.1", {}), undefined);
assert(!valid("../1.2.3"));
assert(!valid("1.01.1"));
console.log("Version selection OK");

async function check(base, packages, update) {
  const { _electron } = require("../ZCode/node_modules/playwright-core");
  const starter = path.join(base, "starter");
  const profile = path.join(base, "profile");
  const root = path.join(base, "Область");
  const folder = path.join(base, "Версии");
  const exe = path.join(starter, "Better Tools Starter.exe");
  const env = { ...process.env, ZCODE_DATA_BASE_DIR: profile, ZCODE_1C_ROOT: root };
  execFileSync("py", ["-I", "-m", "zipfile", "-e", path.join(packages, "better-tools-starter-1.0.0-win-x64.zip"), starter]);
  await fs.mkdir(root);
  await fs.mkdir(folder);
  let app, page;
  const pick = async (id, directory) => {
    await app.evaluate(({ dialog }, dir) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [dir] });
    }, directory);
    await page.click(id);
    await page.waitForSelector('#versions[aria-busy="false"]');
    assert.equal(await page.textContent("#versions .error"), "");
  };
  const click = async selector => {
    await page.click(selector);
    await page.waitForSelector('#versions[aria-busy="false"]');
    assert.equal(await page.textContent("#versions .error"), "");
  };
  const open = async (executablePath, options = env) => {
    app = await _electron.launch({ executablePath, args: [], env: options, timeout: 20000 });
    page = await app.firstWindow({ timeout: 14000 });
    page.setDefaultTimeout(15000);
    page.on("pageerror", error => console.error(error.message));
    console.log("Opened", await page.title());
  };
  try {
    await open(exe);
    await page.waitForSelector("#versions[open]");
    assert.equal(await page.textContent(".ideBadge"), "Нет IDE");
    await pick("#directory", folder);
    await pick("#local", packages);
    await click("#packages .install");
    await page.waitForSelector("#packages .uninstall");
    assert.equal(await page.textContent(".ideBadge"), "IDE 1.0.0");
    await page.click("#done");
    await page.keyboard.press("F2");
    await page.selectOption("#ideVersion", "1.0.0");
    await page.click("#save");
    await page.waitForSelector("#edit", { state: "hidden" });
    assert.equal(await page.textContent(".ideBadge"), "IDE 1.0.0");
    await page.click("#manager");
    await pick("#directory", base);
    const ide = path.join(folder, "better-tools-ide-1.0.0", "Better Tools IDE.exe");
    await fs.access(ide);
    console.log("Installed, selected and retained IDE after destination change");
    await page.click("#packages .uninstall");
    await click("#confirm");
    await assert.rejects(fs.access(ide), { code: "ENOENT" });
    await page.click("#done");
    assert.equal(await page.textContent(".ideBadge"), "Нет IDE");
    await page.click("#launch");
    await page.waitForSelector("#versions[open]");
    await pick("#directory", folder);
    await click("#packages .install");
    await page.click("#done");
    await page.keyboard.press("F2");
    await page.waitForSelector("#edit[open]");
    assert.equal(await page.inputValue("#ideVersion"), "1.0.0");
    await page.keyboard.press("Escape");
    await app.evaluate(({ BrowserWindow }) => {
      const win = BrowserWindow.getAllWindows()[0];
      const cp = process.getBuiltinModule("child_process");
      const spawn = cp.spawn;
      cp.spawn = (file, args, options) => {
        cp.spawn = spawn;
        global.handoff = [file, options.env.ZCODE_1C_ROOT, options.env.ZCODE_DATA_BASE_DIR];
        const child = new (process.getBuiltinModule("events").EventEmitter)();
        child.unref = () => {};
        process.nextTick(() => child.emit("spawn"));
        return child;
      };
      win.once("close", event => event.preventDefault());
    });
    await page.evaluate(() => window.starter.command("launch", {path: document.querySelector(".selected").dataset.path}));
    assert.deepEqual(await app.evaluate(() => global.handoff), [ide, root, profile]);
    await app.close();
    console.log("Removed, opened manager, restored saved preference");

    await open(ide);
    await page.waitForURL(/^http:\/\/127\.0\.0\.1:/);
    await page.waitForSelector("body");
    const state = await page.evaluate(async () => (await fetch("/api/workspace")).json());
    assert.equal(state.workspacePath, root);
    console.log("IDE opened workspace", state.workspacePath);
    await app.close();

    if (update) {
      await open(exe, { ...env, ZCODE_1C_ROOT: "" });
      await page.waitForSelector(".ideBadge + time:not(:empty)");
      assert.equal(await page.textContent(".ideBadge"), "IDE 1.0.0");
      await page.click("#manager");
      await pick("#local", update);
      await click("#starterUpdate .install");
      await page.waitForSelector("#starterUpdate .restart");
      await app.close();
      const updated = path.join(profile, "one-c/better-tools-starter-1.0.1/Better Tools Starter.exe");
      await open(updated, { ...env, ZCODE_1C_ROOT: "" });
      await page.click("#manager");
      await page.waitForSelector("#starterUpdate strong");
      assert.match(await page.innerText("#starterUpdate"), /1\.0\.1/);
      await page.waitForSelector("#packages .uninstall");
      await page.click("#packages .uninstall");
      await click("#confirm");
      await assert.rejects(fs.access(ide), { code: "ENOENT" });
      console.log("Starter update retained IDE and profile, post-launch removal OK");
    }
  } catch (error) {
    if (page && !page.isClosed()) console.error((await page.innerText("body")).slice(0, 900));
    throw error;
  } finally {
    await app?.close().catch(() => {});
  }
}

if (process.argv[2]) (async () => {
  const base = await fs.mkdtemp(path.join(os.tmpdir(), "bt-packages-"));
  try {
    await check(base, process.argv[2], process.argv[3]);
  } finally {
    await fs.rm(base, { recursive: true, force: true, maxRetries: 6 });
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
