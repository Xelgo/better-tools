//! Downloads through the curl of the system, as in one-c/proxy.py. Windows needs it only for SOCKS, see winhttp.rs.
use crate::{download::check, proxy::Route, python::hidden};
use anyhow::{anyhow, ensure, Context, Error, Result};
use std::{
    env, fmt,
    io::{self, BufRead, BufReader, Read, Write},
    path::PathBuf,
    process::{Child, ChildStdout, Stdio},
    sync::{Arc, Mutex, MutexGuard, PoisonError, Weak},
};

/// Another curl earlier in PATH may not know the certificates that a company adds to Windows.
/// Windows before 10 1803 and Server 2019 has no curl.
pub fn find() -> Option<PathBuf> {
    let name = if cfg!(windows) { "curl.exe" } else { "curl" };
    let system = env::var_os("SystemRoot").map(|root| PathBuf::from(root).join("System32"));
    let path = env::var_os("PATH").unwrap_or_default();
    let mut files = system
        .into_iter()
        .filter(|_| cfg!(windows))
        .chain(env::split_paths(&path))
        .filter(|folder| folder.is_absolute())
        .map(|folder| folder.join(name));
    files.find(|file| file.is_file())
}

/// The proxy wants another login or another way to sign in.
#[derive(Debug)]
pub struct SignIn;
impl fmt::Display for SignIn {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str(tr!("Прокси требует вход. Проверьте логин и пароль в настройках прокси."))
    }
}
impl std::error::Error for SignIn {}

