use crate::catalog::{self, directory, Catalog};
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use std::{
    cmp::Reverse,
    env,
    io::{BufRead, BufReader, Read},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::{SystemTime, UNIX_EPOCH},
};

const VERSION: &str = env!("BT_VERSION");
fn text(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
fn parse(s: &str) -> Option<[u32; 3]> {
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
fn python() -> Result<PathBuf> {
    Ok("py".into())
}

/// The same search as in one-c/python.mjs.
#[cfg(not(windows))]
fn python() -> Result<PathBuf> {
    static FOUND: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
    if let Some(file) = FOUND.get() {
        return Ok(file.clone());
    }
    let path = env::var_os("PATH").unwrap_or_default();
    // Older distributions keep a separate python3.11 or later next to an outdated python3.
    for name in [
        "python3",
        "python3.14",
        "python3.13",
        "python3.12",
        "python3.11",
    ] {
        for folder in env::split_paths(&path) {
            let file = folder.join(name);
            // The Apple file is Python 3.9, or only an offer to install the developer tools.
            if !file.is_file()
                || (cfg!(target_os = "macos") && file == Path::new("/usr/bin/python3"))
            {
                continue;
            }
            let check = Command::new(&file)
                .args([
                    "-I",
                    "-c",
                    "import sys; sys.exit(sys.version_info < (3, 11))",
                ])
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            if check.is_ok_and(|status| status.success()) {
                return Ok(FOUND.get_or_init(|| file).clone());
            }
        }
    }
    bail!("Не найден Python 3.11 или новее. Установите его и запустите Better Tools снова.")
}

/// Without permission for user namespaces Chromium stops before the first window and nobody sees why.
#[cfg(target_os = "linux")]
fn check_sandbox(dir: &Path, child: &mut std::process::Child) -> Result<()> {
    use std::os::unix::fs::MetadataExt;
    let setting = |name: &str| {
        std::fs::read_to_string(Path::new("/proc/sys").join(name))
            .map(|s| s.trim().to_owned())
            .unwrap_or_default()
    };
    let restricted = setting("kernel/apparmor_restrict_unprivileged_userns") == "1"
        || setting("kernel/unprivileged_userns_clone") == "0"
        || setting("user/max_user_namespaces") == "0";
    let helper = dir.join("chrome-sandbox");
    let ready = helper
        .metadata()
        .is_ok_and(|m| m.uid() == 0 && m.mode() & 0o4000 != 0);
    if !restricted || ready {
        return Ok(());
    }
    // An AppArmor profile also gives the permission, so only an early failure counts.
    for _ in 0..40 {
        if let Some(status) = child.try_wait()? {
            ensure!(
                status.success(),
                "Система не разрешает IDE включить изоляцию окон (sandbox). Выполните в терминале \
                 и запустите IDE снова:\nsudo chown root:root '{0}' && sudo chmod 4755 '{0}'",
                helper.display()
            );
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    Ok(())
}

fn helper(script: &str, args: &[&str], report: &dyn Fn(Value)) -> Result<Value> {
    let bin = env::current_exe()?;
    let dir = bin.parent().context("Нет каталога приложения")?;
    let base = if cfg!(target_os = "macos") {
        dir.join("../Resources/app")
    } else {
        dir.join("resources/app")
    };
    let mut cmd = Command::new(python()?);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let mut child = cmd
        .args(["-I", "-B", "-X", "utf8"])
        .arg(base.join(script))
        .args(args)
        .current_dir(&base)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .context("Проверьте установку Python 3.11 или новее")?;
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
    helper("starter/packages.py", args, &|_| ())
}
fn workspace(args: &[&str]) -> Result<Value> {
    helper("starter/workspace.py", args, &|_| ())
}

pub struct App {
    cat: Catalog,
    apps: Value,
    source: String,
    releases: Vec<Value>,
    pub pending: Option<PathBuf>,
    pub exit: bool,
    clipboard: Option<arboard::Clipboard>,
}
impl App {
    pub fn new(home: PathBuf) -> Result<Self> {
        Ok(Self {
            cat: Catalog::load(home)?,
            apps: packages(&["list"])?,
            source: String::new(),
            releases: vec![],
            pending: None,
            exit: false,
            clipboard: None,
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
        self.apps = packages(&["list"])?;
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
        #[cfg(target_os = "linux")]
        check_sandbox(dir, &mut command.spawn()?)?;
        #[cfg(not(target_os = "linux"))]
        command.spawn()?;
        item["lastUsed"] = json!(SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis() as u64);
        next.insert(0, item);
        self.cat.save(next, || Ok(()))?;
        self.exit = true;
        Ok(json!({}))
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
                self.apps = packages(&["list"])?;
                return Ok(json!({"info":self.info(),"manage":true}));
            }
            "directory" => self.apps = packages(&["directory", text(&d["picked"])])?,
            "local" | "online" => {
                let source = if action == "online" {
                    ""
                } else {
                    text(&d["picked"])
                };
                let feed = packages(&["catalog", source])?;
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
                self.apps = packages(&[
                    "install",
                    &self.source,
                    text(&r["kind"]),
                    text(&r["version"]),
                    text(&r["digest"]),
                ])?;
                if r["kind"] == "starter" {
                    self.releases.retain(|r| r["kind"] == "ide");
                }
            }
            "uninstall" => self.apps = packages(&["remove", text(&d["version"])])?,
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
                        let status = helper("starter/workspace.py", &args, report)?;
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
                        self.apps = packages(&["list"])?;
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
    fn progress_and_result() {
        let seen = std::cell::RefCell::new(vec![]);
        let output = "{\"progress\": {\"percent\": 1}}\r\n{\"progress\": {\"percent\": 2}}\n{\n  \"port\": 3\n}\n";
        let result = read_result(output.as_bytes(), &|v| seen.borrow_mut().push(v)).unwrap();
        assert_eq!(result, "{  \"port\": 3}");
        assert_eq!(seen.borrow().len(), 2);
        assert_eq!(seen.borrow()[1]["progress"]["percent"], 2);
    }
}
