// node tests/check_packages.mjs PACKAGES REPORT
// Installs the built packages like a user, opens them on a synthetic project and saves screenshots.
// PACKAGES holds one starter ZIP and one IDE ZIP with checksums. Linux needs DISPLAY and unzip, tests/check_linux.sh
// prepares a clean container. BT_SCREEN is the picture file of Xvfb (-fbdir) for screenshots in the XWD format.
// BT_SUDO=1 lets the script run the sandbox command that the starter prints. Set it only on a disposable machine.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import {
  copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, renameSync, symlinkSync, writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve, sep } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { findPython } from "../ide/packages/desktop/one-c/python.mjs";

const [packages, report] = process.argv.slice(2).map((path) => resolve(path));
const tests = dirname(fileURLToPath(import.meta.url));
const mac = process.platform === "darwin";
const win = process.platform === "win32";
// The native function also expands a short Windows name like RUNNER~1.
const base = (win ? realpathSync.native : realpathSync)(mkdtempSync(join(tmpdir(), "bt-packages-")));
const starterFolder = join(base, "Стартер");
const profile = join(base, "profile");
const project = join(base, "Проект");
// The PATH of a program opened from Finder, or of a plain Linux session.
const PATH = win ? `${process.env.SystemRoot}\\System32`
  : mac ? "/usr/bin:/bin:/usr/sbin:/sbin" : "/usr/local/bin:/usr/bin:/bin";
const env = { ...process.env, PATH, ZCODE_DATA_BASE_DIR: profile };
for (const name of ["ZCODE_1C_ROOT", "ONEC_PYTHON", "ONEC_NODE", "BT_TEST_PYTHON_DIRS", "CI"]) delete env[name];
if (mac) for (const name of ["LANG", "LC_ALL"]) delete env[name];
let python;
const own = new Set();
mkdirSync(report, { recursive: true });

const run = (file, args, options) => execFileSync(file, args, { encoding: "utf8", env, ...options });
const sudo = (...args) => run("sudo", args, { stdio: "inherit" });

function start(file, args = [], extra = {}) {
  const child = spawn(file, args, { env: { ...env, ...extra }, stdio: ["ignore", "pipe", "pipe"] });
  child.output = "";
  child.stdout.on("data", (data) => (child.output += data));
  child.stderr.on("data", (data) => (child.output += data));
  child.done = new Promise((ready) => child.once("exit", (code, signal) => ready(code ?? signal)));
  own.add(child);
  child.done.then(() => own.delete(child));
  return child;
}

async function until(what, check, seconds = 60) {
  const end = Date.now() + seconds * 1000;
  let error;
  while (Date.now() < end) {
    try {
      const value = await check();
      if (value) return value;
    } catch (problem) {
      error = problem;
    }
    await delay(300);
  }
  throw Error(`Timeout: ${what}. ${error?.message ?? ""}`);
}

const said = (child, text) => until(`output "${text}"`, () => child.output.includes(text), 30)
  .catch((error) => { throw Error(`${error.message}\n${child.output}`); });

async function stop(child) {
  child.kill();
  if (await Promise.race([child.done, delay(5000, "late", { ref: false })]) === "late") child.kill("SIGKILL");
}

// Text for Windows goes through the environment: a name with Cyrillic letters needs no quotes and no code page.
const powershell = (command, variables) => run(
  join(process.env.SystemRoot, "System32/WindowsPowerShell/v1.0/powershell.exe"),
  ["-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8;" + command],
  { env: { ...env, ...variables } });
const PROCESSES = 'Get-CimInstance Win32_Process | ForEach-Object { "$($_.ProcessId) $($_.CommandLine)" }';
const PICTURE = `Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$size = [Windows.Forms.SystemInformation]::VirtualScreen.Size
$picture = New-Object Drawing.Bitmap $size.Width, $size.Height
[Drawing.Graphics]::FromImage($picture).CopyFromScreen(0, 0, 0, 0, $size)
$picture.Save($env:BT_PICTURE)`;

function processes(text) {
  const list = win ? powershell(PROCESSES) : run("ps", ["-axww", "-o", "pid=,args="], { env: { ...env, LC_ALL: mac ? "en_US.UTF-8" : "C.UTF-8" } });
  return list.split("\n").filter((line) => line.includes(text)).map((line) => Number(line.trim().split(" ")[0]));
}

