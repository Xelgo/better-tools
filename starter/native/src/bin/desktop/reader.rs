//! Keep the workspace server alive exactly as long as the native window.
use anyhow::{bail, ensure, Context, Result};
use serde_json::Value;
use std::{
    env, fs,
    io::{BufRead, BufReader, Read},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};

#[cfg(target_os = "linux")]
use std::os::unix::process::CommandExt;

pub fn hidden(program: &Path) -> Command {
    #[allow(unused_mut)]
    let mut command = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    command
}

fn candidates(home: &Path) -> Vec<PathBuf> {
    #[cfg(not(windows))]
    if let Some(exe) = env::var_os("ONEC_PYTHON").filter(|s| !s.is_empty()) {
        return vec![exe.into()];
    }
    let path = env::var_os("PATH").unwrap_or_default();
    let dirs: Vec<_> = env::split_paths(&path).filter(|p| p.is_absolute()).collect();
    let names: &[&str] = if cfg!(windows) {
        &["py.exe", "python.exe"]
    } else {
        &["python3", "python3.14", "python3.13", "python3.12", "python3.11"]
    };
    let mut files = Vec::new();
    for &name in names {
        for dir in &dirs {
            if name == "python.exe" && dir.file_name().is_some_and(|n| n.eq_ignore_ascii_case("WindowsApps")) {
                continue;
            }
            let file = dir.join(name);
            if cfg!(target_os = "macos") && file == Path::new("/usr/bin/python3") {
                continue;
            }
            if file.symlink_metadata().is_ok_and(|m| !m.is_dir()) {
                files.push(file);
            }
        }
    }
    let os = if cfg!(windows) { "win" } else if cfg!(target_os = "macos") { "mac" } else { "linux" };
    let arch = if cfg!(target_arch = "aarch64") { "arm64" } else { "x64" };
    let parent = home.join("tools/python").join(format!("{os}-{arch}"));
    if let Ok(name) = fs::read_to_string(parent.join("current")) {
        if !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b".-".contains(&b))
            && !name.starts_with('.')
        {
            let base = parent.join(name);
            let file = base.join(if cfg!(windows) { "python/python.exe" } else { "python/bin/python3" });
            if dunce::canonicalize(&file).is_ok_and(|f| f.starts_with(&base)) {
                files.push(file);
            }
        }
    }
    files
}

fn interpreter(home: &Path) -> Result<PathBuf> {
    probe_python(candidates(home), Duration::from_secs(15))
}

fn probe_python(files: Vec<PathBuf>, limit: Duration) -> Result<PathBuf> {
    // Ask py.exe for the real interpreter so the parent owns the process it must stop.
    let check = "import sys,sysconfig,_ctypes,_sqlite3; \
                 assert sys.version_info >= (3,11) and sys.maxsize > 2**32; \
                 sys.stdout.buffer.write(sys.executable.encode('utf8'))";
    let end = Instant::now() + limit;
    // A stuck launcher must leave time for a direct interpreter on PATH or in the profile.
    let direct = files.iter().any(|file| !file.ends_with("py.exe"));
    let mut timed_out = false;
    'files: for file in files {
        let launcher = file.ends_with("py.exe");
        let deadline = if launcher && direct { end - limit / 3 } else { end };
        let versions: &[&str] = if launcher {
            &["", "-3.14", "-3.13", "-3.12", "-3.11"]
        } else {
            &[""]
        };
        for version in versions {
            if Instant::now() >= deadline {
                timed_out = true;
                continue 'files;
            }
            let mut cmd = hidden(&file);
            if !version.is_empty() {
                cmd.arg(version);
            }
            let Ok(mut child) = cmd.env("PYTHON_MANAGER_AUTOMATIC_INSTALL", "false")
                .env_remove("PYLAUNCHER_ALLOW_INSTALL").env_remove("PYLAUNCHER_ALWAYS_INSTALL")
                .args(["-I", "-B", "-c", check])
                .stdin(Stdio::null()).stderr(Stdio::null()).stdout(Stdio::piped()).spawn()
            else { continue };
            loop {
                if let Some(status) = child.try_wait()? {
                    if status.success() {
                        let mut path = String::new();
                        child.stdout.take().unwrap().take(65536).read_to_string(&mut path)?;
                        let path = PathBuf::from(path);
                        if path.is_absolute() && path.is_file() {
                            return Ok(path);
                        }
                    }
                    break;
                }
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    timed_out = true;
                    continue 'files;
                }
                thread::sleep(Duration::from_millis(20));
            }
        }
    }
    if timed_out {
        bail!("Python не ответил за {} секунд.", limit.as_secs());
    }
    bail!("Установите Python 3.11 или новее в настройках стартера.");
}

#[cfg(all(test, unix))]
#[test]
fn stalled_launcher_leaves_time_for_direct_python() -> Result<()> {
    use std::os::unix::fs::PermissionsExt;

    let folder = tempfile::tempdir()?;
    let launcher = folder.path().join("py.exe");
    let direct = folder.path().join("python");
    fs::write(&launcher, "#!/bin/sh\nexec sleep 30\n")?;
    fs::write(&direct, "#!/bin/sh\nprintf %s \"$0\"\n")?;
    for file in [&launcher, &direct] {
        fs::set_permissions(file, fs::Permissions::from_mode(0o700))?;
    }
    let found = probe_python(vec![launcher.clone(), launcher, direct.clone()], Duration::from_secs(3))?;
    assert_eq!(found, direct);
    Ok(())
}

pub struct Reader {
    python: PathBuf,
    app: PathBuf,
    child: Option<Child>,
}

