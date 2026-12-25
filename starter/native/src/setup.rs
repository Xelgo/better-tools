//! Installs Python for the IDE in Windows with the official installer. Nothing is downloaded before the user agrees.
use crate::{
    apps::at,
    curl,
    download::{aside, check, last_stage, progress, receive},
    proxy, python,
    winhttp::wide,
};
use anyhow::{anyhow, bail, ensure, Context, Error, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::{self, Read},
    os::windows::fs::OpenOptionsExt,
    path::Path,
    process::Command,
    ptr::null_mut,
};
use tempfile::TempDir;
use windows_sys::Win32::{
    Storage::FileSystem::FILE_SHARE_READ, System::Registry::*, UI::Shell::IsUserAnAdmin,
};

const FORBIDDEN: &str = "Windows не разрешает устанавливать программы без администратора. \
                         Попросите его установить Python 3.11 или новее с командой py для всех пользователей.";
const MANUALLY: &str =
    "Python можно установить и вручную с https://www.python.org/downloads/windows/";
/// PATH gets only the folder of `py`, which the IDE needs.
const OPTIONS: [&str; 8] = [
    "/passive",
    // Without this option `/passive` lets the installer restart the computer without a question.
    "/norestart",
    "InstallAllUsers=0",
    // Without this option the installer asks for an administrator.
    "InstallLauncherAllUsers=0",
    "Include_test=0",
    "Include_doc=0",
    "AssociateFiles=0",
    "PrependPath=0",
];

/// A new version of Python needs a new release of the starter.
struct Installer {
    version: String,
    size: u64,
    digest: String,
}

fn installer() -> Installer {
    // Tests have a file of their own. A released program does not contain this branch.
    #[cfg(debug_assertions)]
    if let Ok(text) = std::env::var("BT_TEST_PYTHON") {
        let mut parts = text.split(' ').map(String::from);
        let mut next = || parts.next().unwrap();
        return Installer {
            version: next(),
            size: next().parse().unwrap(),
            digest: next(),
        };
    }
    Installer {
        version: "3.14.11".into(),
        size: 33_396_784,
        digest: "6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae".into(),
    }
}

impl Installer {
    /// The installer replaces every Python of the same line: 3.14 for 3.14.11.
    fn line(&self) -> &str {
        self.version.rsplit_once('.').map_or("", |(line, _)| line)
    }

    /// Keep the result until the start: nobody can change or replace the file while it is open here.
    fn check(&self, file: &Path) -> Result<File> {
        let failed = || at("Не удалось прочитать", file);
        let mut options = File::options();
        let opened = options.read(true).share_mode(FILE_SHARE_READ).open(file);
        let mut opened = opened.with_context(failed)?;
        let mut hash = Sha256::new();
        io::copy(&mut opened, &mut hash).with_context(failed)?;
        ensure!(
            format!("{:x}", hash.finalize()) == self.digest,
            "Скачанный установщик Python не прошёл проверку SHA-256 и не запущен. \
             Возможно, загрузка прервалась или файл изменил прокси. Повторите попытку.\n{MANUALLY}"
        );
        Ok(opened)
    }
}

/// Reads a value into the buffer.
fn registry<T>(root: HKEY, key: &str, name: &str, kind: u32, data: &mut [T]) -> bool {
    let mut size = size_of_val(data) as u32;
    let (key, name) = (wide(key), wide(name));
    let start = data.as_mut_ptr().cast();
    // The system writes no more than `size` bytes.
    unsafe {
        RegGetValueW(
            root,
            key.as_ptr(),
            name.as_ptr(),
            kind,
            null_mut(),
            start,
            &mut size,
        ) == 0
    }
}

fn text(root: HKEY, key: &str, name: &str) -> Option<String> {
    let mut data = [0u16; 1024];
    let found = registry(root, key, name, RRF_RT_REG_SZ, &mut data);
    let size = data.iter().position(|c| *c == 0)?;
    found.then(|| String::from_utf16_lossy(&data[..size]))
}

/// Of the computer. Windows on ARM tells a program for x64 that the processor is x64 too.
pub fn processor() -> Option<String> {
    let key = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment";
    text(HKEY_LOCAL_MACHINE, key, "PROCESSOR_ARCHITECTURE")
}

/// Windows Installer refuses programs for one user. Without a policy only Windows Server does it.
fn refuses(policy: Option<u32>, server: bool, administrator: bool) -> bool {
    match policy {
        Some(0) => false,
        None => server && !administrator,
        Some(1) => !administrator,
        Some(_) => true,
    }
}

