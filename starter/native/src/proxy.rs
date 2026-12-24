//! Proxy settings. The same file, password storage and texts as in one-c/proxy.py, because the IDE reads them too.
use crate::apps::{read, write};
use anyhow::{ensure, Context, Result};
use serde_json::{json, Value};
use std::{fs, io, path::Path};

const FIELDS: [&str; 4] = ["type", "host", "port", "login"];

/// Without a protected storage the password lives until the starter closes. In Linux the starter has none:
/// the Secret Service is only for the Python modules of the IDE.
#[cfg(target_os = "linux")]
mod storage {
    use super::*;
    use anyhow::bail;
    pub fn protect(_: &Path, _: &str) -> Result<String> {
        bail!("Нет хранилища паролей.")
    }
    pub fn unprotect(_: &Path, _: &str) -> Result<String> {
        bail!("Нет хранилища паролей.")
    }
}

#[cfg(windows)]
mod storage {
    use super::*;
    use base64::{engine::general_purpose::STANDARD, Engine};
    use std::ptr::{null, null_mut};
    use windows_sys::Win32::{
        Foundation::LocalFree,
        Security::Cryptography::{
            CryptProtectData, CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
        },
    };

    fn crypt(data: &[u8], protect: bool) -> Result<Vec<u8>> {
        let blob = |bytes: &[u8]| CRYPT_INTEGER_BLOB {
            cbData: bytes.len() as u32,
            pbData: bytes.as_ptr().cast_mut(),
        };
        let (source, entropy) = (blob(data), blob(b"Better Tools proxy"));
        let mut result = CRYPT_INTEGER_BLOB::default();
        let flags = CRYPTPROTECT_UI_FORBIDDEN;
        // The system only reads both blobs and allocates the result.
        unsafe {
            let done = if protect {
                CryptProtectData(
                    &source,
                    null(),
                    &entropy,
                    null(),
                    null(),
                    flags,
                    &mut result,
                )
            } else {
                CryptUnprotectData(
                    &source,
                    null_mut(),
                    &entropy,
                    null(),
                    null(),
                    flags,
                    &mut result,
                )
            };
            ensure!(done != 0, io::Error::last_os_error());
            let size = result.cbData as usize;
            let bytes = std::slice::from_raw_parts(result.pbData, size).to_vec();
            result.pbData.write_bytes(0, size);
            LocalFree(result.pbData.cast());
            Ok(bytes)
        }
    }
    pub fn protect(_: &Path, password: &str) -> Result<String> {
        Ok(STANDARD.encode(crypt(password.as_bytes(), true)?))
    }
    pub fn unprotect(_: &Path, secret: &str) -> Result<String> {
        Ok(String::from_utf8(crypt(&STANDARD.decode(secret)?, false)?)?)
    }
}

/// The keychain asks the user when another program reads an entry, so both sides use the program of the system.
#[cfg(target_os = "macos")]
mod storage {
    use super::*;
    use crate::{catalog::hash, python::wait};
    use anyhow::bail;
    use base64::{engine::general_purpose::STANDARD, Engine};
    use std::{
        io::{Read, Write},
        process::{Command, Stdio},
        time::Duration,
    };

    const NAME: &str = "Better Tools proxy";

