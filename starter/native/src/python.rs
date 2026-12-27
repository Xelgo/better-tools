//! Python for the IDE. The starter itself works without it. The same choice as in one-c/python.mjs.
use crate::{app::parse, setup};
use anyhow::{bail, Context, Error, Result};
use serde_json::{json, Value};
use std::{
    env, fmt,
    io::Read,
    path::{Path, PathBuf},
    process::{Child, Command, ExitStatus, Stdio},
    time::{Duration, Instant},
};

const LIMIT: Duration = Duration::from_secs(15);
/// The next choice when plain `python3` or `py` gives no suitable Python. Older distributions keep a separate
/// python3.11 or later. In Windows PY_PYTHON takes such a line: py.ini or a variable of the user can choose
/// an old Python, and `py` of Python 3.9 and older compares versions as text, so 3.9 is newer than 3.14 for it.
pub const LINES: [&str; 4] = ["3.14", "3.13", "3.12", "3.11"];
/// The IDE cannot work without them, but the user or a distribution can leave them out.
const MODULES: &str = "_ctypes _sqlite3";
// Bytes, because the encoding of the output depends on the system.
const CODE: &str = "import os, sys, sysconfig; from importlib.util import find_spec; \
                    cpu = sysconfig.get_platform() if os.name == 'nt' else os.uname().machine; \
                    compatible = sys.maxsize > 2**32 and cpu in TARGETS; \
                    lost = ' '.join(n[1:] for n in 'MODULES'.split() if not find_spec(n)); \
                    lost = lost if compatible else 'architecture'; \
                    sys.stdout.buffer.write(('%d.%d.%d\\n%s\\n%s' % \
                    (*sys.version_info[:3], lost, sys.executable)).encode('utf8', 'replace'))";
/// `py` has found no Python: RC_NO_PYTHON and RC_NO_PYTHON_AT_ALL of the launcher,
/// ERROR_NO_MATCHING_INSTALL, ERROR_NO_INSTALLS and ERROR_AUTO_INSTALL_DISABLED of the install manager.
const NO_PYTHON: [u32; 5] = [103, 112, 0xA000_0004, 0xA000_0005, 0xA000_0006];

pub struct Python {
    /// Only for `py`, when its own choice is not suitable.
    pub line: Option<&'static str>,
    pub path: String,
    /// A copy from the profile or python.exe without py. Older Windows IDEs require py.
    pub direct: bool,
    pub version: String,
    pub update: bool,
}

