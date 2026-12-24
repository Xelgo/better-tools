use crate::{
    apps,
    catalog::{self, directory, Catalog},
};
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use std::{
    cmp::Reverse,
    env,
    io::{BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::{SystemTime, UNIX_EPOCH},
};

#[cfg(not(windows))]
use std::{
    ffi::OsStr,
    fs::File,
    process::{Child, ExitStatus},
    time::{Duration, Instant},
};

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

/// Progress comes as separate JSON lines, the rest of the output is the result.
fn read_result(output: impl BufRead, report: &dyn Fn(Value)) -> Result<String> {
    let mut result = String::new();
    for line in output.lines() {
        let line = line?;
        if line.starts_with("{\"progress\"") {
            report(serde_json::from_str(&line)?);
        } else {
            result += &line;
        }
    }
    Ok(result)
}

/// macOS gives programs opened from Finder a short PATH without Homebrew and python.org.
#[cfg(target_os = "macos")]
pub fn extend_path() {
    let mut folders: Vec<_> = env::split_paths(&env::var_os("PATH").unwrap_or_default()).collect();
    for extra in [
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/Library/Frameworks/Python.framework/Versions/Current/bin",
    ] {
        if !folders.iter().any(|p| p == Path::new(extra)) {
            folders.push(extra.into());
        }
    }
    if let Ok(path) = env::join_paths(folders) {
        env::set_var("PATH", path);
    }
}

#[cfg(windows)]
fn python(_: &Path) -> Result<PathBuf> {
    Ok("py".into())
}

/// Waits for the end of the process, but not after `ready` and not longer than `limit`.
/// None means that the process is still running.
#[cfg(not(windows))]
fn wait(
    child: &mut Child,
    limit: Duration,
    ready: impl Fn() -> bool,
) -> Result<Option<ExitStatus>> {
    let start = Instant::now();
    loop {
        if let Some(status) = child.try_wait()? {
            return Ok(Some(status));
        }
        if ready() || start.elapsed() > limit {
            return Ok(None);
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// `base` is the folder where Python will work: pyenv chooses a version by the files in it.
#[cfg(not(windows))]
fn suitable(file: &Path, base: &Path) -> Result<bool> {
    let mut child = Command::new(file)
        .args([
            "-I",
            "-c",
            "import sys; sys.exit(sys.version_info < (3, 11))",
        ])
        .current_dir(base)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()?;
    let status = wait(&mut child, Duration::from_secs(15), || false)?;
    if status.is_none() {
        child.kill()?;
        child.wait()?;
    }
    Ok(status.is_some_and(|s| s.success()))
}

/// The same search as in one-c/python.mjs.
#[cfg(not(windows))]
fn find_python(path: &OsStr, base: &Path) -> Option<PathBuf> {
    // Older distributions keep a separate python3.11 or later next to an outdated python3.
    for name in [
        "python3",
        "python3.14",
        "python3.13",
        "python3.12",
        "python3.11",
    ] {
        for folder in env::split_paths(path) {
            let file = folder.join(name);
            // The Apple file is Python 3.9, or only an offer to install the developer tools.
            if !file.is_file()
                || (cfg!(target_os = "macos") && file == Path::new("/usr/bin/python3"))
            {
                continue;
            }
            if suitable(&file, base).unwrap_or(false) {
                return Some(file);
            }
        }
    }
    None
}

#[cfg(not(windows))]
fn python(base: &Path) -> Result<PathBuf> {
    static FOUND: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
    if let Some(file) = FOUND.get() {
        return Ok(file.clone());
    }
    let file = find_python(&env::var_os("PATH").unwrap_or_default(), base).context(
        "Не найден Python 3.11 или новее. Установите его и запустите Better Tools снова.",
    )?;
    Ok(FOUND.get_or_init(|| file).clone())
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
    match wait(&mut child, Duration::from_secs(30), || {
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
    let bin = env::current_exe()?;
    let dir = bin.parent().context("Нет каталога приложения")?;
    Ok(if cfg!(target_os = "macos") {
        dir.join("../Resources/app")
    } else {
        dir.join("resources/app")
    })
}

/// `input` goes through stdin: other programs can see the arguments of a process.
fn helper(script: &str, args: &[&str], input: &Value, report: &dyn Fn(Value)) -> Result<Value> {
    let base = base()?;
    let mut cmd = Command::new(python(&base)?);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let mut child = cmd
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
    if let Some(mut stdin) = child.stdin.take() {
        // If the command has already stopped, its own error below says more.
        let _ = stdin.write_all(input.to_string().as_bytes());
    }
    let stdout = child.stdout.take().context("Нет вывода команды")?;
    let mut stderr = child.stderr.take().context("Нет вывода ошибок команды")?;
    // Read both pipes at once: a full one would stop the command.
    let errors = std::thread::spawn(move || {
        let mut bytes = vec![];
        let _ = stderr.read_to_end(&mut bytes);
        bytes
    });
    let result = read_result(BufReader::new(stdout), report);
    let status = child.wait()?;
    let errors = errors.join().unwrap_or_default();
    ensure!(
        status.success(),
        "{}",
        String::from_utf8_lossy(&errors).trim()
    );
    Ok(serde_json::from_str(&result?)?)
}
fn packages(args: &[&str]) -> Result<Value> {
    helper("starter/packages.py", args, &Value::Null, &|_| ())
}
fn workspace(args: &[&str]) -> Result<Value> {
    helper("starter/workspace.py", args, &Value::Null, &|_| ())
}

pub struct App {
    cat: Catalog,
    apps: Value,
    source: String,
    releases: Vec<Value>,
    pub pending: Option<PathBuf>,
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
            pending: None,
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
            self.pending = Some(root.clone());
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
        #[cfg(not(windows))]
        python(&base()?)?;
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
    /// A command that may need the proxy password.
    fn download(&self, args: &[&str]) -> Result<Value> {
        let input = json!({"session":self.password});
        helper("starter/packages.py", args, &input, &|_| ())
    }
    pub fn run(&mut self, action: &str, d: &Value, report: &dyn Fn(Value)) -> Result<Value> {
        let path = Path::new(text(&d["path"]));
        let root = text(&d["path"]);
        let version = text(&d["ideVersion"]);
        let name = text(&d["name"]).trim();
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
                let mut result = self.list(self.pending.as_deref());
                result["manage"] = json!(self.pending.take().is_some());
                return Ok(result);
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
                let feed = if source.is_empty() {
                    self.download(&["catalog", ""])?
                } else {
                    apps::catalog(Path::new(source))?
                };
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
                self.apps = if self.source.is_empty() {
                    self.download(&["install", "", kind, version, digest])?
                } else {
                    let item = [kind, version, digest];
                    apps::install(&self.cat.home, Path::new(&self.source), &item)?
                };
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
            "proxy" => return Ok(json!({"proxy":self.download(&["proxy"])?})),
            "proxySave" | "proxyTest" => {
                let mut input = d.clone();
                input["session"] = json!(self.password);
                let proxy = helper("starter/packages.py", &[action], &input, &|_| ())?;
                if action == "proxySave" {
                    if proxy["session"] != true {
                        self.password.clear();
                    } else if !text(&d["password"]).is_empty() {
                        self.password = text(&d["password"]).into();
                    }
                }
                return Ok(json!({"proxy":proxy}));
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
                let dir = directory(Path::new(text(&d["parent"]).trim()))?.join(name);
                let mut args = vec![
                    "create",
                    dir.to_str().context("Некорректный путь")?,
                    "--hash-threads",
                    text(&d["hashThreads"]),
                ];
                if !text(&d["port"]).is_empty() {
                    args.extend(["--port", text(&d["port"])]);
                }
                if d["enabled"] == false {
                    args.push("--disable");
                }
                workspace(&args)?;
                self.cat.add(&dir, version)?;
                return Ok(self.list(Some(&dir)));
            }
            _ => {
                let index = self.cat.index(path).context("Выберите рабочую область.")?;
                match action {
                    "launch" => return self.launch(path),
                    "readSettings" => {
                        return Ok(json!({"settings":workspace(&["settings",root])?}))
                    }
                    "analyzer" => return Ok(json!({"analyzer":workspace(&["analyzer",root])?})),
                    "analyzerInstall" => {
                        let args = ["analyzer", root, "--install"];
                        let input = json!({"session":self.password});
                        let status = helper("starter/workspace.py", &args, &input, report)?;
                        return Ok(json!({"analyzer":status}));
                    }
                    "settings" => {
                        workspace(&[
                            "settings",
                            root,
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
                        let mut next = self.cat.entries.clone();
                        next[index]["name"] = json!(name);
                        next[index]["pinned"] = json!(d["pinned"] == true);
                        next[index]["ideVersion"] = json!(version);
                        self.cat.save(next, || Ok(()))?;
                        return Ok(self.list(Some(path)));
                    }
                    "copyMcp" => {
                        self.apps = apps::list(&self.cat.home)?;
                        let exe = self
                            .ide(&self.cat.entries[index])
                            .context("Сначала установите IDE.")?;
                        let mut config = workspace(&["config", root])?;
                        let script = if cfg!(target_os = "macos") {
                            "../Resources/app/one-c/mcp.mjs"
                        } else {
                            "resources/app/one-c/mcp.mjs"
                        };
                        config["mcpServers"]["better-tools"]["args"][0] =
                            json!(dunce::canonicalize(exe.parent().unwrap().join(script))?);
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
                        if d["deleteFolder"] == true {
                            // Without Python the settings would outlive the folder, so check it first.
                            packages(&["list"])?;
                        }
                        let mut next = self.cat.entries.clone();
                        next.remove(index);
                        let home = self.cat.home.clone();
                        self.cat.save(next, || {
                            if d["deleteFolder"] == true {
                                catalog::delete(path, &home, &self.apps)?;
                                workspace(&["settings", root, "--forget"])?;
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
        assert!(run("online", json!({})).is_err());
        let local = run("local", json!({"picked":root})).unwrap();
        assert_eq!(local["info"]["releases"], json!([]));
        let error = run("uninstall", json!({"version":"1.2.3"})).unwrap_err();
        assert!(error.to_string().contains("не установлена"), "{error}");
        assert!(run("remove", json!({"path":root,"deleteFolder":true})).is_err());
        assert!(root.is_dir());
        run("remove", json!({"path":root})).unwrap();
        assert!(App::new(home).unwrap().cat.entries.is_empty());
    }
    #[test]
    fn progress_and_result() {
        let seen = std::cell::RefCell::new(vec![]);
        let output = "{\"progress\": {\"percent\": 1}}\r\n{\"progress\": {\"percent\": 2}}\n{\n  \"port\": 3\n}\n";
        let result = read_result(output.as_bytes(), &|v| seen.borrow_mut().push(v)).unwrap();
        assert_eq!(result, "{  \"port\": 3}");
        assert_eq!(seen.borrow().len(), 2);
        assert_eq!(seen.borrow()[1]["progress"]["percent"], 2);
    }

    #[cfg(unix)]
    mod unix {
        use super::super::*;
        use std::{fs, os::unix::fs::PermissionsExt};

        fn program(folder: &Path, name: &str, code: &str) -> PathBuf {
            let file = folder.join(name);
            fs::write(&file, format!("#!/bin/sh\n{code}\n")).unwrap();
            fs::set_permissions(&file, fs::Permissions::from_mode(0o755)).unwrap();
            file
        }
        fn start(code: &str) -> (Result<()>, Duration) {
            let begin = Instant::now();
            let log = tempfile::tempfile().unwrap();
            let mut command = Command::new("/bin/sh");
            command.args(["-c", code]);
            let result = start_ide(&mut command, Path::new("/IDE/chrome-sandbox"), &log);
            (result, begin.elapsed())
        }

        #[test]
        fn python_is_checked_in_its_working_folder() {
            let folder = tempfile::tempdir().unwrap();
            let base = tempfile::tempdir().unwrap();
            let path = folder.path().as_os_str();
            // Like pyenv: the version depends on the current folder.
            let file = program(folder.path(), "python3", "test -f .python-version");
            assert_eq!(find_python(path, base.path()), None);
            fs::write(base.path().join(".python-version"), "3.12").unwrap();
            assert_eq!(find_python(path, base.path()), Some(file));
        }
        #[test]
        fn waiting_has_a_limit() {
            let mut child = Command::new("sleep").arg("60").spawn().unwrap();
            let limit = Duration::from_millis(100);
            assert!(wait(&mut child, limit, || false).unwrap().is_none());
            child.kill().unwrap();
            let status = wait(&mut child, Duration::from_secs(60), || false).unwrap();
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