impl Reader {
    pub fn new(profile: &Path) -> Result<Self> {
        let exe = env::current_exe()?;
        let folder = exe.parent().context("Не найдена папка IDE")?;
        let app = if cfg!(target_os = "macos") {
            folder.join("../Resources/app/one-c")
        } else {
            folder.join("resources/app/one-c")
        };
        #[cfg(debug_assertions)]
        let app = env::var_os("BT_IDE_SOURCE").map(PathBuf::from).unwrap_or(app);
        ensure!(app.is_absolute(), "Укажите абсолютный путь к исходникам IDE.");
        ensure!(app.join("app.py").is_file(), "Не найден модуль чтения IDE.");
        let python = interpreter(&profile.join("one-c"))?;
        Ok(Self { python, app, child: None })
    }

    fn command(&self, script: &str) -> Command {
        let mut cmd = hidden(&self.python);
        cmd.args(["-I", "-B", "-X", "utf8"]).arg(self.app.join(script))
            .env("ONEC_PYTHON", &self.python)
            .stderr(Stdio::null()).stdout(Stdio::piped());
        let node = self.app.join("native").join(if cfg!(windows) { "node.exe" } else { "node" });
        if node.is_file() {
            cmd.env("ONEC_NODE", node);
        }
        cmd
    }

    pub fn locate(&self, file: &Path) -> Result<Value> {
        let output = self.command("desktop_file.py").arg(file).stdin(Stdio::null()).output()?;
        let target: Value = serde_json::from_slice(&output.stdout).context("Не удалось найти проект для файла")?;
        ensure!(target["workspaces"].is_null(), "Файл относится к нескольким областям. Откройте его в нужной области.");
        ensure!(target["root"].is_string(), "Не найден проект для открытия файла.");
        Ok(target)
    }

    pub fn start(&mut self, root: &Path, debug: impl Fn(bool) + Send + 'static) -> Result<String> {
        let mut command = self.command("app.py");
        #[cfg(target_os = "linux")]
        command.process_group(0);
        let mut child = command.args(["--native", "--stdio-parent"]).arg(root)
            .stdin(Stdio::piped()).spawn()?;
        let output = child.stdout.take().unwrap();
        self.child = Some(child);
        let (tx, rx) = mpsc::channel();
        thread::spawn(move || {
            let mut lines = BufReader::new(output).lines();
            let _ = tx.send(lines.next());
            // Only fixed notifications travel over stdout. Source and debug values stay in the API.
            for line in lines {
                match line.as_deref() {
                    Ok("debug stopped") => debug(false),
                    Ok("debug error") => debug(true),
                    Ok(_) => {}
                    Err(_) => break,
                }
            }
        });
        let url = rx.recv_timeout(Duration::from_secs(60))?
            .context("Сервер IDE завершился при запуске")??;
        if let Some(error) = url.strip_prefix("error: ") {
            bail!("{error}");
        }
        ensure!(port(&url).is_some(), "Некорректный адрес сервера IDE.");
        Ok(url)
    }

    pub fn stopped(&mut self) -> bool {
        self.child.as_mut().is_some_and(|c| c.try_wait().ok().flatten().is_some())
    }
}

pub fn port(url: &str) -> Option<u16> {
    url.strip_prefix("http://127.0.0.1:")?.strip_suffix('/')?
        .parse::<u16>().ok().filter(|p| *p > 0)
}

fn stop_child(child: &mut Child, timeout: Duration) {
    drop(child.stdin.take());
    let deadline = Instant::now() + timeout;
    while child.try_wait().is_ok_and(|status| status.is_none()) {
        if Instant::now() >= deadline {
            force_stop(child);
            let _ = child.wait();
            break;
        }
        thread::sleep(Duration::from_millis(40));
    }
}

fn force_stop(child: &mut Child) {
    #[cfg(target_os = "linux")]
    if let Ok(group) = libc::pid_t::try_from(child.id()) {
        // This unreaped child started as the leader of a new process group.
        // Interactive 1C clients start outside it.
        if group > 1 && unsafe { libc::killpg(group, libc::SIGKILL) } == 0 {
            return;
        }
    }
    let _ = child.kill();
}

impl Drop for Reader {
    fn drop(&mut self) {
        if let Some(mut child) = self.child.take() {
            stop_child(&mut child, Duration::from_secs(8));
        }
    }
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;
    use std::{fs::File, os::fd::AsRawFd};

    #[test]
    fn timeout_stops_reader_group_and_releases_agent_lock() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let lock = temp.path().join("agent.lock");
        let code = r#"
import fcntl, os, sys, time
if os.fork() == 0:
    with open(sys.argv[1], "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        print("locked", flush=True)
        time.sleep(6)
    os._exit(0)
os.wait()
"#;
        let mut child = Command::new("python3").args(["-B", "-c", code]).arg(&lock)
            .process_group(0).stdout(Stdio::piped()).spawn()?;
        let mut stdout = BufReader::new(child.stdout.take().unwrap());
        let mut ready = String::new();
        stdout.read_line(&mut ready)?;
        assert_eq!(ready.trim(), "locked");
        let handle = File::open(lock)?;
        let try_lock = || unsafe { libc::flock(handle.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0;
        assert!(!try_lock());
        stop_child(&mut child, Duration::ZERO);
        let deadline = Instant::now() + Duration::from_secs(2);
        while !try_lock() {
            assert!(Instant::now() < deadline, "Agent still holds the lock after reader shutdown");
            thread::sleep(Duration::from_millis(20));
        }
        Ok(())
    }
}
