use crate::{
    apps::{self, Source},
    areas,
    catalog::{self, directory, Catalog},
    curl,
    download::{check, Cancelled, Pace},
    proxy, python,
};
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use std::{
    cmp::Reverse,
    env, fs,
    io::{BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering::SeqCst},
        OnceLock,
    },
    thread,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

#[cfg(not(windows))]
use std::fs::File;

const VERSION: &str = env!("BT_VERSION");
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
fn choose<'a>(preferred: &str, versions: &[&'a str]) -> Option<&'a str> {
    if let Some(want) = parse(preferred) {
        if let Some(v) = versions.iter().rev().find(|v| parse(v) >= Some(want)) {
            return Some(*v);
        }
    }
    versions.first().copied()
}

/// Progress comes as separate JSON lines, the rest of the output is the result. Every stage gets its first and last event.
fn read_result(output: impl BufRead, report: &dyn Fn(Value)) -> Result<String> {
    let mut result = String::new();
    let mut step = None;
    let mut pace = Pace::new();
    for line in output.lines() {
        let line = line?;
        if line.starts_with("{\"progress\"") {
            let event: Value = serde_json::from_str(&line)?;
            let now = &event["progress"];
            if pace.due() || step.as_ref() != Some(&now["step"]) || now["percent"] == 100 {
                step = Some(now["step"].clone());
                report(event);
            }
        } else {
            result += &line;
        }
    }
    Ok(result)
}

/// packaging/ide.mjs prints this line when the page has loaded.
#[cfg(not(windows))]
const STARTED: &str = "Better Tools IDE: started";

/// Without a library or a permission the IDE stops before its first window and nobody sees why.
/// `log` keeps the errors: a pipe would break when the starter closes.
#[cfg(not(windows))]
fn start_ide(command: &mut Command, helper: &Path, log: &File) -> Result<()> {
    use std::os::unix::fs::FileExt;
    let errors = || {
        // The IDE shares the position in this file, so read without moving it.
        let mut bytes = vec![0; log.metadata().map_or(0, |m| m.len()) as usize];
        let _ = log.read_exact_at(&mut bytes, 0);
        String::from_utf8_lossy(&bytes).into_owned()
    };
    let mut child = command.stderr(log.try_clone()?).spawn()?;
    // A cold start from a slow disk is long. After the limit a live IDE counts as started.
    match python::wait(&mut child, Duration::from_secs(30), || {
        errors().contains(STARTED)
    })? {
        // Success also means that an open window of this workspace got the focus.
        Some(status) if !status.success() => bail!(failure(&errors(), &status.to_string(), helper)),
        _ => Ok(()),
    }
}

#[cfg(not(windows))]
fn failure(errors: &str, status: &str, helper: &Path) -> String {
    let lines: Vec<_> = errors.lines().filter(|s| !s.trim().is_empty()).collect();
    let last = lines[lines.len().saturating_sub(8)..].join("\n");
    let reason = if errors.contains("No usable sandbox") || errors.contains("SUID sandbox") {
        let file = helper.to_string_lossy().replace('\'', r"'\''");
        format!(
            "Система не разрешает IDE включить изоляцию окон (sandbox). Выполните в терминале \
             и запустите IDE снова:\nsudo chown root:root '{file}' && sudo chmod 4755 '{file}'"
        )
    } else {
        format!("IDE завершила работу при запуске ({status}).")
    };
    format!("{reason}\n\n{last}").trim_end().to_owned()
}

fn base() -> Result<PathBuf> {
    #[cfg(test)]
    if let Some(folder) = env::var_os("BT_TEST_APP") {
        return Ok(folder.into());
    }
    let bin = env::current_exe()?;
    let dir = bin.parent().context("Нет каталога приложения")?;
    Ok(if cfg!(target_os = "macos") {
        dir.join("../Resources/app")
    } else {
        dir.join("resources/app")
    })
}

