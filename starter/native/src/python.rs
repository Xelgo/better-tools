//! Python for the IDE and for the helper scripts. The same choice as in one-c/python.mjs.
use crate::app::parse;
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
// Older distributions keep a separate python3.11 or later next to an outdated python3.
const NAMES: &[&str] = if cfg!(windows) {
    &["py.exe"]
} else {
    &[
        "python3",
        "python3.14",
        "python3.13",
        "python3.12",
        "python3.11",
    ]
};
/// The IDE cannot work without them, but the user or a distribution can leave them out.
/// Tkinter shows the dialogs for files in Windows.
const MODULES: &str = if cfg!(windows) {
    "_ctypes _sqlite3 _tkinter"
} else {
    "_ctypes _sqlite3"
};
// Bytes, because the encoding of the output depends on the system.
const CODE: &str = "import sys; from importlib.util import find_spec; \
                    lost = ' '.join(n[1:] for n in 'MODULES'.split() if not find_spec(n)); \
                    sys.stdout.buffer.write(('%d.%d.%d\\n%s\\n%s' % \
                    (*sys.version_info[:3], lost, sys.executable)).encode('utf8', 'replace'))";
/// `py` has found no Python: RC_NO_PYTHON and RC_NO_PYTHON_AT_ALL of the launcher,
/// ERROR_NO_MATCHING_INSTALL, ERROR_NO_INSTALLS and ERROR_AUTO_INSTALL_DISABLED of the install manager.
const NO_PYTHON: [u32; 5] = [103, 112, 0xA000_0004, 0xA000_0005, 0xA000_0006];

pub struct Python {
    pub program: PathBuf,
    path: String,
    version: String,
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

/// Never lets `py` download Python without consent.
pub fn command(program: &Path) -> Command {
    let mut command = hidden(program);
    command
        .env("PYTHON_MANAGER_AUTOMATIC_INSTALL", "false")
        .env_remove("PYLAUNCHER_ALLOW_INSTALL")
        .env_remove("PYLAUNCHER_ALWAYS_INSTALL");
    command
}

/// The IDE takes this file without a search. In Windows it always takes `py`.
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
    let files = NAMES
        .iter()
        .flat_map(|name| folders.iter().map(move |f| f.join(name)));
    // `py` from the Microsoft Store is a special link: only its own metadata can be read.
    let mut files = files.filter(|p| p.symlink_metadata().is_ok_and(|m| !m.is_dir()));
    if cfg!(windows) {
        return files.next().into_iter().collect();
    }
    // The Apple file is Python 3.9, or only an offer to install the developer tools.
    files
        .filter(|p| cfg!(not(target_os = "macos")) || p != Path::new("/usr/bin/python3"))
        .collect()
}

#[cfg(windows)]
pub fn has_launcher() -> bool {
    !candidates().is_empty()
}

/// Err holds what is wrong on the first line and what to do on the second one.
fn check(program: PathBuf, folder: &Path) -> Result<Python> {
    let broken = || format!("Найденный Python не запускается.\n{}", repair(&program));
    let mut child = command(&program)
        .args(["-I", "-c", &CODE.replace("MODULES", MODULES)])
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
            "Python не ответил за {} секунд.\n{}",
            LIMIT.as_secs(),
            repair(&program)
        );
    };
    if cfg!(windows)
        && status
            .code()
            .is_some_and(|c| NO_PYTHON.contains(&(c as u32)))
    {
        return Err(missing("Команда py есть, но Python для неё не найден."));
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
        let text = format!("Найден Python {version}, нужен 3.11 или новее.");
        return Err(missing(&text));
    }
    if !lost.is_empty() {
        let text = format!("В Python {version} не хватает модулей: {lost}.");
        #[cfg(windows)]
        if !crate::setup::newer(version) {
            bail!("{text}\nПереустановите этот Python со всеми компонентами: {path}");
        }
        return Err(missing(&text));
    }
    Ok(Python {
        path: if cfg!(windows) {
            path.into()
        } else {
            program.to_string_lossy().into()
        },
        version: version.into(),
        program,
    })
}

fn missing(text: &str) -> Error {
    let text = format!("{text}\n{}", other());
    if variable().is_some() {
        return Error::msg(text);
    }
    Missing(text).into()
}
fn install() -> &'static str {
    if cfg!(windows) {
        "Установите Python с https://www.python.org/downloads/windows/ и перезапустите стартер."
    } else if cfg!(target_os = "macos") {
        "Установите Python с https://www.python.org/downloads/macos/ или командой: brew install python"
    } else {
        "Выполните в терминале: sudo apt install python3 (в Ubuntu 22.04: sudo apt install python3.11)"
    }
}
/// A new Python does not help while this setting of `py` chooses another one.
fn variable() -> Option<&'static str> {
    ["PY_PYTHON", "PY_PYTHON3", "PYTHON_MANAGER_DEFAULT"]
        .into_iter()
        .find(|name| cfg!(windows) && env::var_os(name).is_some_and(|v| !v.is_empty()))
}
fn other() -> String {
    if chosen().is_some() {
        return "Укажите другой Python в переменной ONEC_PYTHON.".into();
    }
    if cfg!(not(windows)) {
        return install().into();
    }
    match variable() {
        Some(name) => format!("Версию задаёт переменная {name}: измените или удалите её."),
        None => obstacle().unwrap_or_else(|| {
            format!(
                "{} Если он уже установлен, проверьте файл py.ini.",
                install()
            )
        }),
    }
}
fn obstacle() -> Option<String> {
    #[cfg(windows)]
    return crate::setup::obstacle();
    #[cfg(not(windows))]
    None
}
fn repair(program: &Path) -> String {
    format!(
        "Переустановите его или проверьте файл {}",
        program.display()
    )
}

/// `folder` is the one where Python will work: pyenv chooses a version by the files in it.
pub fn find(folder: &Path) -> Result<Python> {
    let mut problem = None;
    for file in candidates() {
        match check(file, folder) {
            Ok(python) => return Ok(python),
            Err(e) => problem = problem.or(Some(e)),
        }
    }
    match problem {
        Some(e) => Err(e),
        None => {
            let advice = obstacle().unwrap_or_else(|| install().into());
            let text = format!("Не найден Python 3.11 или новее.\n{advice}");
            Err(Missing(text).into())
        }
    }
}

/// The line in the window.
pub fn status(folder: &Path) -> Value {
    match find(folder) {
        Ok(python) => json!({"state":"installed","status":python.version,"note":python.path}),
        Err(e) => problem(&e),
    }
}

/// `install` is there when the starter can install a suitable Python after the consent of the user.
pub fn problem(error: &Error) -> Value {
    let text = error.to_string();
    let (status, note) = text.split_once('\n').unwrap_or((&text, ""));
    #[allow(unused_mut)]
    let mut result = json!({"state":"error","status":status,"note":note});
    #[cfg(windows)]
    if let Some(offer) = crate::setup::offer(error) {
        result["install"] = offer;
    }
    result
}
