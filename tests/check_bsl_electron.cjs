// Real desktop and OS process tree, isolated from running workspaces.
const { _electron } = require("../ZCode/node_modules/playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const execFile = require("node:util").promisify(require("node:child_process").execFile);

async function processes() {
  const result = await execFile("powershell.exe", ["-NoProfile", "-Command",
    `$rows = Get-CimInstance Win32_Process -Filter "Name='better tools.exe' OR Name='bsl-analyzer-app.exe'" |
      ForEach-Object {
        $worker = $_.CommandLine -like '*better-tools-bsl.node*'
        [pscustomobject]@{id=$_.ProcessId; parent=$_.ParentProcessId; session=$_.SessionId;
          image=$_.ExecutablePath; standalone=$_.Name -eq 'bsl-analyzer-app.exe';
          loaded=$worker -and ((Get-Process -Id $_.ProcessId).Modules.ModuleName -contains 'better-tools-bsl.node')}
      }
    ConvertTo-Json -Compress -InputObject @($rows)`],
    { windowsHide: true });
  return JSON.parse(result.stdout);
}

async function checkExecutable() {
  const prepare = () =>
    require("node:child_process").execFileSync("py", ["-I", "-X", "utf8", "packaging/desktop.py"], {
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

async function check(tmp) {
  const roots = ["Первый", "Второй"].map(name => path.join(tmp, name));
  for (const root of roots) {
    for (const file of ["Configuration.xml", "Documents/СчетНаОплатуПокупателю.xml",
      "Documents/СчетНаОплатуПокупателю/Ext/ObjectModule.bsl"]) {
      const target = path.join(root, file);
      await fs.mkdir(path.dirname(target), {recursive: true});
      await fs.copyFile(path.join(process.argv[2] || "E:/ForZCode/cf", file), target);
    }
  }
  const executablePath = await checkExecutable();
  const app = await _electron.launch({
    executablePath,
    args: [path.resolve("ZCode/packages/desktop")],
    cwd: path.resolve("ZCode"),
    env: {...process.env, ONEC_NO_LSP: "", ONEC_BSL_ANALYZER: path.join(tmp, "absent.exe"),
      ZCODE_1C_ROOT: roots[0],
      ZCODE_DESKTOP_USER_DATA_DIR: path.join(tmp,"userdata"),
      ZCODE_DESKTOP_APPLICATION_NAME: "BSL children " + process.pid,
      ZCODE_DISABLE_FIXED_REMOTE_DEBUGGING_PORT: "1", ZCODE_DATA_BASE_DIR: path.join(tmp,"profile")},
  });
  let children;
  try {
    const page = app.windows()[0] || await app.firstWindow();
    page.setDefaultTimeout(30000);
    await page.waitForSelector('#bslStatus[data-state="ready"]');
    assert.match(await page.innerText("#bslStatus"), /Rust/);
    await page.click("#addProject");
    await page.fill("#wsPath", roots[1]);
    await page.click("#wsApply");
    await page.waitForSelector("#wsDialog", {state:"hidden"});
    assert.equal(await page.evaluate(() => bslContext.ensureStarted(projects.nodes[1].cfg.path)), "ready");
    const pid = await app.evaluate(() => process.pid);
    const running = await processes();
    const main = running.find(row => row.id === pid);
    assert(main);
    const direct = running.filter(row => row.parent === pid);
    assert(!direct.some(row => row.standalone), "Unexpected standalone analyzer");
    const workers = direct.filter(row => row.loaded);
    for (const worker of workers) {
      assert.equal(worker.image, main.image);
      assert.equal(worker.session, main.session);
    }
    children = workers.map(row => row.id);
    assert.equal(children.length, 2);
    console.log("better tools",pid,"direct BSL children",children);
    const reports = await page.evaluate(async () => Promise.all(projects.nodes.map(async (node,index) => {
      const path = node.project.prefix + "Documents/СчетНаОплатуПокупателю/Ext/ObjectModule.bsl";
      const text = "// тест\n".repeat(12000) + (index ? "// OK" : "Процедура Тест()\n А = ;\nКонецПроцедуры");
      const reply = await bslContext.rpc({action:"diagnostic",path,text});
      return reply.items?.some(item=>item.code==="ParseError");
    })));
    assert.deepEqual(reports, [true,false]);
    const labels = await page.evaluate(async () => {
      const path = projects.nodes[1].project.prefix + "Documents/СчетНаОплатуПокупателю/Ext/ObjectModule.bsl";
      const text = "Процедура Тест()\n    Зап = Новый Запрос;\n    Зап.Устан";
      const reply = await bslContext.rpc({action:"completion", path, text, line:2, character:13});
      return (reply.result?.items || reply.result || []).map(item => item.label);
    });
    assert(labels.some(label => label.includes("УстановитьПараметр")));
    const closed = page.waitForEvent("close", {timeout:5000});
    await app.evaluate(({BrowserWindow}) => BrowserWindow.getAllWindows().find(w=>w.webContents.getURL().startsWith("http://127.0.0.1:")).close());
    await closed;
  } finally {
    await app.close().catch(()=>{});
  }
  assert(!(await processes()).some(({id})=>children.includes(id)));
  console.log("Two large drafts, completion, isolation and cleanup OK");
}

(async () => {
  const base = await fs.mkdtemp(path.join(os.tmpdir(),"bt-bsl-owner-"));
  try { await check(base); }
  finally {
    if (path.dirname(base) === os.tmpdir() && path.basename(base).startsWith("bt-bsl-owner-"))
      await fs.rm(base,{recursive:true,force:true,maxRetries:6});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
