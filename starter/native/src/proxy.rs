//! Proxy settings. The same file, password storage and texts as in one-c/proxy.py, because the IDE reads them too.
use crate::{
    apps::{read, write},
    curl,
};
use anyhow::{ensure, Context, Result};
use serde_json::{json, Value};
use std::{env, fs, io, path::Path};

const FIELDS: [&str; 4] = ["type", "host", "port", "login"];

/// Without a protected storage the password lives until the starter closes. In Linux the starter has none:
/// only the Python modules of the IDE can read `secret`, which an earlier starter has saved in the Secret Service.
#[cfg(target_os = "linux")]
mod storage {
    use super::*;
    use anyhow::bail;
    pub fn protect(_: &Path, _: &str) -> Result<String> {
        bail!(tr!("Нет хранилища паролей."))
    }
    pub fn unprotect(_: &Path, _: &str) -> Result<String> {
        bail!(tr!("Нет хранилища паролей."))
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
            bail!(tr!("Связка ключей не ответила. Повторите попытку."));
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
        ensure!(!text.trim().is_empty(), tr!("Нет пароля в связке ключей."));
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
        tr!("Выберите тип прокси.")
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
        tr!("Введите адрес прокси без http:// и порта.")
    );
    ensure!(
        port.bytes().all(|b| b.is_ascii_digit()) && port.parse::<u16>().is_ok_and(|p| p > 0),
        tr!("Введите порт от 1 до 65535.")
    );
    ensure!(
        !login.contains(':') && plain(login),
        tr!("Недопустимый логин или пароль прокси.")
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
        tr!("Служебный путь не должен содержать ссылок: {path}", { path: file.display() })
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
        tr!("Настройки прокси повреждены. Сохраните их заново в стартере: \"Настройки\" → \"Прокси\"."),
    )
}

/// For the form: a damaged file must not stop the user from saving a new one.
fn current(home: &Path) -> Value {
    load(home).unwrap_or(json!({"mode":"system"}))
}

/// `session` is the password that the starter keeps when the system has no protected storage.
/// It is newer than `secret`.
fn saved_password(home: &Path, settings: &Value, session: &str) -> Result<String> {
    let temporary = !settings["session"].is_null();
    if temporary && !session.is_empty() {
        return Ok(session.into());
    }
    if !settings["secret"].is_null() {
        return unprotect(home, text(&settings["secret"]))
            .ok()
            .context(tr!("Не удалось прочитать пароль прокси. Введите его заново в стартере."));
    }
    ensure!(
        !temporary,
        tr!("Введите пароль прокси в стартере: \"Настройки\" → \"Прокси\".")
    );
    Ok(String::new())
}

/// The password belongs to this address and this login.
fn same(old: &Value, new: &Value) -> bool {
    FIELDS.iter().all(|name| old[name] == new[name])
}

/// An empty password means the saved one while the address and the login are the same.
fn prepare(home: &Path, data: &Value, session: &str) -> Result<(Value, String)> {
    let settings = check(data)?;
    if settings["mode"] != "manual" {
        return Ok((settings, String::new()));
    }
    let (login, password) = (text(&settings["login"]), text(&data["password"]));
    ensure!(plain(password), tr!("Недопустимый логин или пароль прокси."));
    ensure!(
        password.is_empty() || !login.is_empty(),
        tr!("Введите логин прокси.")
    );
    let mut password = password.to_owned();
    if password.is_empty() && !login.is_empty() {
        let old = current(home);
        if same(&old, &settings) {
            password = saved_password(home, &old, session)?;
        }
    }
    Ok((settings, password))
}

/// For the window. `reenter` means that there was a password, but the starter cannot read it.
pub fn show(home: &Path, session: &str) -> Value {
    let mut settings = current(home);
    let [secret, temporary] = ["secret", "session"].map(|name| !settings[name].is_null());
    let readable = secret && cfg!(not(target_os = "linux"));
    let known = temporary && !session.is_empty();
    settings["secret"] = json!(readable);
    settings["session"] = json!(known);
    if (secret || temporary) && !readable && !known {
        settings["reenter"] = json!(true);
    }
    settings
}

pub fn save(home: &Path, data: &Value, session: &str) -> Result<Value> {
    let (mut settings, password) = prepare(home, data, session)?;
    let old = current(home);
    if !password.is_empty() {
        let secret = protect(home, &password).ok();
        match secret.filter(|s| unprotect(home, s).is_ok_and(|p| p == password)) {
            Some(secret) => settings["secret"] = json!(secret),
            None => {
                settings["session"] = json!(true);
                // The IDE still reads this secret. Remove it if the starter knows that the password is another one.
                let changed = !session.is_empty() && session != password;
                let kept = cfg!(target_os = "linux") && !changed && same(&old, &settings);
                if kept && !old["secret"].is_null() {
                    settings["secret"] = old["secret"].clone();
                }
            }
        }
    }
    write(&home.join("proxy.json"), &settings)?;
    #[cfg(target_os = "macos")]
    if password.is_empty() && !old["secret"].is_null() {
        storage::forget(home)?;
    }
    Ok(show(home, &password))
}

