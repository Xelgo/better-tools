// Run from the repository root with the built desktop and the installed BSL analyzer.
const { _electron } = require("../ZCode/node_modules/playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { mkdtemp, rm } = require("node:fs/promises");
const { tmpdir } = require("node:os");

async function check(root) {
  const fixture = execFileSync(process.argv[2] || "python3", ["-B", "-X", "utf8", "-c", String.raw`
import sys, json
from pathlib import Path
sys.path.insert(0, "tests")
from check_project_context import fixture
from projects import Workspace
from metadata import Dump
root = Path(sys.argv[1]).resolve()
base, a, b, table, module, method, _ = fixture(root)
workspace = Workspace(Dump(base), root / "profile/one-c/workspaces/test.json")
try:
    for extension in [a, b]:
        workspace.change(dict(op="project", path=str(extension), kind="extension", owner="main",
                              revision=workspace.state["revision"]))
    print(json.dumps([str(base), a.name, workspace.state["projects"][1]["id"], module, method, table]))
finally:
    workspace.close()
`, root], { encoding: "utf8", env: {...process.env, ZCODE_DATA_BASE_DIR: path.join(root, "profile")} });
  const [base, label, id, moduleName, method, table] = JSON.parse(fixture);
  const app = await _electron.launch({
    executablePath: process.argv[3] || require("../ZCode/node_modules/electron"),
    args: [path.resolve("ZCode/packages/desktop")],
    cwd: path.resolve("ZCode"),
    env: {...process.env, ZCODE_1C_ROOT: base, ONEC_NO_LSP: "", PYTHONDONTWRITEBYTECODE: "1",
      ZCODE_DESKTOP_USER_DATA_DIR: path.join(root, "userdata"), ZCODE_DATA_BASE_DIR: path.join(root, "profile"),
      ZCODE_DESKTOP_APPLICATION_NAME: "Context " + process.pid, ZCODE_DISABLE_FIXED_REMOTE_DEBUGGING_PORT: "1"},
  });
  try {
    const page = app.windows()[0] || await app.firstWindow();
    page.setDefaultTimeout(20000);
    await page.waitForSelector(".projectRow");
    const project = page.locator(".projectRow").filter({hasText: label}).first();
    await page.evaluate(async p => show(await resolveFileNode(p), "bsl"), "@" + id + "/CommonModules/Проверка/Ext/Module.bsl");
    async function verify(selected) {
      await page.waitForSelector('#bslStatus[data-state="ready"]');
      const text = "Процедура Тест()\n    " + moduleName + "." + method + "();\n    Справочники." + table +
        ".СоздатьЭлемент();\n    " + moduleName + ".НетМетода();\nКонецПроцедуры";
      const items = await page.evaluate(async text =>
        (await bslContext.rpc({action: "diagnostic", text, path: active.path})).items, text);
      assert.deepEqual([...new Set(items.filter(d => d.code.startsWith("Unresolved")).map(d => d.range.start.line))].sort(),
        selected ? [3] : [1, 2, 3]);
    }
    await verify(false);
    for (const selected of [true, false]) {
      await project.click({button: "right"});
      await page.locator("#wsMenu").getByText("Настроить контекст…").click();
      await page.locator("#wsFields input[type=checkbox]").setChecked(selected);
      await page.click("#wsApply");
      await page.waitForSelector("#wsDialog", {state: "hidden"});
      await verify(selected);
      if (selected) {
        await page.evaluate(text => {
          editor.setValue(text);
          editor.setPosition({lineNumber: 1, column: text.length + 1});
          editor.focus();
        }, moduleName + ".");
        await page.keyboard.press("Control+Space");
        await page.locator(".suggest-widget.visible .monaco-list-row").filter({hasText: method}).first().waitFor();
        await page.keyboard.press("Escape");
        await page.evaluate(() => editor.getModel().undo());
      }
    }
    console.log("Electron project menu, Ctrl+Space, native diagnostics and deselection OK");
  } finally {
    await app.evaluate(({BrowserWindow}) => BrowserWindow.getAllWindows().forEach(w => w.destroy())).catch(() => {});
    await app.close().catch(() => {});
  }
}

(async () => {
  const root = await mkdtemp(path.join(tmpdir(), "bt-context-"));
  try { await check(root); }
  finally {
    assert.equal(path.dirname(path.resolve(root)), path.resolve(tmpdir()));
    assert(path.basename(root).startsWith("bt-context-"));
    await rm(root, {recursive: true, force: true, maxRetries: 4});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