fn forbidden() -> bool {
    let read = |name| {
        let mut value = [0u32];
        let key = r"Software\Policies\Microsoft\Windows\Installer";
        registry(HKEY_LOCAL_MACHINE, key, name, RRF_RT_REG_DWORD, &mut value).then_some(value[0])
    };
    let key = r"SYSTEM\CurrentControlSet\Control\ProductOptions";
    let product = text(HKEY_LOCAL_MACHINE, key, "ProductType").unwrap_or("WinNT".into());
    let administrator = unsafe { IsUserAnAdmin() != 0 };
    refuses(read("DisableMSI"), product != "WinNT", administrator)
        || read("DisableUserInstalls") == Some(1)
}

/// This line of Python is already here, for this user or for everybody.
fn present(line: &str) -> bool {
    let key = format!(r"Software\Python\PythonCore\{line}\InstallPath");
    [HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE]
        .iter()
        .filter_map(|root| text(*root, &key, ""))
        .any(|folder| Path::new(&folder).join("python.exe").is_file())
}

/// Why the starter does not install Python itself, and what to do.
pub fn obstacle() -> Option<String> {
    if forbidden() {
        return Some(FORBIDDEN.into());
    }
    let installer = installer();
    let line = installer.line();
    present(line).then(|| {
        format!(
            "Python {line} уже установлен, но команда py его не запускает. Откройте \"Параметры\" → \"Приложения\" → \
             Python {line} → \"Изменить\" и включите py launcher. Если он уже включён, переустановите Python {line}."
        )
    })
}

/// Our Python would take the place of this one.
pub fn replaces(version: &str) -> bool {
    version.rsplit_once('.').map(|(line, _)| line) == Some(installer().line())
}

/// What the window tells before the user agrees.
pub fn offer(problem: &Error) -> Option<Value> {
    let installer = installer();
    let helps = problem.is::<python::Missing>() && obstacle().is_none();
    helps.then(|| json!({"version":installer.version,"size":installer.size}))
}

/// The network texts are about GitHub.
fn explain(error: Error) -> Error {
    let text = format!("{error:#}")
        .replace("GitHub", "python.org")
        .replace(
            ", укажите прокси или выберите \"Из папки…\"",
            " или укажите прокси: \"Настройки\" → \"Прокси\"",
        );
    anyhow!("{text}\n{MANUALLY}")
}

/// What the installer or Windows says. None is a success, maybe after a restart.
fn failure(code: u32, log: &Path) -> Option<String> {
    // The installer writes some codes as HRESULT.
    let code = if code >> 16 == 0x8007 {
        code & 0xFFFF
    } else {
        code
    };
    Some(match code {
        0 | 1641 | 3010 => return None,
        1223 | 1602 => "Установка Python отменена.".into(),
        // Windows Installer, AppLocker and App Control.
        1625 | 1260 | 4551 => FORBIDDEN.into(),
        1618 => "Windows сейчас устанавливает другую программу. Дождитесь её окончания и повторите попытку.".into(),
        _ => format!(
            "Установщик Python завершился с ошибкой {code}. Подробности в журнале {}\n{MANUALLY}",
            log.display()
        ),
    })
}

/// After a successful installation Python must work. Otherwise says what to do.
fn finish(code: u32, found: Result<python::Python>) -> Result<()> {
    match found {
        Ok(_) => Ok(()),
        Err(_) if matches!(code, 1641 | 3010) => bail!(
            "Чтобы закончить установку Python, перезагрузите компьютер и запустите стартер снова."
        ),
        Err(e) => bail!("Python установлен, но команда py его не запускает.\n{e:#}"),
    }
}

/// Only this user can write here, even if the profile of the starter is in a shared folder:
/// Windows would load a foreign library from the folder of the installer.
fn place() -> Result<TempDir> {
    let local = dirs::data_local_dir().context("Не найдена папка AppData")?;
    let temp = local.join("Temp");
    let failed = || at("Не удалось создать папку в", &temp);
    fs::create_dir_all(&temp).with_context(failed)?;
    let mut folder = tempfile::Builder::new();
    folder.prefix("better-tools-python-");
    folder.tempdir_in(&temp).with_context(failed)
}

/// `folder` is the one where Python will work.
pub fn run(home: &Path, session: &str, folder: &Path, report: &dyn Fn(Value)) -> Result<()> {
    let Err(problem) = python::find(folder) else {
        return Ok(());
    };
    if offer(&problem).is_none() {
        return Err(problem);
    }
    let route = proxy::saved_route(home, session)?;
    let place = place()?;
    let log = place.path().join("install.log");
    let code = install(place.path(), &log, &route, report)?;
    if let Some(text) = failure(code, &log) {
        // The folder stays only for the journal that the text names.
        if text.contains(&*log.to_string_lossy()) {
            let _ = place.keep();
        }
        bail!(text);
    }
    drop(place);
    python::extend_path();
    finish(code, python::find(folder))
}

