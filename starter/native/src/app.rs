use crate::{
    analyzer,
    apps::{self, Source},
    areas,
    catalog::{self, directory, Catalog},
    download, ibcmd, proxy, python, theme,
};
use anyhow::{bail, ensure, Context, Error, Result};
use serde_json::{json, Value};
use std::{
    cmp::Reverse,
    path::{Path, PathBuf},
    process::Command,
    time::{SystemTime, UNIX_EPOCH},
};

use std::time::Duration;

fn text(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
pub fn parse(s: &str) -> Option<[u32; 3]> {
    let mut parts = s.split('.');
    let mut numbers = [0; 3];
    for n in &mut numbers {
        let p = parts.next()?;
        if p.len() > 9
            || p.is_empty()
            || !p.bytes().all(|b| b.is_ascii_digit())
            || (p.len() > 1 && p.starts_with('0'))
        {
            return None;
        }
        *n = p.parse().ok()?;
    }
    parts.next().is_none().then_some(numbers)
}
/// The files of an IDE that lie next to its program.
fn resources(exe: &Path) -> Option<PathBuf> {
    let folder = if cfg!(target_os = "macos") {
        "../Resources/app/one-c"
    } else {
        "resources/app/one-c"
    };
    Some(exe.parent()?.join(folder))
}
/// The MCP tools of an IDE by sections. None for an older IDE and for a broken file.
fn catalogue(exe: &Path) -> Option<Value> {
    let data = std::fs::read(resources(exe)?.join("mcp_tools.json")).ok()?;
    let found: Value = serde_json::from_slice(&data).ok()?;
    let named = |v: &Value| v["title"].is_string();
    let whole = found["sections"].as_array()?.iter().all(|section| {
        named(section)
            && section["tools"].as_array().is_some_and(|tools| {
                tools
                    .iter()
                    .all(|tool| named(tool) && tool["name"].is_string())
            })
    });
    whole.then_some(found)
}
/// The checkboxes of the tools that the person has switched in the dialog.
fn switched(choice: &Value) -> Vec<(String, bool)> {
    let pairs = choice.as_object().into_iter().flatten();
    pairs
        .filter_map(|(name, on)| Some((name.clone(), on.as_bool()?)))
        .collect()
}
fn choose<'a>(preferred: &str, versions: &[&'a str]) -> Option<&'a str> {
    if let Some(want) = parse(preferred) {
        if let Some(v) = versions.iter().rev().find(|v| parse(v) >= Some(want)) {
            return Some(*v);
        }
    }
    versions.first().copied()
}

/// packaging/ide.mjs prints this line when the window is ready.
const STARTED: &str = "Better Tools IDE: started";

/// Use separate file offsets: reading a cloned handle could move the writer's cursor.
/// A pipe would break when the starter closes. Bound the diagnostic even on a noisy launch.
fn spawn_ide(command: &mut Command, home: &Path) -> Result<(std::process::Child, std::fs::File)> {
    let log = tempfile::NamedTempFile::new_in(home)?;
    let reader = log.reopen()?;
    let writer = log.reopen()?;
    // Unlink before the user can close the starter during the wait.
    log.close()?;
    Ok((command.stderr(writer).spawn()?, reader))
}

const LAUNCH_LIMIT: Duration = Duration::from_secs(30);