    fn security(args: &[&str], input: &str) -> Result<String> {
        let mut child = Command::new("/usr/bin/security")
            .args(args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()?;
        // An early end of the program shows in its empty answer.
        let _ = child
            .stdin
            .take()
            .context("stdin")?
            .write_all(input.as_bytes());
        if wait(&mut child, Duration::from_secs(60), || false)?.is_none() {
            child.kill()?;
            child.wait()?;
            bail!("Связка ключей не ответила. Повторите попытку.");
        }
        let mut output = String::new();
        child
            .stdout
            .take()
            .context("stdout")?
            .read_to_string(&mut output)?;
        Ok(output)
    }
    pub fn protect(home: &Path, password: &str) -> Result<String> {
        // Commands from stdin are not visible in the list of processes.
        let (key, text) = (hash(home), STANDARD.encode(password));
        security(
            &["-i"],
            &format!("add-generic-password -U -a {key} -s \"{NAME}\" -w {text}\n"),
        )?;
        Ok("keychain".into())
    }
    pub fn unprotect(home: &Path, _: &str) -> Result<String> {
        let text = security(
            &["find-generic-password", "-a", &hash(home), "-s", NAME, "-w"],
            "",
        )?;
        ensure!(!text.trim().is_empty(), "Нет пароля в связке ключей.");
        Ok(String::from_utf8(STANDARD.decode(text.trim())?)?)
    }
    pub fn forget(home: &Path) -> Result<()> {
        security(
            &["delete-generic-password", "-a", &hash(home), "-s", NAME],
            "",
        )?;
        Ok(())
    }
}
use storage::{protect, unprotect};

fn text(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}

/// Only what goes into the file, without the password.
fn check(data: &Value) -> Result<Value> {
    let mode = text(&data["mode"]);
    if matches!(mode, "system" | "none") {
        return Ok(json!({"mode":mode}));
    }
    let [kind, host, port, login] = FIELDS.map(|name| text(&data[name]).trim());
    ensure!(
        mode == "manual" && matches!(kind, "http" | "socks5"),
        "Выберите тип прокси."
    );
    let mut host = host.to_owned();
    if host.matches(':').count() > 1 && !host.starts_with('[') {
        host = format!("[{host}]"); // IPv6
    }
    let address = host.strip_prefix('[').and_then(|h| h.strip_suffix(']'));
    let wrong = |c: char| c.is_whitespace() || c < ' ' || "/:@\"\\".contains(c);
    ensure!(
        address.is_some_and(
            |a| !a.is_empty() && a.chars().all(|c| c.is_ascii_hexdigit() || ":.".contains(c))
        ) || matches!(host.chars().count(), 1..=253) && !host.contains(wrong),
        "Введите адрес прокси без http:// и порта."
    );
    ensure!(
        port.bytes().all(|b| b.is_ascii_digit()) && port.parse::<u16>().is_ok_and(|p| p > 0),
        "Введите порт от 1 до 65535."
    );
    ensure!(
        !login.contains(':') && plain(login),
        "Недопустимый логин или пароль прокси."
    );
    Ok(json!({"mode":mode,"type":kind,"host":host,"port":port,"login":login}))
}
fn plain(s: &str) -> bool {
    s.chars().count() <= 256 && !s.contains(|c: char| c < ' ' || c == '\x7f')
}

pub fn load(home: &Path) -> Result<Value> {
    let file = home.join("proxy.json");
    ensure!(
        !file.is_symlink(),
        "Служебный путь не должен содержать ссылок: {}",
        file.display()
    );
    let bytes = match fs::read(&file) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(json!({"mode":"system"})),
        result => result?,
    };
    let checked = read(&bytes).and_then(|saved| {
        let mut settings = check(&saved).ok()?;
        for name in ["secret", "session"] {
            if !matches!(saved[name], Value::Null | Value::Bool(false)) {
                settings[name] = saved[name].clone();
            }
        }
        Some(settings)
    });
    checked.context(
        "Настройки прокси повреждены. Сохраните их заново в стартере: \"Версии\" → \"Прокси\".",
    )
}

/// For the form: a damaged file must not stop the user from saving a new one.
fn current(home: &Path) -> Value {
    load(home).unwrap_or(json!({"mode":"system"}))
}

/// `session` is the password that the starter keeps when the system has no protected storage.
fn saved_password(home: &Path, settings: &Value, session: &str) -> Result<String> {
    if !settings["secret"].is_null() {
        return unprotect(home, text(&settings["secret"]))
            .ok()
            .context("Не удалось прочитать пароль прокси. Введите его заново в стартере.");
    }
    if settings["session"].is_null() {
        return Ok(String::new());
    }
    ensure!(
        !session.is_empty(),
        "Введите пароль прокси в стартере: \"Версии\" → \"Прокси\"."
    );
    Ok(session.into())
}

/// An empty password means the saved one while the address and the login are the same.
fn prepare(home: &Path, data: &Value, session: &str) -> Result<(Value, String)> {
    let settings = check(data)?;
    if settings["mode"] != "manual" {
        return Ok((settings, String::new()));
    }
    let (login, password) = (text(&settings["login"]), text(&data["password"]));
    ensure!(plain(password), "Недопустимый логин или пароль прокси.");
    ensure!(
        password.is_empty() || !login.is_empty(),
        "Введите логин прокси."
    );
    let mut password = password.to_owned();
    if password.is_empty() && !login.is_empty() {
        let old = current(home);
        if FIELDS.iter().all(|name| old[name] == settings[name]) {
            password = saved_password(home, &old, session)?;
        }
    }
    Ok((settings, password))
}

/// For the window. `reenter` means that there was a password, but the starter cannot read it.
pub fn show(home: &Path, session: &str) -> Value {
    let mut settings = current(home);
    let [secret, temporary] = ["secret", "session"].map(|name| !settings[name].is_null());
    let readable = cfg!(not(target_os = "linux"));
    settings["secret"] = json!(secret && readable);
    settings["session"] = json!(temporary && !session.is_empty());
    if secret && !readable || temporary && session.is_empty() {
        settings["reenter"] = json!(true);
    }
    settings
}

pub fn save(home: &Path, data: &Value, session: &str) -> Result<Value> {
    let (mut settings, password) = prepare(home, data, session)?;
    if !password.is_empty() {
        let secret = protect(home, &password).ok();
        match secret.filter(|s| unprotect(home, s).is_ok_and(|p| p == password)) {
            Some(secret) => settings["secret"] = json!(secret),
            None => settings["session"] = json!(true),
        }
    } else {
        #[cfg(target_os = "macos")]
        if !current(home)["secret"].is_null() {
            storage::forget(home)?;
        }
    }
    write(&home.join("proxy.json"), &settings)?;
    Ok(show(home, &password))
}