const SWIFT = `import CoreGraphics
for w in CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as! [[String: Any]] {
  let b = w["kCGWindowBounds"] as! [String: Any]
  if (w["kCGWindowLayer"] as? Int) == 0, (b["Height"] as! Double) > 300 { print(w["kCGWindowOwnerName"] ?? "") }
}`;
// Python and libX11 are already here for the programs. A separate tool could bring a library that they lack.
const X11 = `import ctypes as c
x = c.CDLL("libX11.so.6")
x.XOpenDisplay.restype = c.c_void_p
x.XDefaultRootWindow.restype = c.c_ulong
d = c.c_void_p(x.XOpenDisplay(None))
def visit(window):
    root, parent, items, count = c.c_ulong(), c.c_ulong(), c.POINTER(c.c_ulong)(), c.c_uint()
    x.XQueryTree(d, c.c_ulong(window), c.byref(root), c.byref(parent), c.byref(items), c.byref(count))
    for child in items[:count.value]:
        kind, size, data = c.c_ulong(), c.c_int(), c.c_void_p()
        left, right = c.c_ulong(), c.c_ulong()
        name = c.c_ulong(x.XInternAtom(d, b"_NET_WM_NAME", 0))
        x.XGetWindowProperty(d, c.c_ulong(child), name, c.c_long(0), c.c_long(99), 0, c.c_ulong(0), c.byref(kind),
                             c.byref(size), c.byref(left), c.byref(right), c.byref(data))
        state = (c.c_char * 256)()
        x.XGetWindowAttributes(d, c.c_ulong(child), state)
        # XWindowAttributes: height is the fourth number, map_state is at 92, 2 means visible.
        height, visible = c.c_int.from_buffer(state, 12).value, c.c_int.from_buffer(state, 92).value == 2
        if data.value and visible and height > 300:
            print(c.string_at(data.value).decode())
        visit(child)
visit(x.XDefaultRootWindow(d))`;
const USER32 = `import ctypes as c
u = c.windll.user32
@c.WINFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)
def visit(window, _):
    box, title = (c.c_long * 4)(), c.create_unicode_buffer(256)
    u.GetWindowRect(c.c_void_p(window), box)
    u.GetWindowTextW(c.c_void_p(window), title, 256)
    if u.IsWindowVisible(c.c_void_p(window)) and box[3] - box[1] > 300:
        print(title.value)
    return 1
u.EnumWindows(visit, None)`;
function windows(kind) {
  if (!mac) return run(python, ["-I", "-X", "utf8", "-c", win ? USER32 : X11]).includes("better tools");
  const script = join(base, "windows.swift");
  writeFileSync(script, SWIFT);
  return run("swift", [script]).split("\n").includes(kind === "ide" ? "Better Tools IDE" : "Better Tools Starter");
}
function screen(name) {
  if (mac) run("screencapture", ["-x", join(report, name)]);
  else if (win) powershell(PICTURE, { BT_PICTURE: join(report, name) });
  else if (process.env.BT_SCREEN) copyFileSync(process.env.BT_SCREEN, join(report, name.replace(".png", ".xwd")));
}

async function page(port) {
  const list = async () => (await (await fetch(`http://127.0.0.1:${port}/json`)).json())
    .find((p) => p.type === "page" && p.url.startsWith("http://127.0.0.1:"));
  const socket = new WebSocket((await until("IDE page", list)).webSocketDebuggerUrl);
  const replies = new Map();
  let id = 0;
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    replies.get(message.id)?.(message.result);
  };
  await new Promise((ready, fail) => { socket.onopen = ready; socket.onerror = fail; });
  const call = (method, params = {}) => new Promise((ready) => {
    replies.set(++id, ready);
    socket.send(JSON.stringify({ id, method, params }));
  });
  const evaluate = async (expression) => (await call("Runtime.evaluate", { expression, returnByValue: true })).result.value;
  return { call, evaluate, close: () => socket.close() };
}

// The starter works with packages itself, there is no Python in this PATH.
const manage = (...args) =>
  JSON.parse(run(starter, ["--cli", ...args], { env: { ...env, PATH: join(base, "empty"), BT_TEST_PYTHON_DIRS: "" } }));
const starter = join(starterFolder, mac ? "Better Tools Starter.app/Contents/MacOS/Better Tools Starter"
  : win ? "Better Tools Starter.exe" : "better-tools-starter");
function signature(path) {
  if (!mac) return;
  const contents = dirname(dirname(path));
  run("codesign", ["--verify", "--deep", "--strict", dirname(contents)]);
  const info = JSON.parse(run("plutil", ["-convert", "json", "-o", "-", join(contents, "Info.plist")]));
  assert.deepEqual(info.CFBundleLocalizations, ["ru", "en"]);
  assert.equal(info.CFBundleDevelopmentRegion, "en");
  for (const lang of info.CFBundleLocalizations) {
    assert.ok(existsSync(join(contents, "Resources", lang + ".lproj", "InfoPlist.strings")));
  }
}