fn helper_python() -> Result<&'static python::Python> {
    static FOUND: OnceLock<python::Python> = OnceLock::new();
    if let Some(python) = FOUND.get() {
        return Ok(python);
    }
    let python = python::find(&base()?)?;
    Ok(FOUND.get_or_init(|| python))
}

/// `input` goes through stdin: other programs can see the arguments of a process.
/// With `--cancel` one more line there means that the user has cancelled the command.
fn helper(script: &str, args: &[&str], input: &Value, report: &dyn Fn(Value)) -> Result<Value> {
    let (base, python) = (base()?, helper_python()?);
    let cancel = args.contains(&"--cancel");
    let mut child = python
        .command()
        .args(["-I", "-B", "-X", "utf8"])
        .arg(base.join(script))
        .args(args)
        .args((!input.is_null()).then_some("--stdin"))
        .current_dir(&base)
        .stdin(if input.is_null() {
            Stdio::null()
        } else {
            Stdio::piped()
        })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .context("Проверьте установку Python 3.11 или новее")?;
    let mut stdin = child.stdin.take();
    if let Some(stdin) = &mut stdin {
        // If the command has already stopped, its own error below says more.
        let _ = stdin.write_all(format!("{input}\n").as_bytes());
    }
    if !cancel {
        stdin = None;
    }
    let stdout = child.stdout.take().context("Нет вывода команды")?;
    let mut stderr = child.stderr.take().context("Нет вывода ошибок команды")?;
    // Read both pipes at once: a full one would stop the command.
    let errors = thread::spawn(move || {
        let mut bytes = vec![];
        let _ = stderr.read_to_end(&mut bytes);
        bytes
    });
    let ready = AtomicBool::new(false);
    let result = thread::scope(|scope| {
        scope.spawn(|| {
            while let (Some(stdin), false) = (&mut stdin, ready.load(SeqCst)) {
                if check().is_err() {
                    let _ = stdin.write_all(b"cancel\n");
                    break;
                }
                thread::sleep(Duration::from_millis(50));
            }
        });
        let result = read_result(BufReader::new(stdout), report);
        ready.store(true, SeqCst);
        result
    });
    let status = child.wait()?;
    let errors = errors.join().unwrap_or_default();
    if cancel && !status.success() {
        check()?;
    }
    ensure!(
        status.success(),
        "{}",
        String::from_utf8_lossy(&errors).trim()
    );
    Ok(serde_json::from_str(&result?)?)
}
/// The cancelled command has stopped at once and left its folder. A lock allows only one installation at a time.
fn discard_analyzer(root: &str) {
    let folder = Path::new(root).join(".metadata/BetterTools/tmp");
    for item in fs::read_dir(folder).into_iter().flatten().flatten() {
        if item
            .file_name()
            .to_string_lossy()
            .starts_with("bsl-install-")
        {
            let _ = fs::remove_dir_all(item.path());
        }
    }
}

/// Without curl Python still downloads, but not through a proxy that the user has entered.
/// Windows needs curl only for SOCKS.
/// The second argument is a folder with packages, it needs no download.
pub fn download(
    args: &[&str],
    input: &Value,
    native: impl FnOnce() -> Result<Value>,
) -> Result<Value> {
    let online = args.get(1).is_none_or(|folder| folder.is_empty());
    if cfg!(not(windows)) && online && curl::find().is_none() && helper_python().is_ok() {
        return helper("starter/packages.py", args, input, &|_| ());
    }
    native()
}