/// False means that an older or stalled IDE is still alive without a ready message.
fn wait_ide(
    child: &mut std::process::Child,
    mut reader: std::fs::File,
    helper: &Path,
    limit: Duration,
) -> Result<bool> {
    use std::io::Read;
    let begin = std::time::Instant::now();
    let mut tail = String::new();
    loop {
        let status = child.try_wait()?;
        loop {
            if begin.elapsed() >= limit {
                if status.is_none() {
                    return Ok(false);
                }
                break;
            }
            let mut bytes = Vec::new();
            if reader.by_ref().take(65536).read_to_end(&mut bytes)? == 0 {
                break;
            }
            tail.push_str(&String::from_utf8_lossy(&bytes));
            if status.is_none() && tail.contains(STARTED) {
                return Ok(true);
            }
            if tail.len() > 131072 {
                let split = tail.ceil_char_boundary(tail.len() - 65536);
                tail.drain(..split);
            }
        }
        if let Some(status) = status {
            // The second instance exits successfully after focusing an existing window.
            if status.success() {
                return Ok(true);
            }
            return Err(failure(&tail, &status.to_string(), helper).into());
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// The IDE has stopped at its start. A terminal gets the whole text, the window shows its parts separately.
#[derive(Debug)]
struct Stopped {
    reason: String,
    /// What the user should run in a terminal, or nothing.
    command: String,
    /// The last output of the IDE.
    details: String,
}

impl std::fmt::Display for Stopped {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        let text = format!("{}\n{}", self.reason, self.command);
        let text = format!("{}\n\n{}", text.trim_end(), self.details);
        f.write_str(text.trim_end())
    }
}

impl std::error::Error for Stopped {}

/// The answer to the window about a failed command.
pub fn refusal(e: &Error) -> Value {
    if let Some(Stopped {
        reason,
        command,
        details,
    }) = e.downcast_ref()
    {
        return json!({"error":reason,"command":command,"details":details});
    }
    json!({"error":format!("{e:#}"),"cancelled":e.is::<download::Cancelled>()})
}

/// Without a file manager the program of the system stops with an error, which only a terminal would show.
fn show_folder(folder: &Path) -> Result<()> {
    let open = if cfg!(windows) {
        "explorer.exe"
    } else if cfg!(target_os = "macos") {
        "open"
    } else {
        "xdg-open"
    };
    open_folder(open, &directory(folder)?)
}

fn open_folder(program: &str, folder: &Path) -> Result<()> {
    let failed = || tr!("Не удалось открыть папку \"{path}\"", { path: folder.display() });
    #[allow(unused_mut, unused_variables)]
    let mut child = Command::new(program)
        .arg(folder)
        .spawn()
        .with_context(|| tr!("{reason}. Программа {program} не запускается", { reason: failed(), program: program }))?;
    // Explorer returns an error even after a success. A file manager may also work until its window closes.
    #[cfg(not(windows))]
    if let Some(status) = python::wait(&mut child, Duration::from_secs(3), || false)? {
        ensure!(
            status.success(),
            tr!("{reason}. Проверьте, установлен ли файловый менеджер.", { reason: failed() })
        );
    }
    Ok(())
}

fn failure(errors: &str, status: &str, helper: &Path) -> Stopped {
    let lines: Vec<_> = errors.lines().filter(|s| !s.trim().is_empty()).collect();
    let details = lines[lines.len().saturating_sub(8)..].join("\n");
    let (reason, command) =
        if errors.contains("No usable sandbox") || errors.contains("SUID sandbox") {
            let file = helper.to_string_lossy().replace('\'', r"'\''");
            (
                tr!("Система не разрешает IDE включить изоляцию окон (sandbox). Выполните в терминале и запустите IDE снова:")
                    .into(),
                format!("sudo chown root:root '{file}' && sudo chmod 4755 '{file}'"),
            )
        } else {
            let reason = tr!("IDE завершила работу при запуске ({status}).", { status: status });
            (reason, String::new())
        };
    Stopped {
        reason,
        command,
        details,
    }
}

pub struct App {
    cat: Catalog,
    apps: Value,
    /// Only a starter built for distribution can update itself.
    release: Option<&'static str>,
    source: String,
    releases: Vec<Value>,
    /// The first content of the window when the starter was opened with a path.
    pub first: Value,
    pub exit: bool,
    pub window: Option<std::fs::File>,
    clipboard: Option<arboard::Clipboard>,
    /// The proxy password when the system has no protected storage for it.
    password: String,
}
impl App {
    pub fn new(home: PathBuf) -> Result<Self> {
        Ok(Self {
            apps: apps::list(&home)?,
            cat: Catalog::load(home)?,
            release: option_env!("BT_VERSION"),
            source: String::new(),
            releases: vec![],
            first: Value::Null,
            exit: false,
            window: None,
            clipboard: None,
            password: String::new(),
        })
    }
    pub fn update(&self) -> Option<&str> {
        if parse(text(&self.apps["update"])) > parse(self.release?) {
            self.apps["starterPath"].as_str()
        } else {
            None
        }
    }
    fn offers(&self, package: &Value) -> bool {
        package["kind"] == "ide"
            || self.release.is_some_and(|version| {
                let installed = parse(text(&self.apps["update"]));
                parse(text(&package["version"])) > parse(version).max(installed)
            })
    }
    fn copy(&mut self, text: String) -> Result<Value> {
        let mut clipboard = arboard::Clipboard::new()?;
        clipboard.set_text(text)?;
        // In Linux the text is available while its owner exists.
        self.clipboard = Some(clipboard);
        Ok(json!({}))
    }
    fn versions(&self) -> Vec<&str> {
        let mut vs: Vec<_> = self.apps["ide"]
            .as_object()
            .unwrap()
            .keys()
            .map(String::as_str)
            .collect();
        vs.sort_by_key(|v| Reverse(parse(v)));
        vs
    }
    fn info(&self) -> Value {
        let versions = self.versions();
        let mut resolved = json!({});
        let mut paths = json!({});
        let mut tools = json!({});
        for v in &versions {
            let exe = Path::new(text(&self.apps["ide"][*v]));
            paths[*v] = json!(exe.parent());
            if let Some(found) = catalogue(exe) {
                tools[*v] = found;
            }
        }
        for row in &self.cat.entries {
            let pref = text(&row["ideVersion"]);
            if !pref.is_empty() {
                resolved[pref] = json!(choose(pref, &versions));
            }
        }
        let update = self.update().map(|_| &self.apps["update"]);
        json!({"packaged":true,"starterVersion":self.release.unwrap_or(env!("CARGO_PKG_VERSION")),
            "directory":self.apps["directory"],
            "source":self.source,"versions":versions,"resolved":resolved,"paths":paths,"mcpTools":tools,
            "releases":self.releases,"update":update})
    }
    fn list(&self, selected: Option<&Path>) -> Value {
        json!({"entries":self.cat.entries,"selected":selected,"info":self.info(),
            "theme":theme::name(theme::load(&self.cat.home)),
            "parent":dirs::document_dir().or_else(dirs::home_dir),"separator":std::path::MAIN_SEPARATOR})
    }
    fn ide(&self, row: &Value) -> Option<PathBuf> {
        let v = choose(text(&row["ideVersion"]), &self.versions())?;
        Some(PathBuf::from(self.apps["ide"][v].as_str()?))
    }
    /// The working folder of the newest IDE. Without the IDE the folder that holds it by default.
    pub fn python_folder(&self) -> Result<PathBuf> {
        match self.ide(&Value::Null) {
            Some(exe) => Ok(exe.parent().context(tr!("Не найден каталог IDE"))?.into()),
            None => Ok(self.cat.home.clone()),
        }
    }
    /// The adapter for MCP clients is in the IDE that opens this workspace.
    pub fn config(&mut self, root: &Path) -> Result<Value> {
        self.apps = apps::list(&self.cat.home)?;
        let row = self.cat.index(root).map(|i| self.cat.entries[i].clone());
        let exe = self.ide(&row.unwrap_or_default());
        let exe = exe.context(tr!("Сначала установите IDE."))?;
        let script = resources(&exe)
            .context(tr!("Не найден каталог IDE"))?
            .join("mcp.mjs");
        areas::config(&self.cat.home, root, &dunce::canonicalize(script)?)
    }
    pub fn launch(&mut self, p: &Path) -> Result<Value> {
        let root = directory(p)?;
        self.apps = apps::list(&self.cat.home)?;
        let mut next = self.cat.entries.clone();
        let mut item = if let Some(i) = self.cat.index(&root) {
            next.remove(i)
        } else {
            catalog::entry(&root, "")
        };
        let Some(exe) = self.ide(&item) else {
            self.cat.add(&root, "")?;
            let mut result = self.list(Some(&root));
            result["manage"] = json!(true);
            return Ok(result);
        };
        let dir = exe.parent().context(tr!("Не найден каталог IDE"))?;
        let id = catalog::hash(&root);
        let mut command = Command::new(&exe);
        command.current_dir(dir).env("ZCODE_1C_ROOT", &root).env(
            "ZCODE_DESKTOP_USER_DATA_DIR",
            self.cat.home.join("windows").join(&id[..24]),
        );
        // The IDE needs Python. Say that it is missing before the IDE starts.
        let found = python::find(&self.cat.home, dir)?;
        python::select(&mut command, found.line);
        if found.direct {
            #[cfg(windows)]
            {
                let file = dir.join(apps::resources("ide")).join("package.json");
                let package = std::fs::read(file).ok().and_then(|data| apps::read(&data));
                ensure!(
                    package.is_some_and(|p| p["profilePython"] == true),
                    tr!("Обновите IDE и выберите новую версию для этой рабочей области. Старая версия требует команду py.")
                );
            }
            #[cfg(not(windows))]
            command.env("ONEC_PYTHON", found.path);
        }
        let (mut child, reader) = spawn_ide(&mut command, &self.cat.home)?;
        item["lastUsed"] = json!(SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis() as u64);
        next.insert(0, item);
        self.cat.save(next, || Ok(()))?;
        self.wait_for_window(&root, || {
            wait_ide(&mut child, reader, &dir.join("chrome-sandbox"), LAUNCH_LIMIT)
        })
    }
    fn wait_for_window(&mut self, root: &Path, wait: impl FnOnce() -> Result<bool>) -> Result<Value> {
        // Another shortcut may open a starter while this IDE is silent.
        let had_window = self.window.take().is_some();
        let ready = wait();
        if had_window {
            self.exit = true;
            self.window = crate::try_lock(&self.cat.home, crate::WINDOW)?;
            if self.window.is_none() {
                // The other starter owns the inbox and the catalog now.
                return Ok(json!({}));
            }
            self.cat = Catalog::load(self.cat.home.clone())?;
            self.apps = apps::list(&self.cat.home)?;
            self.exit = false;
        }
        if ready? {
            self.exit = true;
            return Ok(json!({}));
        }
        let mut reply = self.list(Some(root));
        reply["unconfirmed"] = json!(root);
        Ok(reply)
    }
    /// For the window: without Python it offers to install it and to launch the IDE after that.
    pub fn open(&mut self, p: &Path) -> Result<Value> {
        let result = self.launch(p);
        if let Err(e) = &result {
            let offer = python::problem(e);
            if !offer["install"].is_null() {
                let root = directory(p)?;
                self.cat.add(&root, "")?;
                let mut result = self.list(Some(&root));
                result["offer"] = offer;
                return Ok(result);
            }
        }
        result
    }
    pub fn run(&mut self, action: &str, d: &Value, report: &dyn Fn(Value)) -> Result<Value> {
        let path = Path::new(text(&d["path"]));
        let version = text(&d["ideVersion"]);
        let name = text(&d["name"]).trim();
        if matches!(action, "settings" | "create") {
            ensure!(
                !name.is_empty() && name.chars().count() <= 120,
                tr!("Введите название до 120 символов.")
            );
            ensure!(
                version.is_empty() || parse(version).is_some(),
                tr!("Некорректная версия IDE.")
            );
        }
        match action {
            "list" => {
                return Ok(match self.first.take() {
                    Value::Null => self.list(None),
                    first => first,
                });
            }
            "manager" => {
                self.apps = apps::list(&self.cat.home)?;
                return Ok(json!({"info":self.info(),"manage":true}));
            }
            "directory" => {
                self.apps = apps::directory(&self.cat.home, Path::new(text(&d["picked"])))?
            }
            "local" | "online" => {
                let source = if action == "online" {
                    ""
                } else {
                    text(&d["picked"])
                };
                self.releases.clear();
                self.source.clear();
                let place = Source::new(&self.cat.home, source, &self.password)?;
                let feed = apps::catalog(place, report)?;
                self.releases = feed
                    .as_array()
                    .context(tr!("Некорректный каталог"))?
                    .iter()
                    .filter(|r| r["kind"] == "ide" || self.release.is_some())
                    .cloned()
                    .collect();
                self.releases
                    .sort_by_key(|r| Reverse(parse(text(&r["version"]))));
                self.source = source.into();
                return Ok(json!({"info":self.info(),"refreshed":true}));
            }
            "install" => {
                let r = self
                    .releases
                    .iter()
                    .find(|r| r["kind"] == d["kind"] && r["version"] == d["version"])
                    .filter(|r| self.offers(r))
                    .context(tr!("Обновите список версий."))?;
                let [kind, version, digest] =
                    ["kind", "version", "digest"].map(|key| text(&r[key]));
                let source = Source::new(&self.cat.home, &self.source, &self.password)?;
                self.apps =
                    apps::install(&self.cat.home, &source, &[kind, version, digest], report)?;
            }
            "ideFolder" | "useVersion" => {
                let version = text(&d["version"]);
                let exe = self.apps["ide"][version]
                    .as_str()
                    .context(tr!("IDE не установлена."))?;
                if action == "ideFolder" {
                    show_folder(Path::new(exe).parent().context(tr!("Нет папки IDE"))?)?;
                    return Ok(json!({}));
                }
                let index = self.cat.index(path).context(tr!("Выберите рабочую область."))?;
                let mut next = self.cat.entries.clone();
                next[index]["ideVersion"] = json!(version);
                self.cat.save(next, || Ok(()))?;
                return Ok(self.list(Some(path)));
            }
            "ibcmdInstall" => {
                let root = self.cat.index(path).map(|_| path).filter(|p| p.is_dir());
                let status = ibcmd::install(&self.cat.home, root, &self.password, report)?;
                return Ok(json!({"ibcmdRs":status}));
            }
            "analyzer" | "analyzerInstall" => {
                // The disk of a workspace can be absent, and the analyzer does not need it.
                let root = self.cat.index(path).map(|_| path).filter(|p| p.is_dir());
                let status = if action == "analyzer" {
                    analyzer::status(&self.cat.home, root)?
                } else {
                    analyzer::install(&self.cat.home, root, &self.password, report)?
                };
                return Ok(json!({"analyzer":status, "ibcmdRs":ibcmd::status(&self.cat.home)}));
            }
            "uninstall" => self.apps = apps::remove(&self.cat.home, text(&d["version"]))?,
            "restart" => {
                let exe = self.update().context(tr!("Нет обновления"))?;
                let child = Command::new(exe)
                    .arg("--after-update")
                    .env_remove("ZCODE_1C_ROOT")
                    .spawn()?;
                drop(child);
                self.exit = true;
                return Ok(json!({}));
            }
            "pythonInstall" => {
                let folder = match self.cat.index(path).and_then(|i| self.ide(&self.cat.entries[i])) {
                    Some(exe) => exe.parent().context(tr!("Не найден каталог IDE"))?.to_owned(),
                    None => self.python_folder()?,
                };
                crate::setup::run(&self.cat.home, &self.password, &folder, report)?;
                return Ok(json!({"python":python::status(&self.cat.home, &folder)}));
            }
            "proxy" => return Ok(json!({"proxy":proxy::show(&self.cat.home, &self.password)})),
            "proxySave" => {
                let proxy = proxy::save(&self.cat.home, d, &self.password)?;
                if proxy["session"] != true {
                    self.password.clear();
                } else if !text(&d["password"]).is_empty() {
                    self.password = text(&d["password"]).into();
                }
                return Ok(json!({"proxy":proxy}));
            }
            "proxyTest" => {
                let proxy = proxy::test(&self.cat.home, d, &self.password)?;
                return Ok(json!({"proxy":proxy}));
            }
            "copyCommand" => return self.copy(text(&d["command"]).into()),
            "choose" => return Ok(json!({"parent":d["picked"]})),
            "add" => {
                let dir = directory(Path::new(text(&d["picked"])))?;
                self.cat.add(&dir, "")?;
                return Ok(self.list(Some(&dir)));
            }
            "create" => {
                ensure!(
                    Path::new(name).file_name().is_some_and(|s| s == name)
                        && !name
                            .chars()
                            .any(|c| c.is_control() || "<>:\"/\\|?*".contains(c))
                        && !name.ends_with('.'),
                    tr!("Укажите допустимое имя новой папки.")
                );
                let mut folders = areas::NewFolders::default();
                let parent = folders.parent(Path::new(text(&d["parent"]).trim()))?;
                let dir = parent.join(name);
                // `directory` would give the IDE such a path with the prefix `\\?\` and so another key.
                ensure!(
                    dunce::simplified(&parent.canonicalize()?.join(name)) == dir,
                    tr!("Имя зарезервировано в Windows, или путь к папке длиннее 256 знаков. Измените название или место.")
                );
                let mut args = vec!["--hash-threads", text(&d["hashThreads"])];
                if !text(&d["port"]).is_empty() {
                    args.extend(["--port", text(&d["port"])]);
                }
                if d["enabled"] == false {
                    args.push("--disable");
                }
                let mut options = areas::Options::parse(&args)?;
                options.designer_password_in_args = d["designerPasswordInArgs"].as_bool();
                options.debug_start = d["mcpPermissions"]["debugStart"].as_bool();
                options.terminate_sessions = d["mcpPermissions"]["terminateSessions"].as_bool();
                options.tools = switched(&d["mcpTools"]);
                areas::create(&self.cat.home, &dir, &options)?;
                folders.record(&dir);
                self.cat.add(&dir, version)?;
                folders.keep();
                return Ok(self.list(Some(&dir)));
            }
            _ => {
                let index = self.cat.index(path).context(tr!("Выберите рабочую область."))?;
                match action {
                    "launch" => return self.open(path),
                    "readSettings" => {
                        let options = areas::Options::default();
                        let settings = areas::settings(&self.cat.home, path, &options)?;
                        return Ok(json!({"settings":settings}));
                    }
                    "settings" => {
                        let mut options = areas::Options::parse(&[
                            "--port",
                            text(&d["port"]),
                            if d["enabled"] == true {
                                "--enable"
                            } else {
                                "--disable"
                            },
                            "--hash-threads",
                            text(&d["hashThreads"]),
                        ])?;
                        options.designer_password_in_args = d["designerPasswordInArgs"].as_bool();
                        options.debug_start = d["mcpPermissions"]["debugStart"].as_bool();
                        options.terminate_sessions =
                            d["mcpPermissions"]["terminateSessions"].as_bool();
                        options.tools = switched(&d["mcpTools"]);
                        areas::settings(&self.cat.home, path, &options)?;
                        let mut next = self.cat.entries.clone();
                        next[index]["name"] = json!(name);
                        next[index]["pinned"] = json!(d["pinned"] == true);
                        next[index]["ideVersion"] = json!(version);
                        self.cat.save(next, || Ok(()))?;
                        return Ok(self.list(Some(path)));
                    }
                    "copyMcp" => {
                        let config = self.config(path)?;
                        return self.copy(serde_json::to_string_pretty(&config)?);
                    }
                    "folder" => {
                        show_folder(path)?;
                        return Ok(json!({}));
                    }
                    "remove" => {
                        let mut area = String::new();
                        if d["deleteFolder"] == true {
                            // Otherwise the settings could outlive the folder, or the path without
                            // its folder could give another key.
                            areas::check(&self.cat.home)?;
                            area = areas::key(&self.cat.home, &areas::resolve(path)?)?;
                        }
                        let mut next = self.cat.entries.clone();
                        next.remove(index);
                        let home = self.cat.home.clone();
                        self.cat.save(next, || {
                            if d["deleteFolder"] == true {
                                catalog::delete(path, &area, &home, &self.apps)?;
                                areas::forget(&home, &area)?;
                            }
                            Ok(())
                        })?;
                        return Ok(self.list(None));
                    }
                    _ => bail!(tr!("Неизвестная команда.")),
                }
            }
        }
        Ok(json!({"info":self.info()}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_released_starters_update_themselves() {
        let folder = tempfile::tempdir().unwrap();
        let mut app = App::new(folder.path().into()).unwrap();
        app.apps["update"] = json!("1.2.0");
        app.apps["starterPath"] = json!("starter");
        let next = json!({"kind":"starter","version":"1.3.0"});
        assert_eq!(app.release, option_env!("BT_VERSION"));
        app.release = None;
        assert!(app.update().is_none());
        assert!(app.info()["update"].is_null());
        assert!(!app.offers(&next));
        assert!(app.offers(&json!({"kind":"ide","version":"1.0.0"})));
        app.release = Some("1.1.1");
        assert_eq!(app.update(), Some("starter"));
        assert_eq!(app.info()["update"], "1.2.0");
        assert!(app.offers(&next));
        assert!(!app.offers(&json!({"kind":"starter","version":"1.2.0"})));
    }
    #[test]
    fn choice_changes_only_one_preference() {
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let mut app = App::new(home.clone()).unwrap();
        app.cat.add(&home, "").unwrap();
        app.apps["ide"]["1.2.3"] = json!(home.join("ide"));
        let mut form = json!({"path":home,"version":"1.0.0"});
        for action in ["ideFolder", "useVersion"] {
            assert!(app.run(action, &form, &|_| ()).is_err());
        }
        form["version"] = json!("1.2.3");
        let result = app.run("useVersion", &form, &|_| ()).unwrap();
        assert_eq!(result["info"]["resolved"]["1.2.3"], "1.2.3");
        let expected = catalog::entry(&home, "1.2.3");
        assert_eq!(Catalog::load(home).unwrap().entries, vec![expected]);
    }
    #[test]
    fn fallback() {
        let vs = ["2.0.0", "1.11.0", "1.10.0", "1.2.0"];
        for (requested, want) in [
            ("1.2.0", "1.2.0"),
            ("1.2.1", "1.10.0"),
            ("1.9.0", "1.10.0"),
            ("2.0.1", "2.0.0"),
            ("1.3.0", "1.10.0"),
            ("3.0.0", "2.0.0"),
            ("", "2.0.0"),
        ] {
            assert_eq!(choose(requested, &vs), Some(want));
        }
        assert_eq!(choose("1.2.0", &[]), None);
        assert_eq!(choose("2.0.1", &[]), None);
        assert!(parse("../1.2.3").is_none());
        assert!(parse("1.01.1").is_none());
        assert!(parse("01.2.3").is_none());
    }
    #[test]
    fn commands_in_an_empty_profile() {
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let root = home.join("Project");
        std::fs::create_dir(&root).unwrap();
        let mut app = App::new(home.clone()).unwrap();
        let status = app.run("analyzer", &json!({}), &|_| ()).unwrap();
        assert!(status["analyzer"]["state"].is_string());
        assert!(app.cat.entries.is_empty());
        app.cat.add(&root, "").unwrap();
        assert!(app.python_folder().unwrap().is_dir());
        let mut run = |action, data| app.run(action, &data, &|_| ());
        assert_eq!(
            run("manager", json!({})).unwrap()["info"]["versions"],
            json!([])
        );
        run("directory", json!({"picked":root})).unwrap();
        let mut form = json!({"mode":"manual","type":"http","host":"127.0.0.1","port":"9"});
        let saved = run("proxySave", form.clone()).unwrap();
        assert_eq!(saved, run("proxy", json!({})).unwrap());
        form["port"] = json!("1");
        for (action, data) in [("online", json!({})), ("proxyTest", form)] {
            let error = run(action, data).unwrap_err().to_string();
            assert!(error.contains("Прокси недоступен"), "{error}");
        }
        let local = run("local", json!({"picked":root})).unwrap();
        assert_eq!(local["info"]["releases"], json!([]));
        let error = run("uninstall", json!({"version":"1.2.3"})).unwrap_err();
        assert!(error.to_string().contains("не установлена"), "{error}");
        let status = run("analyzer", json!({"path":root})).unwrap();
        assert!(status["analyzer"]["state"].is_string());
        std::fs::remove_dir(&root).unwrap();
        assert_eq!(run("analyzer", json!({"path":root})).unwrap(), status);
        run("remove", json!({"path":root})).unwrap();
        assert!(App::new(home).unwrap().cat.entries.is_empty());
    }
    #[test]
    fn create_missing_parents_and_undo_only_our_work() {
        let tmp = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(tmp.path()).unwrap();
        let mut app = App::new(home.clone()).unwrap();
        let mut create = |parent: &Path, port| {
            let form = json!({"name":"Демо","parent":parent,"hashThreads":"4","port":port});
            app.run("create", &form, &|_| ())
        };
        let parent = home.join("Новая").join("Области");
        assert!(create(&parent, "65536").is_err());
        assert!(!home.join("Новая").exists());
        assert!(create(Path::new("relative"), "").unwrap_err().to_string().contains("полный путь"));
        let file = home.join("file");
        std::fs::write(&file, b"keep").unwrap();
        assert!(create(&file.join("child"), "").unwrap_err().to_string().contains("файл"));
        assert_eq!(std::fs::read(file).unwrap(), b"keep");
        create(&parent, "").unwrap();
        assert!(parent.join("Демо").is_dir());
        assert!(create(&parent, "").is_err());
        assert!(parent.join("Демо").is_dir());
    }

    #[test]
    fn catalogue_of_an_ide_may_be_missing_or_broken() {
        let folder = tempfile::tempdir().unwrap();
        let exe = folder.path().join("app").join("ide");
        std::fs::create_dir_all(exe.parent().unwrap()).unwrap();
        let file = resources(&exe).unwrap();
        std::fs::create_dir_all(&file).unwrap();
        let file = file.join("mcp_tools.json");
        assert_eq!(catalogue(&exe), None);
        for broken in [
            "",
            "{",
            "[]",
            "{\"sections\":{}}",
            "{\"sections\":[{\"title\":\"A\"}]}",
            "{\"sections\":[{\"title\":\"A\",\"tools\":[{\"name\":1,\"title\":\"B\"}]}]}",
        ] {
            std::fs::write(&file, broken).unwrap();
            assert_eq!(catalogue(&exe), None, "{broken}");
        }
        let whole = json!({"sections":[{"title":"A","tools":[{"name":"b","title":"B"}]}]});
        std::fs::write(&file, whole.to_string()).unwrap();
        assert_eq!(catalogue(&exe), Some(whole));
    }

    #[test]
    fn workspace_from_first_to_last_day() {
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let root = home.join("ΑΣ");
        let mut app = App::new(home.clone()).unwrap();
        let mut run = |action, data| app.run(action, &data, &|_| ());
        let mut form = json!({"name":"ΑΣ","parent":home,"hashThreads":"33","port":""});
        let error = run("create", form.clone()).unwrap_err().to_string();
        assert!(error.contains("от 1 до 32") && !root.exists(), "{error}");
        form["hashThreads"] = json!("4");
        run("create", form).unwrap();
        let mut read = |action, data| run(action, data).unwrap()["settings"].clone();
        let saved = read("readSettings", json!({"path":root}));
        assert_eq!(saved["designerPasswordInArgs"], false);
        assert_eq!(saved["mcpPermissions"]["debugStart"], false);
        assert_eq!(saved["mcpPermissions"]["terminateSessions"], false);
        assert_eq!(
            (&saved["hashThreads"], &saved["enabled"]),
            (&json!(4), &json!(true))
        );
        let port = saved["port"].to_string();
        let form = json!({"path":root,"name":"Имя","port":port,"hashThreads":"5","enabled":false,
                          "designerPasswordInArgs":true,"mcpPermissions":{"debugStart":true,"terminateSessions":true}});
        read("settings", form.clone());
        assert_eq!(
            read("readSettings", json!({"path":root}))["mcpPermissions"]["terminateSessions"],
            true
        );
        let mut form = form;
        form["mcpPermissions"]["terminateSessions"] = json!(false);
        read("settings", form);
        let changed = read("readSettings", json!({"path":root}));
        assert_eq!(changed["designerPasswordInArgs"], true);
        assert_eq!(changed["mcpPermissions"]["debugStart"], true);
        assert_eq!(changed["mcpPermissions"]["terminateSessions"], false);
        assert_eq!(changed["port"], saved["port"]);
        let mut form = json!({"path":root,"name":"Имя","port":port,"hashThreads":"5"});
        form["mcpTools"] = json!({"write_module_source":false,"later_tool":false,"debug_start":false});
        read("settings", form.clone());
        // A name that the dialog does not send keeps its state.
        form["mcpTools"] = json!({"write_module_source":true});
        read("settings", form);
        assert_eq!(
            read("readSettings", json!({"path":root}))["mcpDisabledTools"],
            json!(["debug_start", "later_tool"])
        );
        assert_eq!(
            (&changed["hashThreads"], &changed["enabled"]),
            (&json!(5), &json!(false))
        );

        let index = home
            .join("workspaces")
            .join(areas::key(&home, &root).unwrap() + ".json");
        std::fs::create_dir(index.parent().unwrap()).unwrap();
        std::fs::write(&index, "{}").unwrap();
        let db = rusqlite::Connection::open(home.join("workspace-mcp.sqlite3")).unwrap();
        db.execute_batch("BEGIN IMMEDIATE").unwrap();
        let removal = json!({"path":root,"deleteFolder":true});
        let error = run("remove", removal.clone()).unwrap_err().to_string();
        assert!(
            error.contains("заняты другой программой") && root.is_dir(),
            "{error}"
        );
        db.execute_batch("ROLLBACK").unwrap();
        run("remove", removal).unwrap();
        assert!(!root.exists() && !index.exists());
        for table in [
            "settings",
            "hash_settings",
            "designer_password_args",
            "mcp_permissions",
        ] {
            let count = format!("SELECT count(*) FROM {table}");
            let count: i64 = db.query_row(&count, [], |row| row.get(0)).unwrap();
            assert_eq!(count, 0);
        }
    }
    #[test]
    fn removal_continues_after_a_failure() {
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let disk = home.join("Диск");
        let root = disk.join("Область");
        std::fs::create_dir(&disk).unwrap();
        let mut app = App::new(home.clone()).unwrap();
        let mut run = |action, data| app.run(action, &data, &|_| ());
        let form = json!({"name":"Область","parent":disk,"hashThreads":"4","port":""});
        run("create", form).unwrap();
        let db = rusqlite::Connection::open(home.join("workspace-mcp.sqlite3")).unwrap();
        let rows = || -> i64 {
            let count =
                "SELECT (SELECT count(*) FROM settings) + (SELECT count(*) FROM hash_settings)";
            db.query_row(count, [], |row| row.get(0)).unwrap()
        };
        db.execute_batch(
            "CREATE TRIGGER busy BEFORE DELETE ON settings BEGIN SELECT RAISE(ABORT, 'busy'); END",
        )
        .unwrap();
        let removal = json!({"path":root,"deleteFolder":true});
        run("remove", removal.clone()).unwrap_err();
        assert!(!root.exists() && rows() == 2);
        db.execute_batch("DROP TRIGGER busy").unwrap();
        // The disk is not connected: the folder may still be there.
        std::fs::rename(&disk, home.join("Другой")).unwrap();
        let error = run("remove", removal.clone()).unwrap_err().to_string();
        assert!(error.contains("Папка недоступна") && rows() == 2, "{error}");
        std::fs::rename(home.join("Другой"), &disk).unwrap();
        run("remove", removal).unwrap();
        assert_eq!(rows(), 0);
        assert!(App::new(home).unwrap().cat.entries.is_empty());
    }
    #[cfg(windows)]
    #[test]
    fn every_new_folder_has_one_path() {
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let size = home.to_str().unwrap().chars().count();
        // The path of this folder has 200 characters.
        let parent = home.join("a".repeat(199 - size));
        std::fs::create_dir(&parent).unwrap();
        let mut app = App::new(home).unwrap();
        let mut create = |name: &str| {
            let form = json!({"name":name,"parent":parent,"hashThreads":"4","port":""});
            app.run("create", &form, &|_| ())
        };
        for name in ["CON", "aux.1", &"я".repeat(56)] {
            let error = create(name).unwrap_err().to_string();
            assert!(error.contains("длиннее 256 знаков"), "{error}");
        }
        assert_eq!(std::fs::read_dir(&parent).unwrap().count(), 0);
        let name = "я".repeat(55);
        create(&name).unwrap();
        let root = parent.join(name);
        assert_eq!(root.to_str().unwrap().chars().count(), 256);
        assert_eq!(directory(&root).unwrap(), root);
    }
    #[test]
    fn silent_ide_does_not_hold_the_window_or_leave_a_log() {
        let temp = tempfile::tempdir().unwrap();
        let home = temp.path();
        let mut app = App::new(home.into()).unwrap();
        app.window = crate::lock_window(home).unwrap();
        let mut command = Command::new(if cfg!(windows) { "python" } else { "python3" });
        command.args(["-c", "import time; time.sleep(60)"]);
        let logs = tempfile::tempdir().unwrap();
        let (mut child, reader) = spawn_ide(&mut command, logs.path()).unwrap();
        drop(command);
        let reply = app.wait_for_window(home, || {
            assert!(crate::lock_window(home)?.is_some());
            wait_ide(&mut child, reader, home, Duration::from_millis(200))
        }).unwrap();
        assert!(child.try_wait().unwrap().is_none());
        child.kill().unwrap();
        child.wait().unwrap();
        assert_eq!(std::fs::read_dir(logs.path()).unwrap().count(), 0);
        assert_eq!(reply["unconfirmed"], json!(home));
        assert!(!app.exit && app.window.is_some());
        assert_eq!(LAUNCH_LIMIT, Duration::from_secs(30));
    }

    #[test]
    fn failed_catalog_write_removes_the_empty_area_and_its_new_parent() {
        let temp = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(temp.path()).unwrap();
        let mut app = App::new(home.clone()).unwrap();
        std::fs::create_dir(home.join("launcher.json")).unwrap();
        let parent = home.join("new");
        let form = json!({"name":"Demo","parent":parent,"hashThreads":"4"});
        assert!(app.run("create", &form, &|_| ()).is_err());
        assert!(!parent.exists());
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn missing_volume_is_not_a_parent_to_create() {
        let path = Path::new("/Volumes").join(format!("absent-{}-bt", std::process::id()));
        let err = areas::NewFolders::default().parent(&path).unwrap_err();
        assert!(err.to_string().contains("подключение диска"));
        assert!(!path.exists());
    }

    #[cfg(unix)]
    #[test]
    fn read_only_parent() {
        use std::os::unix::fs::PermissionsExt;
        let temp = tempfile::tempdir().unwrap();
        let home = temp.path();
        std::fs::set_permissions(home, std::fs::Permissions::from_mode(0o500)).unwrap();
        let result = areas::NewFolders::default().parent(&home.join("new"));
        std::fs::set_permissions(home, std::fs::Permissions::from_mode(0o700)).unwrap();
        assert!(result.unwrap_err().to_string().contains("Нет прав"));
    }

    #[cfg(unix)]
    mod unix {
        use super::super::*;
        use std::{fs, time::Instant};

        fn start(code: &str) -> (Result<()>, Duration) {
            let begin = Instant::now();
            let home = tempfile::tempdir().unwrap();
            let mut command = Command::new("/bin/sh");
            command.args(["-c", code]);
            let (mut child, log) = spawn_ide(&mut command, home.path()).unwrap();
            let result = wait_ide(&mut child, log, Path::new("/IDE/chrome-sandbox"), LAUNCH_LIMIT)
                .map(|ready| assert!(ready));
            (result, begin.elapsed())
        }

        #[test]
        fn waiting_has_a_limit() {
            let mut child = Command::new("sleep").arg("60").spawn().unwrap();
            let limit = Duration::from_millis(100);
            assert!(python::wait(&mut child, limit, || false).unwrap().is_none());
            child.kill().unwrap();
            let status = python::wait(&mut child, Duration::from_secs(60), || false).unwrap();
            assert!(!status.unwrap().success());
        }
        #[test]
        fn started_ide() {
            let (result, time) = start(&format!("sleep 3; echo '{STARTED}' >&2; exec sleep 9"));
            result.unwrap();
            assert!(time > Duration::from_secs(2) && time < Duration::from_secs(8));
            // The second copy gives its place to the open window and stops.
            start("exit 0").0.unwrap();
        }
        #[test]
        fn stopped_ide() {
            // Later than the former limit of two seconds.
            let code = "seq 20 >&2; sleep 3; echo 'libnss3.so: cannot open' >&2; exit 127";
            let error = start(code).0.unwrap_err().to_string();
            assert!(error.contains("127") && error.ends_with("\n20\nlibnss3.so: cannot open"));
            assert!(
                !error.contains("sudo") && !error.contains("\n13\n"),
                "{error}"
            );
            // Another text with this word is not about the permission.
            let root = "Running as root without --no-sandbox is not supported.";
            assert_eq!(failure(root, "1", Path::new("/IDE")).command, "");
        }
        #[test]
        fn folder_is_not_opened() {
            let folder = Path::new("/Папка");
            open_folder("true", folder).unwrap();
            for (program, advice) in [
                ("false", "файловый менеджер"),
                ("нет-такой", "не запускается"),
            ] {
                let error = format!("{:#}", open_folder(program, folder).unwrap_err());
                assert!(
                    error.contains("\"/Папка\"") && error.contains(advice),
                    "{error}"
                );
            }
        }
        #[test]
        fn sandbox_command_for_any_path() {
            let folder = tempfile::tempdir().unwrap();
            let file = folder.path().join("it's $HOME \"IDE\"");
            fs::write(&file, "").unwrap();
            let output = "The SUID sandbox helper binary was found";
            let stopped = failure(output, "5", &file);
            let command = stopped.command.clone();
            let whole = format!("{}\n{command}\n\n{output}", stopped.reason);
            assert_eq!(stopped.to_string(), whole);
            // The window gets the parts, not the whole text.
            let reply = refusal(&stopped.into());
            assert_eq!(
                (&reply["command"], &reply["details"]),
                (&json!(command), &json!(output))
            );
            assert!(!reply["error"].to_string().contains("sudo"), "{reply}");
            // The shell must give the same path back.
            let output = Command::new("/bin/sh")
                .args([
                    "-c",
                    &format!("sudo() {{ printf '%s\\n' \"$3\"; }}; {command}"),
                ])
                .output()
                .unwrap();
            let path = file.to_str().unwrap();
            assert_eq!(
                String::from_utf8(output.stdout).unwrap(),
                format!("{path}\n{path}\n")
            );
        }
    }
}