function checkIdeFiles(exe) {
  const root = dirname(exe);
  const reader = join(root, mac ? "../Resources/app" : "resources/app", "one-c");
  assert.deepEqual(readdirSync(reader).filter(name => name.endsWith(".mjs")).sort(), ["mcp.mjs", "sourceGuard.mjs"]);
  assert.ok(!existsSync(join(reader, "vendor.py")));
  const tool = join(reader, "native", win ? "ibcmd-rs.exe" : "ibcmd-rs");
  const isolated = { PATH, HOME: base, USERPROFILE: base, APPDATA: base, LOCALAPPDATA: base, XDG_CONFIG_HOME: base };
  if (win) isolated.SystemRoot = env.SystemRoot;
  if (mac) {
    run("codesign", ["--verify", "--strict", tool]);
    assert.ok(!run("xattr", [tool]).includes("com.apple.quarantine"));
  }
  const version = run(tool, ["--version"], { env: isolated, cwd: base }).trim();
  assert.match(version, /^ibcmd-rs 0\.0\.15-alpha\b/);
  console.log("Installed", version);
  const vs = join(reader, "web/vendor/monaco-editor/min/vs");
  assert.deepEqual(readdirSync(join(vs, "language")).sort(), ["css", "html"]);
  assert.deepEqual(readdirSync(vs).filter(name => name.startsWith("nls.messages.")), ["nls.messages.ru.js"]);
  if (mac) {
    const resources = join(root, "../Frameworks/Electron Framework.framework/Resources");
    const locales = readdirSync(resources).filter(name => existsSync(join(resources, name, "locale.pak")));
    const expected = ["en", "en_GB", "ru"].flatMap(lang =>
      ["", "_FEMININE", "_MASCULINE", "_NEUTER"].map(suffix => lang + suffix + ".lproj"));
    assert.deepEqual(locales.sort(), expected.sort());
  } else {
    assert.deepEqual(readdirSync(join(root, "locales")).sort(), ["en-GB.pak", "en-US.pak", "ru.pak"]);
  }
  return reader;
}