/// An HTTP proxy without a name: winhttp.rs reads the settings of Windows, also a PAC script.
#[cfg(windows)]
pub const AUTOMATIC: &str = "http://";

/// How to reach GitHub.
#[derive(Clone)]
pub struct Route {
    /// Empty for a direct connection.
    pub address: String,
    /// Hosts without the proxy, separated by commas.
    pub except: String,
    /// `login:password`. The address of the system may have its own one.
    pub login: String,
}
impl Route {
    fn new(settings: &Value, password: &str) -> Self {
        let mut route = Self {
            address: String::new(),
            except: String::new(),
            login: String::new(),
        };
        if settings["mode"] == "system" {
            (route.address, route.except) = system();
        } else if settings["mode"] == "manual" {
            let [kind, host, port, login] = FIELDS.map(|name| text(&settings[name]));
            // The proxy itself must look up the names.
            let kind = if kind == "socks5" { "socks5h" } else { kind };
            route.address = format!("{kind}://{host}:{port}");
            if !login.is_empty() {
                route.login = format!("{login}:{password}");
            }
        }
        route
    }
}

pub fn saved_route(home: &Path, session: &str) -> Result<Route> {
    let settings = load(home)?;
    let password = saved_password(home, &settings, session)?;
    Ok(Route::new(&settings, &password))
}

pub fn test(home: &Path, data: &Value, session: &str) -> Result<Value> {
    let (settings, password) = prepare(home, data, session)?;
    // This request does not count towards the GitHub limit.
    let url = "https://api.github.com/rate_limit";
    let mut reply = curl::open(url, "*/*", "20", &Route::new(&settings, &password))?;
    ensure!(
        reply.status == 200,
        tr!("GitHub ответил ошибкой HTTP {status}.", { status: reply.status })
    );
    io::copy(&mut reply, &mut io::sink())?;
    Ok(json!({"ok":true}))
}

/// The address and its exceptions. Like in Python, any variable hides the settings of Windows and macOS.
fn system() -> (String, String) {
    let names = ["https", "all", "socks", "no", "http", "ftp"].map(|name| {
        let name = format!("{name}_proxy");
        env::var(&name)
            .or_else(|_| env::var(name.to_uppercase()))
            .unwrap_or_default()
    });
    let [https, socks, except] = if names.iter().any(|v| !v.is_empty()) {
        let [https, all, socks, no, ..] = names;
        [if https.is_empty() { all } else { https }, socks, no]
    } else {
        let [https, socks, except] = settings();
        [https, socks, exceptions(&except)]
    };
    let address = if except == "*" {
        String::new()
    } else if !https.is_empty() {
        with_scheme(&https)
    } else if !socks.is_empty() {
        with_scheme(&format!(
            "socks://{}",
            socks.rsplit("://").next().unwrap_or("")
        ))
    } else {
        String::new()
    };
    (address, except)
}

/// The list of Windows or macOS for curl, which knows only the ends of names. In these systems a name without `*`
/// is one computer, so leave out a name that would take the hosts of GitHub and python.org below it too.
pub fn exceptions(list: &str) -> String {
    let above = |name: &str| {
        let end = format!(".{}", name.to_lowercase());
        ["api.github.com", ".githubusercontent.com", "www.python.org"]
            .iter()
            .any(|host| host.ends_with(&end))
    };
    let names: Vec<_> = list
        .split([';', ',', ' ', '\n'])
        .filter(|name| !name.is_empty() && !above(name))
        .collect();
    if names.contains(&"*") {
        return "*".into();
    }
    let ends: Vec<_> = names.iter().map(|n| n.trim_start_matches('*')).collect();
    ends.join(",")
}

/// A proxy itself is reached without TLS, even if the variable says https://.
fn with_scheme(address: &str) -> String {
    let (scheme, rest) = address.rsplit_once("://").unwrap_or(("", address));
    let scheme = match scheme.to_ascii_lowercase().as_str() {
        "" | "https" => "http".into(),
        // The Windows setting means SOCKS4. The proxy itself must look up the names.
        "socks" | "socks4" if cfg!(windows) => "socks4a".into(),
        "socks" => "socks5h".into(),
        _ => scheme.to_ascii_lowercase(),
    };
    format!("{scheme}://{rest}")
}

/// Addresses for HTTPS and SOCKS and the exceptions. In Windows only SOCKS needs them, WinHTTP does not know it.
#[cfg(target_os = "linux")]
fn settings() -> [String; 3] {
    Default::default()
}

#[cfg(target_os = "macos")]
fn settings() -> [String; 3] {
    let output = std::process::Command::new("/usr/sbin/scutil")
        .arg("--proxy")
        .output();
    output
        .map(|o| from_scutil(&String::from_utf8_lossy(&o.stdout)))
        .unwrap_or_default()
}