/// Returns the exit code of the installer.
fn install(place: &Path, log: &Path, route: &proxy::Route, report: &dyn Fn(Value)) -> Result<u32> {
    let installer = installer();
    let name = format!("python-{}-amd64.exe", installer.version);
    let url = format!(
        "https://www.python.org/ftp/python/{}/{name}",
        installer.version
    );
    let file = place.join(name);
    report(progress("Соединяемся с python.org…", 0, 0));
    let route = route.clone();
    let reply = aside(move || curl::open(&url, "*/*", "30", &route))?.map_err(explain)?;
    ensure!(
        reply.status == 200,
        "python.org ответил ошибкой HTTP {}. Повторите попытку позже.\n{MANUALLY}",
        reply.status
    );
    let target = File::create_new(&file).with_context(|| at("Не удалось записать", &file))?;
    receive(
        // One extra byte is enough to fail the check.
        reply.take(installer.size + 1),
        |e| explain(e.into()),
        target,
        ("Скачиваем Python…", installer.size),
        report,
    )?;
    let checked = installer.check(&file)?;
    check()?;
    report(last_stage(
        "Устанавливаем Python. Отменить можно в окне установщика.",
    ));
    // The present `py` starts the new Python too, an old one with PY_PYTHON, so it stays as it is.
    let launcher = format!("Include_launcher={}", u8::from(!python::has_launcher()));
    let mut command = Command::new(&file);
    let command = command.args(OPTIONS).arg(launcher).arg("/log").arg(log);
    let status = command.current_dir(place).status();
    drop(checked);
    let _ = fs::remove_file(&file);
    match status {
        Ok(status) => Ok(status.code().unwrap_or(-1) as u32),
        Err(e) if matches!(e.raw_os_error(), Some(1260 | 4551)) => bail!(FORBIDDEN),
        Err(e) => Err(e).with_context(|| {
            format!("Не удалось запустить установщик Python. {MANUALLY}\nПричина")
        }),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codes() {
        let log = Path::new(r"C:\log");
        for code in [0, 1641, 3010, 0x8007_0BC2] {
            assert_eq!(failure(code, log), None);
        }
        for (code, text) in [
            (1602, "отменена"),
            (0x8007_0642, "отменена"),
            (1625, "администратор"),
            (0x8007_04EC, "администратор"),
            (1618, "другую программу"),
            (1603, r"ошибкой 1603. Подробности в журнале C:\log"),
        ] {
            let failure = failure(code, log).unwrap();
            assert!(failure.contains(text), "{code}: {failure}");
        }
        let missing = || Err(anyhow!("Не найден"));
        let error = finish(3010, missing()).err().unwrap().to_string();
        assert!(error.contains("перезагрузите"), "{error}");
        let error = finish(0, missing()).err().unwrap().to_string();
        assert!(error.contains("Python установлен") && error.contains("Не найден"));
    }

    #[test]
    fn new_python_is_searched() {
        assert!(python::LINES.contains(&installer().line()));
    }

    #[test]
    fn who_may_install() {
        for (policy, server, administrator, refused) in [
            (None, false, false, false),
            (None, true, false, true),
            (None, true, true, false),
            (Some(0), true, false, false),
            (Some(1), false, false, true),
            (Some(1), false, true, false),
            (Some(2), false, true, true),
        ] {
            let result = refuses(policy, server, administrator);
            assert_eq!(result, refused, "{policy:?} {server} {administrator}");
        }
    }

    #[test]
    fn network_texts_name_the_site() {
        for direct in [true, false] {
            for code in [1, 5, 6, 7, 28, 60] {
                let text = explain(curl::failure(code, "", direct)).to_string();
                assert!(
                    !text.contains("GitHub") && !text.contains("Из папки"),
                    "{text}"
                );
                assert!(text.ends_with(MANUALLY), "{text}");
            }
        }
    }

    #[test]
    fn checked_file_does_not_change() {
        let folder = tempfile::tempdir().unwrap();
        let file = folder.path().join("a.exe");
        fs::write(&file, "installer").unwrap();
        let mut installer = installer();
        assert!(installer.check(&file).is_err());
        installer.digest = format!("{:x}", Sha256::digest("installer"));
        let checked = installer.check(&file).unwrap();
        assert!(fs::write(&file, "other").is_err());
        assert!(fs::remove_file(&file).is_err());
        assert!(fs::rename(&file, folder.path().join("b.exe")).is_err());
        drop(checked);
        fs::write(&file, "other").unwrap();
    }
}