async function openIde(exe) {
  const child = start(exe, ["--remote-debugging-port=9333"], { ZCODE_1C_ROOT: project });
  try {
    const ide = await page(9333);
    await until("metadata tree", () => ide.evaluate('document.querySelectorAll("#tree .row").length > 3'));
    // Without tabs of an earlier session the IDE opens nothing by itself.
    const lang = await ide.evaluate("document.documentElement.lang");
    assert.ok(["ru", "en"].includes(lang));
    const empty = lang === "ru" ? "Выберите объект в навигаторе" : "Select an object in the navigator";
    await until("empty start", () => ide.evaluate(`document.body.innerText.includes(${JSON.stringify(empty)})`));
    await ide.evaluate('void openReference("CommonModules/ОбщегоНазначения/Ext/Module.bsl")');
    await until("module editor", () => ide.evaluate('typeof active === "object" && !!active?.ready'));
    const documentName = "СчетНаОплатуПокупателю";
    const documentPath = `Documents/${documentName}.xml`;
    const labels = await until("document in navigator", () => ide.evaluate(`(() => {
      const group = rows.find(({ n }) => n.kind === "group" && n.type === "Document")?.n;
      const object = group?.children.find(n => n.kind === "Document" && n.path === ${JSON.stringify(documentPath)});
      if (!object) return;
      // Locate opens the group and scrolls the virtual tree to the document.
      locate(object);
      const label = node => {
        const index = rows.findIndex(({ n }) => n === node);
        return tree.querySelector('.row[data-i="' + index + '"] > .label')?.textContent;
      };
      const category = label(group), name = label(object);
      if (category && name) return { category, name };
    })()`));
    assert.deepEqual(labels, { category: lang === "ru" ? "Документы" : "Documents", name: documentName });
    await delay(1500);
    const { data } = await ide.call("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(report, "ide.png"), Buffer.from(data, "base64"));
    ide.close();
  } catch (error) {
    throw Error(`${error.message}\n${child.output}`);
  } finally {
    await stop(child);
  }
  await until("reader stopped", () => !processes(`--electron-bsl ${project}`).length, 20);
}

async function main() {
  mkdirSync(starterFolder);
  const files = readdirSync(packages);
  const zip = files.find((name) => /^better-tools-starter-.*\.zip$/.test(name));
  assert(zip, "No starter package");
  if (mac) run("ditto", ["-x", "-k", join(packages, zip), starterFolder]);
  else if (win) run("tar", ["-xf", join(packages, zip)], { cwd: starterFolder });
  else run("unzip", ["-q", join(packages, zip), "-d", starterFolder]);
  signature(starter);
  assert.deepEqual(readdirSync(starterFolder, { recursive: true }).filter((name) => /\.pyw?$/.test(name)), []);

  // Even on a build machine the installer sees only curl. Linux runs in a clean container.
  const bin = join(base, "bin");
  mkdirSync(bin);
  if (!win) symlinkSync("/usr/bin/curl", join(bin, "curl"));
  // Keep the same isolation through the offer, installation and second lookup.
  const clean = { ...env, PATH: bin, BT_TEST_PYTHON_DIRS: "" };
  const setup = (...args) => JSON.parse(run(starter, ["--cli", ...args, base], { env: clean }));
  const offer = setup("python");
  assert.equal(offer.state, "error");
  assert.ok(offer.install.size > 0);
  const installed = setup("pythonInstall");
  assert.equal(installed.state, "installed");
  assert.equal(installed.status, offer.install.version);
  assert.deepEqual(setup("python"), installed);
  python = installed.note;
  assert.ok(python.startsWith(join(profile, "one-c/tools/python") + sep), python);
  console.log("Installed profile Python", python);
  console.log(run(python, ["-I", "-c", "import ctypes, sqlite3, ssl, tkinter; print('Tcl', tkinter.Tcl().eval('info patchlevel'))"]));
  if (mac) {
    run("codesign", ["--verify", "--strict", realpathSync(python)]);
    assert.doesNotMatch(run("xattr", [realpathSync(python)]), /com.apple.quarantine/);
    // The IDE extends its argument's PATH. Give the CLI an untouched, curl-only PATH.
    const short = { ...env, PATH: bin };
    let expected = findPython({ ...short });
    if (expected === python) {
      // No Homebrew or python.org here. Model an extra folder using the real interpreter.
      short.BT_TEST_PYTHON_DIRS = join(base, "Homebrew", "bin");
      mkdirSync(short.BT_TEST_PYTHON_DIRS, { recursive: true });
      expected = join(short.BT_TEST_PYTHON_DIRS, "python3");
      symlinkSync(python, expected);
    }
    const found = JSON.parse(run(starter, ["--cli", "python", base], { env: short }));
    assert.equal(found.state, "installed");
    assert.equal(found.note, expected);
    console.log("CLI found Python outside the short PATH", found.note);
    // Finder also finds Homebrew outside PATH. Exercise the downloaded interpreter in the real IDE.
    env.ONEC_PYTHON = python;
  } else {
    assert.equal(findPython(env), python);
  }

  // The clean Linux images have no Playwright. Exercise the native packages with
  // the interpreter installed by the starter, in their own disposable profile.
  if (process.env.BT_NATIVE_PACKAGES) {
    run(python, ["-B", join(tests, "check_native_ide.py"), process.env.BT_NATIVE_PACKAGES], {
      env: { ...env, ONEC_PYTHON: python }, stdio: "inherit", timeout: 210000,
    });
  }

  // Without an IDE the starter opens its settings by itself. The line about Python comes a little later.
  const before = manage("analyzer");
  assert.equal(before.state, "missing");
  assert.ok(before.size > 0);
  assert.equal(existsSync(join(profile, "one-c", "launcher.json")), false);
  const area = join(base, "Область");
  mkdirSync(area);
  const versions = start(starter, [area]);
  await until("starter window", () => windows("starter"));
  await delay(5000);
  screen("versions.png");
  await stop(versions);

  const { version, digest } = manage("catalog", packages).find((item) => item.kind === "ide");
  const exe = manage("install", packages, "ide", version, digest).ide[version];
  signature(exe);
  const fresh = join(base, "Новая область");
  const settings = manage("create", fresh, "--hash-threads", "4");
  assert.equal(manage("config", fresh).mcpServers["better-tools"].command, "node");
  assert.deepEqual(manage("settings", fresh, "--disable"), { ...settings, enabled: false });
  assert.deepEqual(manage("analyzer", fresh), before);
  assert.equal(manage("proxy").mode, "system");
  console.log(`Installed IDE ${version}. It will work with ${run(python, ["--version"]).trim()} (${python})`);

  const native = join(checkIdeFiles(exe), `native/bt_reader.${win ? "pyd" : "so"}`);
  const load = "import sys,importlib.util as u; s=u.spec_from_file_location('bt_reader',sys.argv[1]);" +
    "m=u.module_from_spec(s); s.loader.exec_module(m); print('Rust reader', m.API_VERSION)";
  console.log(run(python, ["-I", "-c", load, native]).trim());
  // The dump itself needs no browser, only its module imports Playwright.
  run(python, ["-c", "import sys; from pathlib import Path; from unittest.mock import MagicMock;" +
    "sys.path.insert(0, sys.argv[1]); sys.modules['check_metadata_scenarios'] = MagicMock();" +
    "from clean_dump import dump; dump(Path(sys.argv[2]))", tests, project]);

  if (!mac && !win) {
    // The search for Python comes first here, the sandbox is checked below.
    const empty = { PATH: join(base, "empty"), ZCODE_DATA_BASE_DIR: join(base, "empty-profile") };
    const direct = start(exe, ["--no-sandbox"], { ...empty, ZCODE_1C_ROOT: project });
    await said(direct, "Python 3.11");
    await stop(direct);
    const list = start(starter, [], empty);
    await until("starter window without Python", () => windows("starter"));
    await stop(list);
    console.log("The IDE explains that Python is missing, the starter opens without Python");
    const setting = "/proc/sys/kernel/apparmor_restrict_unprivileged_userns";
    if (existsSync(setting) && readFileSync(setting, "utf8").trim() === "1") {
      const child = start(starter, [project]);
      await said(child, "sudo chown root:root");
      console.log("Refused without the sandbox:", child.output.trim());
      await stop(child);
      assert(process.env.BT_SUDO, "The sandbox needs a permission");
      const helper = join(dirname(exe), "chrome-sandbox");
      sudo("chown", "root:root", helper);
      sudo("chmod", "4755", helper);
    }
    // The sandbox is allowed now, but another failure must still be seen.
    const library = join(dirname(exe), "libffmpeg.so");
    renameSync(library, library + ".moved");
    const child = start(starter, [project]);
    await said(child, "libffmpeg.so");
    console.log("Refused without a library:", child.output.trim());
    assert(!child.output.includes("sudo"), child.output);
    await stop(child);
    renameSync(library + ".moved", library);
  }

  await openIde(exe);
  if (mac) {
    run(process.execPath, [join(tests, "check_language_menu.cjs"), exe], {
      env: { ...process.env, NODE_PATH: join(tests, "../ide/node_modules") },
      stdio: "inherit",
    });
  }
  signature(exe);
  console.log("The IDE showed the tree and the module");

  const window = start(starter);
  await until("starter window", () => windows("starter"));
  await delay(5000);
  screen("starter.png");
  assert(own.has(window), `The starter has stopped\n${window.output}`);
  await stop(window);
  console.log("The starter showed its window");

  const begin = Date.now();
  const launcher = start(starter, [project]);
  assert.equal(await launcher.done, 0, launcher.output);
  const seconds = (Date.now() - begin) / 1000;
  // Half a minute is the limit of the starter. A longer wait means that it has not noticed the open page.
  assert(seconds < 25, `The starter waited ${seconds} s`);
  console.log(`The starter closed after ${seconds} s`);
  // In Windows the folder also cannot be removed while the reader or the watcher works in it.
  const program = win ? dirname(exe) : exe;
  let pids = [];
  try {
    pids = await until("IDE process", () => {
      const found = processes(program);
      return found.length && found;
    });
    await until("IDE window", () => windows("ide"));
    await until("reader", () => processes(`--electron-bsl ${project}`).length);
    if (win) await until("source watcher", () => processes("bt_source_watch.exe").length);
    await delay(6000);
    screen("ide-from-starter.png");
    if (!mac) assert.throws(() => manage("remove", version), /Закройте|Close the running IDE/);
  } finally {
    for (const pid of pids) try { process.kill(pid); } catch { /* A child has already stopped with its parent. */ }
  }
  await until("IDE stopped", () => !processes(program).length, 20);
  console.log("The starter opened the IDE");

  // Finder leaves such a file in a folder that the user has opened.
  if (mac) writeFileSync(join(dirname(exe), ".DS_Store"), "");
  assert.deepEqual(manage("remove", version).ide, {});
  assert(!existsSync(exe));
  console.log("The IDE is removed");
}

try {
  await main();
} catch (error) {
  console.error(error);
  try { screen("failure.png"); } catch { /* The error above matters more. */ }
  process.exitCode = 1;
} finally {
  for (const child of own) await stop(child);
}
// Open pipes of detached children must not keep the check alive.
process.exit();