#[cfg(any(target_os = "macos", test))]
fn from_scutil(output: &str) -> [String; 3] {
    let rows: Vec<_> = output
        .lines()
        .filter_map(|line| line.trim().split_once(" : "))
        .collect();
    let value = |name: String| {
        rows.iter()
            .find(|(key, _)| *key == name)
            .map_or("", |(_, value)| *value)
    };
    let address = |kind: &str| match value(format!("{kind}Enable")) {
        "1" => format!(
            "{}:{}",
            value(format!("{kind}Proxy")),
            value(format!("{kind}Port"))
        )
        .trim_end_matches(':')
        .into(),
        _ => String::new(),
    };
    let except = rows.iter().filter(|(key, _)| key.parse::<u32>().is_ok());
    let except: Vec<_> = except.map(|(_, value)| *value).collect();
    [address("HTTPS"), address("SOCKS"), except.join(",")]
}

#[cfg(windows)]
fn settings() -> [String; 3] {
    let (_, [script, list, except]) = windows_settings();
    let [https, socks] = from_windows(&list);
    if !socks.is_empty() && script.is_empty() && https.is_empty() {
        return [https, socks, except];
    }
    [AUTOMATIC.into(), String::new(), String::new()]
}

/// Whether to search for a script in the network, the address of the PAC script, the proxies and the exceptions.
#[cfg(windows)]
pub fn windows_settings() -> (bool, [String; 3]) {
    use windows_sys::Win32::{
        Foundation::GlobalFree,
        Networking::WinHttp::{
            WinHttpGetIEProxyConfigForCurrentUser, WINHTTP_CURRENT_USER_IE_PROXY_CONFIG,
        },
    };
    let mut config = WINHTTP_CURRENT_USER_IE_PROXY_CONFIG::default();
    // The system allocates the three strings, each one ends with zero or is missing.
    unsafe {
        WinHttpGetIEProxyConfigForCurrentUser(&mut config);
        let texts = [
            config.lpszAutoConfigUrl,
            config.lpszProxy,
            config.lpszProxyBypass,
        ]
        .map(|start| {
            if start.is_null() {
                return String::new();
            }
            let size = (0..).take_while(|i| *start.add(*i) != 0).count();
            let text = String::from_utf16_lossy(std::slice::from_raw_parts(start, size));
            GlobalFree(start.cast());
            text
        });
        (config.fAutoDetect != 0, texts)
    }
}

/// One address for everything or `http=a:1;https=b:2;socks=c:3`.
#[cfg(any(windows, test))]
pub fn from_windows(list: &str) -> [String; 2] {
    if !list.contains('=') {
        return [list.trim().into(), String::new()];
    }
    let parts = list.split([';', ' ']);
    let rows: Vec<_> = parts.filter_map(|part| part.split_once('=')).collect();
    ["https", "socks"].map(|kind| {
        let row = rows
            .iter()
            .find(|(name, _)| name.eq_ignore_ascii_case(kind));
        row.map_or(String::new(), |(_, address)| address.to_string())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn addresses() {
        let socks = if cfg!(windows) {
            "socks4a://proxy:1"
        } else {
            "socks5h://proxy:1"
        };
        for (address, wanted) in [
            ("proxy:1", "http://proxy:1"),
            ("HTTPS://a:b@proxy:1", "http://a:b@proxy:1"),
            ("socks5h://proxy:1", "socks5h://proxy:1"),
            ("socks://proxy:1", socks),
        ] {
            assert_eq!(with_scheme(address), wanted);
        }
    }
    #[test]
    fn system_exceptions() {
        for (list, wanted) in [
            ("*.test;<local>", ".test,<local>"),
            ("x.test, *", "*"),
            ("*.github.com *github.com", ".github.com,github.com"),
            ("GitHub.com;com\ngithubusercontent.com;hub.com", "hub.com"),
            ("api.github.com", "api.github.com"),
            ("python.org;www.python.org", "www.python.org"),
        ] {
            assert_eq!(exceptions(list), wanted, "{list}");
        }
    }
    #[test]
    fn system_settings() {
        assert_eq!(from_windows("proxy:1"), ["proxy:1", ""]);
        assert_eq!(from_windows("http=a:1;https=b:2;socks=c:3"), ["b:2", "c:3"]);
        assert_eq!(from_windows("http=a:1"), ["", ""]);
        let output = "<dictionary> {\n  ExceptionsList : <array> {\n    0 : *.local\n    1 : 169.254/16\n  }\n  \
                      HTTPSEnable : 1\n  HTTPSPort : 3128\n  HTTPSProxy : proxy\n  SOCKSEnable : 0\n  SOCKSProxy : x\n}\n";
        assert_eq!(
            from_scutil(output),
            ["proxy:3128", "", "*.local,169.254/16"]
        );
    }
}