pub struct App {
    cat: Catalog,
    apps: Value,
    source: String,
    releases: Vec<Value>,
    /// The first content of the window when the starter was opened with a path.
    pub first: Value,
    pub exit: bool,
    clipboard: Option<arboard::Clipboard>,
    /// The proxy password when the system has no protected storage for it.
    password: String,
}
impl App {
    pub fn new(home: PathBuf) -> Result<Self> {
        Ok(Self {
            apps: apps::list(&home)?,
            cat: Catalog::load(home)?,
            source: String::new(),
            releases: vec![],
            first: Value::Null,
            exit: false,
            clipboard: None,
            password: String::new(),
        })
    }
    pub fn update(&self) -> Option<&str> {
        if parse(text(&self.apps["update"])) > parse(VERSION) {
            self.apps["starterPath"].as_str()
        } else {
            None
        }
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
        for v in &versions {
            paths[*v] = json!(Path::new(text(&self.apps["ide"][*v])).parent());
        }
        for row in &self.cat.entries {
            let pref = text(&row["ideVersion"]);
            if !pref.is_empty() {
                resolved[pref] = json!(choose(pref, &versions));
            }
        }
        let update = self.update().map(|_| &self.apps["update"]);
        json!({"packaged":true,"starterVersion":VERSION,"directory":self.apps["directory"],
            "source":self.source,"versions":versions,"resolved":resolved,"paths":paths,
            "releases":self.releases,"update":update})
    }
    fn list(&self, selected: Option<&Path>) -> Value {
        json!({"entries":self.cat.entries,"selected":selected,"info":self.info(),
            "parent":dirs::document_dir().or_else(dirs::home_dir),"separator":std::path::MAIN_SEPARATOR})
    }
    fn ide(&self, row: &Value) -> Option<PathBuf> {
        let v = choose(text(&row["ideVersion"]), &self.versions())?;
        Some(PathBuf::from(self.apps["ide"][v].as_str()?))
    }
    /// The working folder of the newest IDE. Without the IDE Python is needed by the starter.
    pub fn python_folder(&self) -> Result<PathBuf> {
        match self.ide(&Value::Null) {
            Some(exe) => Ok(exe.parent().context("Не найден каталог IDE")?.into()),
            None => base(),
        }
    }
    /// The adapter for MCP clients is in the IDE that opens this workspace.
    pub fn config(&mut self, root: &Path) -> Result<Value> {
        self.apps = apps::list(&self.cat.home)?;
        let row = self.cat.index(root).map(|i| self.cat.entries[i].clone());
        let exe = self.ide(&row.unwrap_or_default());
        let exe = exe.context("Сначала установите IDE.")?;
        let script =
            exe.parent()
                .context("Не найден каталог IDE")?
                .join(if cfg!(target_os = "macos") {
                    "../Resources/app/one-c/mcp.mjs"
                } else {
                    "resources/app/one-c/mcp.mjs"
                });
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
        let dir = exe.parent().context("Не найден каталог IDE")?;
        let id = catalog::hash(&root);
        let mut command = Command::new(&exe);
        command.current_dir(dir).env("ZCODE_1C_ROOT", &root).env(
            "ZCODE_DESKTOP_USER_DATA_DIR",
            self.cat.home.join("windows").join(&id[..24]),
        );
        // The IDE needs Python. Say that it is missing before the IDE starts.
        python::select(&mut command, python::find(dir)?.line);
        #[cfg(not(windows))]
        start_ide(
            &mut command,
            &dir.join("chrome-sandbox"),
            &tempfile::tempfile_in(&self.cat.home)?,
        )?;
        #[cfg(windows)]
        command.spawn()?;
        item["lastUsed"] = json!(SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis() as u64);
        next.insert(0, item);
        self.cat.save(next, || Ok(()))?;
        self.exit = true;
        Ok(json!({}))
    }
    /// For the window: without Python it offers to install it and to launch the IDE after that.
    pub fn open(&mut self, p: &Path) -> Result<Value> {
        let result = self.launch(p);
        #[cfg(windows)]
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
        let root = text(&d["path"]);
        let version = text(&d["ideVersion"]);
        let name = text(&d["name"]).trim();
        let session = json!({"session":self.password});
        if matches!(action, "settings" | "create") {
            ensure!(
                !name.is_empty() && name.chars().count() <= 120,
                "Введите название до 120 символов."
            );
            ensure!(
                version.is_empty() || parse(version).is_some(),
                "Некорректная версия IDE."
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
                let feed = download(&["catalog", source], &session, || {
                    apps::catalog(&Source::new(&self.cat.home, source, &self.password)?)
                })?;
                self.releases = feed
                    .as_array()
                    .context("Некорректный каталог")?
                    .iter()
                    .filter(|r| {
                        let v = parse(text(&r["version"]));
                        r["kind"] == "ide"
                            || v > parse(VERSION).max(parse(text(&self.apps["update"])))
                    })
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
                    .context("Обновите список версий.")?;
                let [kind, version, digest] =
                    ["kind", "version", "digest"].map(|key| text(&r[key]));
                let args = ["install", &self.source, kind, version, digest];
                self.apps = download(&args, &session, || {
                    let source = Source::new(&self.cat.home, &self.source, &self.password)?;
                    apps::install(&self.cat.home, &source, &[kind, version, digest], report)
                })?;
                if r["kind"] == "starter" {
                    self.releases.retain(|r| r["kind"] == "ide");
                }
            }
            "uninstall" => self.apps = apps::remove(&self.cat.home, text(&d["version"]))?,
            "restart" => {
                let exe = self.update().context("Нет обновления")?;
                let child = Command::new(exe)
                    .arg("--after-update")
                    .env_remove("ZCODE_1C_ROOT")
                    .spawn()?;
                drop(child);
                self.exit = true;
                return Ok(json!({}));
            }
            #[cfg(windows)]
            "pythonInstall" => {
                let folder = self.python_folder()?;
                crate::setup::run(&self.cat.home, &self.password, &folder, report)?;
                return Ok(json!({"python":python::status(&folder)}));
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
                let mut input = d.clone();
                input["session"] = json!(self.password);
                let test = || proxy::test(&self.cat.home, d, &self.password);
                return Ok(json!({"proxy":download(&[action], &input, test)?}));
            }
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
                    "Укажите допустимое имя новой папки."
                );
                let parent = directory(Path::new(text(&d["parent"]).trim()))?;
                let dir = parent.join(name);
                // `directory` would give the IDE such a path with the prefix `\\?\` and so another key.
                ensure!(
                    dunce::simplified(&parent.canonicalize()?.join(name)) == dir,
                    "Имя зарезервировано в Windows, или путь к папке длиннее 256 знаков. Измените название или место."
                );
                let mut args = vec!["--hash-threads", text(&d["hashThreads"])];
                if !text(&d["port"]).is_empty() {
                    args.extend(["--port", text(&d["port"])]);
                }
                if d["enabled"] == false {
                    args.push("--disable");
                }
                areas::create(&self.cat.home, &dir, &areas::Options::parse(&args)?)?;
                self.cat.add(&dir, version)?;
                return Ok(self.list(Some(&dir)));
            }
            _ => {
                let index = self.cat.index(path).context("Выберите рабочую область.")?;
                match action {
                    "launch" => return self.open(path),
                    "readSettings" => {
                        let options = areas::Options::default();
                        let settings = areas::settings(&self.cat.home, path, &options)?;
                        return Ok(json!({"settings":settings}));
                    }
                    "analyzer" => {
                        let args = ["analyzer", root];
                        let status = helper("starter/workspace.py", &args, &Value::Null, report)?;
                        return Ok(json!({"analyzer":status}));
                    }
                    "analyzerInstall" => {
                        let args = ["analyzer", root, "--install", "--cancel"];
                        let result = helper("starter/workspace.py", &args, &session, report);
                        if result.as_ref().is_err_and(|e| e.is::<Cancelled>()) {
                            discard_analyzer(root);
                        }
                        let status = result?;
                        return Ok(json!({"analyzer":status}));
                    }
                    "settings" => {
                        let options = areas::Options::parse(&[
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
                        let mut cb = arboard::Clipboard::new()?;
                        cb.set_text(serde_json::to_string_pretty(&config)?)?;
                        self.clipboard = Some(cb);
                        return Ok(json!({}));
                    }
                    "folder" => {
                        let open = if cfg!(windows) {
                            "explorer.exe"
                        } else if cfg!(target_os = "macos") {
                            "open"
                        } else {
                            "xdg-open"
                        };
                        Command::new(open).arg(directory(path)?).spawn()?;
                        return Ok(json!({}));
                    }
                    "remove" => {
                        let mut area = String::new();
                        if d["deleteFolder"] == true {
                            // Otherwise the settings could outlive the folder, or the path without
                            // its folder could give another key.
                            areas::check(&self.cat.home)?;
                            area = areas::key(&areas::resolve(path)?)?;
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
                    _ => bail!("Неизвестная команда."),
                }
            }
        }
        Ok(json!({"info":self.info()}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::download::CANCELLED;
    #[test]
    fn fallback() {
        let vs = ["2.0.0", "1.11.0", "1.10.0", "1.2.0"];
        for (requested, want) in [
            ("1.2.0", "1.2.0"),
            ("1.3.0", "1.10.0"),
            ("3.0.0", "2.0.0"),
            ("", "2.0.0"),
        ] {
            assert_eq!(choose(requested, &vs), Some(want));
        }
        assert_eq!(choose("1.2.0", &[]), None);
        assert!(parse("01.2.3").is_none());
    }
    #[test]
    fn python_is_needed_only_by_its_commands() {
        // The helper scripts are not next to the test program, so every call of Python fails here.
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let root = home.join("Project");
        std::fs::create_dir(&root).unwrap();
        let mut app = App::new(home.clone()).unwrap();
        app.cat.add(&root, "").unwrap();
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
        run("remove", json!({"path":root})).unwrap();
        assert!(App::new(home).unwrap().cat.entries.is_empty());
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
        assert_eq!(
            (&saved["hashThreads"], &saved["enabled"]),
            (&json!(4), &json!(true))
        );
        let port = saved["port"].to_string();
        let form = json!({"path":root,"name":"Имя","port":port,"hashThreads":"5","enabled":false});
        read("settings", form);
        let changed = read("readSettings", json!({"path":root}));
        assert_eq!(changed["port"], saved["port"]);
        assert_eq!(
            (&changed["hashThreads"], &changed["enabled"]),
            (&json!(5), &json!(false))
        );

        let index = home
            .join("workspaces")
            .join(areas::key(&root).unwrap() + ".json");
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
        for table in ["settings", "hash_settings"] {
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
    /// The real command of the starter. Only the file and its server are replaced.
    const ANALYZER: &str = r#"
import os, sys, time
from hashlib import sha256
from io import BytesIO
sys.path[:0] = [REPO + "/ZCode/packages/desktop/one-c", REPO]
os.environ.update(ZCODE_DATA_BASE_DIR=HOME + "/profile", ONEC_NO_LSP="", ONEC_BSL_ANALYZER="")
import bsl_install, proxy
from starter import workspace
data = b"analyzer" * 200_000
class Reply(BytesIO):
    status, url = 200, "https://example.org/file"
    def read(self, size=-1):
        if SLOW:
            time.sleep(0.1)
            size = 1000
        return super().read(size)
bsl_install.current_asset = lambda: bsl_install.Asset("test-x64", len(data), sha256(data).hexdigest())
bsl_install.urlopen = lambda *args, **options: Reply(data)
proxy.receive(sys.argv)
workspace.main()
"#;
    #[test]
    fn analyzer_cancel_and_retry() {
        let folder = tempfile::tempdir().unwrap();
        let home = dunce::canonicalize(folder.path()).unwrap();
        let (scripts, root) = (home.join("app/starter"), home.join("Область"));
        fs::create_dir_all(&scripts).unwrap();
        fs::create_dir(&root).unwrap();
        let repo = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let repo = dunce::canonicalize(repo).unwrap();
        let mut app = App::new(home.clone()).unwrap();
        app.cat.add(&root, "").unwrap();
        let temporary = || {
            let items = fs::read_dir(root.join(".metadata/BetterTools/tmp")).unwrap();
            items.count()
        };
        env::set_var("BT_TEST_APP", home.join("app"));
        let mut install = |slow: bool| {
            let values = format!(
                "REPO, HOME, SLOW = {}, {}, {}",
                json!(repo),
                json!(home),
                slow as u8
            );
            fs::write(scripts.join("workspace.py"), values + ANALYZER).unwrap();
            CANCELLED.store(false, SeqCst);
            app.run("analyzerInstall", &json!({"path":root}), &|event| {
                if slow && event["progress"]["done"].as_u64() > Some(0) {
                    assert_eq!(temporary(), 1);
                    CANCELLED.store(true, SeqCst);
                }
            })
        };
        let error = install(true).unwrap_err();
        assert!(error.is::<Cancelled>(), "{error:#}");
        assert_eq!(temporary(), 0);
        let result = install(false);
        env::remove_var("BT_TEST_APP");
        assert_eq!(result.unwrap()["analyzer"]["state"], "installed");
        assert_eq!(temporary(), 0);
    }
    #[test]
    fn cancelled_analyzer_leaves_nothing() {
        let root = tempfile::tempdir().unwrap();
        let folder = root.path().join(".metadata/BetterTools/tmp");
        for name in ["bsl-install-ab", "other"] {
            fs::create_dir_all(folder.join(name)).unwrap();
            fs::write(folder.join(name).join("part"), "").unwrap();
        }
        discard_analyzer(root.path().to_str().unwrap());
        assert!(!folder.join("bsl-install-ab").exists());
        assert!(folder.join("other/part").exists());
    }
    #[test]
    fn progress_and_result() {
        let seen = std::cell::RefCell::new(vec![]);
        let output = "{\"progress\": {\"percent\": 1}}\r\n{\"progress\": {\"percent\": 2}}\n{\n  \"port\": 3\n}\n";
        let result = read_result(output.as_bytes(), &|v| seen.borrow_mut().push(v)).unwrap();
        assert_eq!(result, "{  \"port\": 3}");
        assert_eq!(seen.borrow().len(), 1);
        // The window gets every stage and its end, the rest is too often.
        let output = [("a", 1), ("a", 2), ("b", 3), ("b", 4), ("b", 100)]
            .map(|(step, percent)| json!({"progress":{"step":step,"percent":percent}}).to_string());
        seen.borrow_mut().clear();
        read_result(output.join("\n").as_bytes(), &|v| seen.borrow_mut().push(v)).unwrap();
        let percents = seen
            .borrow()
            .iter()
            .map(|v| v["progress"]["percent"].clone())
            .collect::<Vec<_>>();
        assert_eq!(percents, [1, 3, 100]);
    }

    #[cfg(unix)]
    mod unix {
        use super::super::*;
        use std::{fs, time::Instant};

        fn start(code: &str) -> (Result<()>, Duration) {
            let begin = Instant::now();
            let log = tempfile::tempfile().unwrap();
            let mut command = Command::new("/bin/sh");
            command.args(["-c", code]);
            let result = start_ide(&mut command, Path::new("/IDE/chrome-sandbox"), &log);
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
            assert!(!failure(root, "1", Path::new("/IDE")).contains("sudo"));
        }
        #[test]
        fn sandbox_command_for_any_path() {
            let folder = tempfile::tempdir().unwrap();
            let file = folder.path().join("it's $HOME \"IDE\"");
            fs::write(&file, "").unwrap();
            let text = failure("The SUID sandbox helper binary was found", "5", &file);
            let command = text.lines().find(|s| s.starts_with("sudo")).unwrap();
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