/// The settings go through stdin, so the password is not visible in the list of processes.
/// An empty value means a switch.
fn run(options: &[(&str, &str)]) -> Result<Child> {
    let program = find().context(if cfg!(target_os = "linux") {
        tr!("Не найдена программа curl. Выполните в терминале: sudo apt install curl")
    } else {
        tr!("Не найдена программа curl. Установите её и повторите попытку.")
    })?;
    let mut config = String::new();
    for (name, value) in options {
        config += name;
        if !value.is_empty() {
            let value = value.replace('\\', r"\\").replace('"', "\\\"");
            config += &format!(" = \"{}\"", value.replace(['\r', '\n'], ""));
        }
        config += "\n";
    }
    let mut child = hidden(&program)
        .args(["--disable", "--config", "-"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    // If curl has already stopped, its exit code says more.
    let _ = child
        .stdin
        .take()
        .context("stdin")?
        .write_all(config.as_bytes());
    Ok(child)
}

/// curl 8.20 and newer comes without NTLM.
fn has_ntlm() -> bool {
    let output = find().and_then(|program| hidden(&program).arg("--version").output().ok());
    output.is_some_and(|o| String::from_utf8_lossy(&o.stdout).contains("NTLM"))
}

/// The ways to sign in that an HTTP proxy names. The question goes without a login.
fn offered(host: &str, timeout: &str, address: &str) -> Vec<String> {
    let Some(address) = address.strip_prefix("http://") else {
        return vec![];
    };
    let address = address.rsplit_once('@').map_or(address, |(_, rest)| rest);
    let answer = run(&[
        ("url", &format!("https://{host}/")),
        ("proxy", address),
        ("noproxy", ","),
        ("silent", ""),
        ("max-time", timeout),
        ("dump-header", "-"),
        ("output", "/dev/null"),
    ]);
    let output = answer.and_then(|child| Ok(child.wait_with_output()?.stdout));
    String::from_utf8_lossy(&output.unwrap_or_default())
        .lines()
        .filter_map(|line| line.split_once(':'))
        .filter(|(name, _)| name.eq_ignore_ascii_case("proxy-authenticate"))
        .filter_map(|(_, value)| Some(value.split_whitespace().next()?.to_ascii_lowercase()))
        .collect()
}

/// The answer after all redirects. Reading fails if the end of the data is missing.
pub struct Reply {
    body: Box<dyn Read + Send>,
    pub status: u32,
    /// The length of the data, 0 if the server does not name it.
    pub total: u64,
    /// The limit of requests without a login.
    pub limited: bool,
}
impl Reply {
    /// `spent` means that the header with the number of remaining requests says 0.
    pub fn new(body: Box<dyn Read + Send>, status: u32, total: Option<u64>, spent: bool) -> Self {
        let limited = status == 429 || status == 403 && spent;
        Self {
            body,
            status,
            total: total.unwrap_or(0),
            limited,
        }
    }
}
impl Read for Reply {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        self.body.read(buffer)
    }
}

/// The download that runs now.
static RUNNING: Mutex<Weak<Mutex<Child>>> = Mutex::new(Weak::new());

/// Without this curl waits for a silent server even after the user has cancelled the download.
pub fn stop() {
    let running = RUNNING.lock().unwrap_or_else(PoisonError::into_inner);
    if let Some(child) = running.upgrade() {
        let _ = child.lock().unwrap_or_else(PoisonError::into_inner).kill();
    }
}

struct Process {
    child: Arc<Mutex<Child>>,
    out: BufReader<ChildStdout>,
    /// No proxy at all. With exceptions it is unknown which way has failed.
    direct: bool,
}

pub fn open(url: &str, accept: &str, timeout: &str, route: &Route) -> Result<Reply> {
    #[cfg(windows)]
    if !route.address.starts_with("socks") {
        return crate::winhttp::open(url, accept, timeout, route);
    }
    let start = |way| Process::start(url, accept, timeout, route, way);
    let denied = match start("proxy-anyauth") {
        Err(error) if error.is::<SignIn>() => error,
        result => return result,
    };
    let ways = offered(host(url), timeout, &route.address);
    let has = |way: &str| ways.iter().any(|w| w == way);
    // curl stops at Negotiate, for example without a Kerberos ticket, although the proxy may accept another way.
    let login = !route.login.is_empty() || route.address.contains('@');
    let others: &[_] = if login {
        &[
            ("ntlm", "proxy-ntlm"),
            ("digest", "proxy-digest"),
            ("basic", "proxy-basic"),
        ]
    } else {
        &[("ntlm", "proxy-ntlm")]
    };
    for (way, option) in others {
        if has("negotiate") && has(way) {
            if let Ok(reply) = start(option) {
                return Ok(reply);
            }
        }
    }
    if has("ntlm") && !has("digest") && !has("basic") {
        ensure!(
            has_ntlm(),
            tr!("Прокси не принял вход. Способ NTLM программа curl на этом компьютере не поддерживает.")
        );
        // In an address such letters are written as %D0.
        let mut codes = route.address.split('%').skip(1);
        ensure!(
            route.login.is_ascii() && !codes.any(|s| s.starts_with(|c: char| "89abcdefABCDEF".contains(c))),
            tr!("Прокси не принял логин и пароль. Для входа NTLM в них допустимы только латинские буквы, цифры и знаки.")
        );
    }
    Err(denied)
}

fn host(url: &str) -> &str {
    url.split('/').nth(2).unwrap_or("")
}

impl Process {
    fn start(url: &str, accept: &str, timeout: &str, route: &Route, way: &str) -> Result<Reply> {
        let direct = route.address.is_empty();
        let accept = format!("Accept: {accept}");
        let except = match route.except.as_str() {
            _ if direct => "*",
            // Without a list curl takes NO_PROXY. A comma is an empty list.
            "" => ",",
            names => names,
        };
        let mut options = vec![
            ("url", url),
            ("user-agent", "Better-Tools-Starter"),
            ("header", accept.as_str()),
            ("location", ""),
            ("silent", ""),
            ("show-error", ""),
            ("proto", "=https"),
            ("proto-redir", "=https"),
            ("connect-timeout", timeout),
            ("speed-time", timeout),
            ("speed-limit", "1"),
            ("dump-header", "-"),
            ("suppress-connect-headers", ""),
            // Offices often block the servers of revocation lists.
            ("ssl-no-revoke", ""),
            ("noproxy", except),
        ];
        if !direct {
            options.extend([("proxy", route.address.as_str()), (way, "")]);
            if !route.login.is_empty() {
                options.push(("proxy-user", &route.login));
            } else if !route.address.starts_with("socks") && !route.address.contains('@') {
                // A colon alone means the account of the current user: Windows or a Kerberos ticket.
                options.push(("proxy-user", ":"));
            }
        }
        let mut child = run(&options)?;
        let out = BufReader::new(child.stdout.take().context("stdout")?);
        let child = Arc::new(Mutex::new(child));
        *RUNNING.lock().unwrap_or_else(PoisonError::into_inner) = Arc::downgrade(&child);
        let mut reply = Self { child, out, direct };
        // The cancel may have come just before this process.
        check()?;
        let (mut status, mut total, mut spent) = (300, None, false);
        while matches!(status / 100, 1 | 3) {
            let line = reply.line()?;
            if !line.starts_with("HTTP/") {
                reply.finish()?;
                return Err(failure(0, "", direct));
            }
            let code = line.split_whitespace().nth(1);
            status = code.and_then(|s| s.parse().ok()).unwrap_or(0);
            (total, spent) = (None, false);
            while let Some((name, value)) = reply.line()?.split_once(':') {
                spent |= name.eq_ignore_ascii_case("x-ratelimit-remaining") && value.trim() == "0";
                if name.eq_ignore_ascii_case("content-length") {
                    total = value.trim().parse().ok();
                }
            }
        }
        Ok(Reply::new(Box::new(reply), status, total, spent))
    }
    fn line(&mut self) -> Result<String> {
        let mut line = vec![];
        self.out.read_until(b'\n', &mut line)?;
        Ok(String::from_utf8_lossy(&line).into_owned())
    }
    fn child(&self) -> MutexGuard<'_, Child> {
        self.child.lock().unwrap_or_else(PoisonError::into_inner)
    }
    fn finish(&mut self) -> Result<()> {
        let mut errors = vec![];
        let stderr = self.child().stderr.take();
        if let Some(mut stderr) = stderr {
            stderr.read_to_end(&mut errors)?;
        }
        let status = self.child().wait()?;
        match status.code() {
            Some(0) => Ok(()),
            code => Err(failure(
                code.unwrap_or(-1),
                &String::from_utf8_lossy(&errors),
                self.direct,
            )),
        }
    }
}
impl Read for Process {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let size = self.out.read(buffer)?;
        if size == 0 && !buffer.is_empty() {
            self.finish().map_err(io::Error::other)?;
        }
        Ok(size)
    }
}
impl Drop for Process {
    fn drop(&mut self) {
        let mut child = self.child();
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// The text of curl may contain an address, so show only the code.
pub fn failure(code: i32, errors: &str, direct: bool) -> Error {
    let numbers = ["response ", "code "].map(|word| errors.split(word).nth(1)?.get(..3));
    let refused = numbers
        .into_iter()
        .flatten()
        .find(|s| s.bytes().all(|b| b.is_ascii_digit()));
    // Some versions of curl also use code 7 when the proxy has answered.
    let answered = refused.is_some() || errors.contains("SOCKS");
    let lower = errors.to_lowercase();
    let denied = lower.contains("rejected") || lower.contains("authentication");
    anyhow!(match code {
        1 => tr!("GitHub вернул небезопасную ссылку для скачивания."),
        60 => tr!("Не удалось проверить сертификат GitHub. Возможно, прокси подменяет его своим."),
        28 if direct => tr!("GitHub не ответил вовремя. Повторите попытку."),
        _ if direct =>
            tr!("GitHub недоступен. Проверьте сеть, укажите прокси или выберите \"Из папки…\"."),
        _ if refused == Some("407") || matches!(code, 7 | 97) && denied => return SignIn.into(),
        5 => tr!("Прокси недоступен. Проверьте адрес и порт."),
        7 if !answered => tr!("Прокси недоступен. Проверьте адрес и порт."),
        28 => tr!("Прокси не ответил вовремя. Проверьте адрес и порт или повторите попытку."),
        _ => return anyhow!(tr!("GitHub недоступен через прокси (curl {code}).", { code: code })),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn texts() {
        for (code, errors, direct, text) in [
            (
                56,
                "curl: (56) Received HTTP code 407 from proxy after CONNECT",
                false,
                "требует вход",
            ),
            (
                56,
                "curl: (56) CONNECT tunnel failed, response 407",
                false,
                "требует вход",
            ),
            (
                97,
                "curl: (97) User was rejected by the SOCKS5 server (1 1).",
                false,
                "требует вход",
            ),
            (
                7,
                "curl: (7) Failed to connect to proxy port 1",
                false,
                "Прокси недоступен",
            ),
            (
                7,
                "curl: (7) Can't complete SOCKS5 connection",
                false,
                "(curl 7)",
            ),
            (
                56,
                "curl: (56) CONNECT tunnel failed, response 502",
                false,
                "(curl 56)",
            ),
            (28, "", false, "Прокси не ответил"),
            (28, "", true, "GitHub не ответил"),
            (6, "", true, "Проверьте сеть"),
            (18, "", true, "Проверьте сеть"),
            (1, "", true, "небезопасную"),
            (60, "", true, "сертификат"),
        ] {
            let error = failure(code, errors, direct).to_string();
            assert!(error.contains(text), "{code} {errors}: {error}");
        }
    }
}