/// Python that the starter can install next to the present ones would help.
#[derive(Debug)]
pub struct Missing(String);
impl fmt::Display for Missing {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for Missing {}

/// macOS gives programs opened from Finder a short PATH without Homebrew and python.org.
/// In Windows a running program does not see the folder that the installer of Python has added.
#[cfg(not(target_os = "linux"))]
pub fn extend_path() {
    #[cfg(windows)]
    let extra = {
        let local = PathBuf::from(env::var_os("LOCALAPPDATA").unwrap_or_default());
        let folders = [local.join(r"Programs\Python\Launcher")];
        folders
            .into_iter()
            .filter(|folder| folder.join("py.exe").is_file())
    };
    #[cfg(target_os = "macos")]
    let extra = [
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/Library/Frameworks/Python.framework/Versions/Current/bin",
    ]
    .map(PathBuf::from);
    // Package tests run the release binary. Only replace the extra search folders,
    // never the release metadata or the installed interpreter in the profile.
    #[cfg(target_os = "macos")]
    let extra = match env::var_os("BT_TEST_PYTHON_DIRS") {
        Some(path) => env::split_paths(&path).filter(|p| p.is_absolute()).collect::<Vec<_>>(),
        None => extra.to_vec(),
    };
    let mut folders: Vec<_> = env::split_paths(&env::var_os("PATH").unwrap_or_default()).collect();
    for folder in extra {
        if !folders.contains(&folder) {
            folders.push(folder);
        }
    }
    if let Ok(path) = env::join_paths(folders) {
        env::set_var("PATH", path);
    }
}

/// Waits for the end of the process, but not after `ready` and not longer than `limit`.
/// None means that the process is still running.
pub fn wait(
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

/// Opens no console.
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

/// `py` of this command and of its children starts the found Python. For the user nothing changes.
pub fn select(command: &mut Command, line: Option<&str>) {
    if let Some(line) = line {
        command
            .env("PY_PYTHON", line)
            .env("PYTHON_MANAGER_DEFAULT", line)
            // An active environment is stronger than these variables.
            .env_remove("VIRTUAL_ENV");
    }
}

/// Never lets `py` download Python without consent.
fn command(program: &Path, line: Option<&str>) -> Command {
    let mut command = hidden(program);
    command
        .env("PYTHON_MANAGER_AUTOMATIC_INSTALL", "false")
        .env_remove("PYLAUNCHER_ALLOW_INSTALL")
        .env_remove("PYLAUNCHER_ALWAYS_INSTALL");
    select(&mut command, line);
    command
}

/// The IDE takes this file without a search on Unix.
fn chosen() -> Option<PathBuf> {
    let file = env::var_os("ONEC_PYTHON").filter(|p| !p.is_empty() && cfg!(not(windows)));
    file.map(PathBuf::from)
}

fn candidates() -> Vec<PathBuf> {
    if let Some(file) = chosen() {
        return vec![file];
    }
    let path = env::var_os("PATH").unwrap_or_default();
    let folders: Vec<_> = env::split_paths(&path)
        .filter(|p| p.is_absolute())
        .collect();
    let names = if cfg!(windows) {
        vec!["py.exe".into()]
    } else {
        let mut names = vec!["python3".to_owned()];
        names.extend(LINES.map(|line| format!("python{line}")));
        names
    };
    let files = names
        .iter()
        .flat_map(|name| folders.iter().map(move |f| f.join(name)));
    // `py` from the Microsoft Store is a special link: only its own metadata can be read.
    let mut files = files.filter(|p| p.symlink_metadata().is_ok_and(|m| !m.is_dir()));
    if cfg!(windows) {
        let mut found: Vec<_> = files.next().into_iter().collect();
        // The WindowsApps alias opens the Store when Python is absent.
        found.extend(folders.iter()
            .filter(|f| !f.file_name().is_some_and(|n| n.eq_ignore_ascii_case("WindowsApps")))
            .map(|f| f.join("python.exe"))
            .filter(|p| p.is_file()));
        return found;
    }
    // The Apple file is Python 3.9, or only an offer to install the developer tools.
    files
        .filter(|p| cfg!(not(target_os = "macos")) || p != Path::new("/usr/bin/python3"))
        .collect()
}

/// Err holds what is wrong on the first line and what to do on the second one.
pub fn check(program: PathBuf, line: Option<&'static str>, folder: &Path) -> Result<Python> {
    let broken = || tr!("Найденный Python не запускается.\n{repair}", { repair: repair(&program) });
    let targets = match env::consts::ARCH {
        "x86_64" => "('x86_64', 'win-amd64')",
        "aarch64" => "('arm64', 'aarch64', 'win-arm64')",
        _ => "(cpu,)",
    };
    let code = CODE.replace("MODULES", MODULES).replace("TARGETS", targets);
    let mut child = command(&program, line)
        .args(["-I", "-c", &code])
        .current_dir(folder)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .with_context(broken)?;
    let Some(status) = wait(&mut child, LIMIT, || false)? else {
        child.kill()?;
        child.wait()?;
        bail!(
            tr!("Python не ответил за {seconds} секунд.\n{repair}", { seconds: LIMIT.as_secs(), repair: repair(&program) })
        );
    };
    if cfg!(windows) && status.code().is_some_and(|c| NO_PYTHON.contains(&(c as u32))) {
        return Err(missing(tr!("Команда py есть, но Python для неё не найден.")));
    }
    let mut bytes = vec![];
    child
        .stdout
        .take()
        .with_context(broken)?
        .read_to_end(&mut bytes)?;
    let output = String::from_utf8_lossy(&bytes);
    let mut lines = output.splitn(3, '\n');
    let [version, lost, path] = [(); 3].map(|()| lines.next().unwrap_or(""));
    if !status.success() || parse(version).is_none() || path.is_empty() {
        bail!(broken());
    }
    if parse(version) < Some([3, 11, 0]) {
        let text = tr!("Найден Python {version}, нужен 3.11 или новее.", { version: version });
        return Err(missing(&text));
    }
    if lost == "architecture" {
        return Err(missing(tr!("Архитектура Python не подходит для этой IDE.")));
    }
    if !lost.is_empty() {
        let text = tr!("В Python {version} не хватает модулей: {lost}.", { version: version, lost: lost });
        return Err(missing(&text));
    }
    Ok(Python {
        direct: cfg!(windows) && program.ends_with("python.exe"),
        path: if cfg!(windows) {
            path.into()
        } else {
            program.to_string_lossy().into()
        },
        version: version.into(),
        update: false,
        line,
    })
}

fn missing(text: &str) -> Error {
    if chosen().is_some() {
        return anyhow::anyhow!(tr!("{text}\nУкажите другой Python в переменной ONEC_PYTHON.", { text: text }));
    }
    let note = if setup::offer().is_some() {
        tr!("Стартер может установить Python без прав администратора.")
    } else {
        tr!("Установите Python 3.11 или новее вручную.")
    };
    Missing(format!("{text}\n{note}")).into()
}
fn repair(program: &Path) -> String {
    let file = program.display();
    if cfg!(windows) {
        return tr!("Переустановите Python: \"Параметры\" → \"Приложения\". Его запускает файл {file}", { file: file });
    }
    tr!("Переустановите его или проверьте файл {file}", { file: file })
}

/// `folder` is the one where Python will work: pyenv chooses a version by the files in it.
pub fn find(home: &Path, folder: &Path) -> Result<Python> {
    let mut problem = None;
    let start = Instant::now();
    let lines = LINES.map(Some);
    for file in candidates() {
        let launcher = cfg!(windows) && file.file_name().is_some_and(|n| n == "py.exe");
        let lines = if launcher { &lines[..] } else { &[] };
        for line in [None].iter().chain(lines) {
            match check(file.clone(), *line, folder) {
                Ok(python) => return Ok(python),
                Err(e) => problem = problem.or(Some(e)),
            }
            // `py` that hangs once would hang every time.
            if start.elapsed() > LIMIT {
                break;
            }
        }
    }
    if chosen().is_none() {
        if let Some(found) = setup::installed(home, folder) {
            return Ok(found);
        }
        if let Some(e) = problem {
            return Err(Missing(e.to_string()).into());
        }
    }
    match problem {
        Some(e) => Err(e),
        None => Err(missing(tr!("Не найден Python 3.11 или новее."))),
    }
}

/// The line in the window.
pub fn status(home: &Path, folder: &Path) -> Value {
    match find(home, folder) {
        Ok(python) => {
            let mut result = json!({"state":"installed","status":python.version,"note":python.path});
            if python.update {
                result["install"] = json!(setup::offer());
            }
            result
        }
        Err(e) => problem(&e),
    }
}

/// `install` is there when the starter can install a suitable Python after the consent of the user.
pub fn problem(error: &Error) -> Value {
    let text = error.to_string();
    let (status, note) = text.split_once('\n').unwrap_or((&text, ""));
    let mut result = json!({"state":"error","status":status,"note":note});
    if error.is::<Missing>() {
        if let Some(offer) = setup::offer() {
            result["install"] = offer;
        }
    }
    result
}
