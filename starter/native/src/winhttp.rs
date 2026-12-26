//! Downloads through the HTTP library of Windows. It signs in to a proxy with NTLM or Kerberos and runs PAC scripts.
use crate::{
    curl::{failure, Reply, SignIn},
    proxy::{exceptions, from_windows, windows_settings, Route},
};
use anyhow::{bail, ensure, Context, Error, Result};
use std::{
    ffi::c_void,
    io::{self, Read},
    ptr::{null, null_mut},
    slice,
    sync::mpsc::{sync_channel, SyncSender},
    time::Duration,
};
use windows_sys::Win32::{
    Foundation::ERROR_IO_PENDING,
    Globalization::{MultiByteToWideChar, CP_ACP},
    Networking::WinHttp::*,
};

/// From the strongest to the weakest. Every way gets one attempt: a domain locks the account after several wrong ones.
const WAYS: [u32; 4] = [
    WINHTTP_AUTH_SCHEME_NEGOTIATE,
    WINHTTP_AUTH_SCHEME_NTLM,
    WINHTTP_AUTH_SCHEME_DIGEST,
    WINHTTP_AUTH_SCHEME_BASIC,
];

struct Handle(*mut c_void);
// WinHTTP lets any thread use a handle.
unsafe impl Send for Handle {}
impl Handle {
    fn new(raw: *mut c_void) -> io::Result<Self> {
        done(!raw.is_null() as i32).map(|()| Self(raw))
    }
    fn set(&self, option: u32, value: u32) -> io::Result<()> {
        done(unsafe { WinHttpSetOption(self.0, option, (&raw const value).cast(), 4) })
    }
}
impl Drop for Handle {
    fn drop(&mut self) {
        unsafe { WinHttpCloseHandle(self.0) };
    }
}

fn done(result: i32) -> io::Result<()> {
    if result == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

pub fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain([0]).collect()
}

/// For Basic and Digest WinHTTP turns the text into the code page of Windows. The result there is UTF-8.
fn narrow(text: &[u16]) -> Vec<u16> {
    let text = String::from_utf16_lossy(text);
    let mut result = vec![0; text.len()];
    let (size, start) = (text.len() as i32, result.as_mut_ptr());
    unsafe { MultiByteToWideChar(CP_ACP, 0, text.as_ptr(), size, start, size) };
    result
}

fn decode(text: &str) -> String {
    let mut parts = text.split('%');
    let mut bytes = parts.next().unwrap_or("").as_bytes().to_vec();
    for part in parts {
        match part.get(..2).map(|code| u8::from_str_radix(code, 16)) {
            Some(Ok(byte)) => {
                bytes.push(byte);
                bytes.extend(&part.as_bytes()[2..]);
            }
            _ => bytes.extend([b"%", part.as_bytes()].concat()),
        }
    }
    String::from_utf8_lossy(&bytes).into_owned()
}

/// `host:port` of the proxy and its login with the password. No host means the settings of Windows.
fn split(route: &Route) -> (&str, Option<[Vec<u16>; 2]>) {
    let address = route.address.split_once("://").map_or("", |(_, rest)| rest);
    let (inside, host) = address.rsplit_once('@').unwrap_or(("", address));
    let (name, password) = match route.login.split_once(':') {
        Some((name, password)) => (name.into(), password.into()),
        None => {
            let (name, password) = inside.split_once(':').unwrap_or((inside, ""));
            (decode(name), decode(password))
        }
    };
    let login = (!name.is_empty()).then(|| [wide(&name), wide(&password)]);
    (host.trim_end_matches('/'), login)
}

/// The rule of NO_PROXY in curl: a name is also an exception for everything below it.
fn excepted(host: &str, list: &str) -> bool {
    let host = format!(".{}", host.to_lowercase());
    let mut names = list.split([',', ' ']).map(|n| n.trim_start_matches('.'));
    names.any(|n| n == "*" || !n.is_empty() && host.ends_with(&format!(".{}", n.to_lowercase())))
}

/// The next way after `failed` ones. Basic shows the password to the network, so it is the last one and only for
/// a login that the user has entered. A domain counts the refusals of Negotiate, NTLM and usually Basic. There is no
/// Basic beside NTLM, so a wrong password costs two of them at most. Digest has its own hashes of passwords.
fn choose(offered: u32, failed: u32, login: bool) -> Option<u32> {
    let mut ways = WAYS.into_iter().filter(|way| offered & !failed & way != 0);
    ways.find(|way| match *way {
        WINHTTP_AUTH_SCHEME_BASIC => login && (offered | failed) & WINHTTP_AUTH_SCHEME_NTLM == 0,
        WINHTTP_AUTH_SCHEME_DIGEST => login,
        _ => true,
    })
}

#[derive(Clone, Debug, PartialEq)]
enum Access {
    Direct,
    /// Windows itself finds the proxy, also after a failure of the first one.
    Automatic,
    /// Proxies and exceptions as Windows writes them.
    Named(String, String),
}

/// `found` is what a script says: the kinds of its proxies, 0 is a direct connection. It is an error of Windows if there
/// is no answer and None if there is no script to ask. `fixed` is the proxy that is entered in Windows.
fn system_access(found: Option<Result<Vec<i32>, u32>>, fixed: Option<Access>) -> Result<Access> {
    match found {
        // The service for scripts may be off. Then the automatic way ignores all proxies and reports no error.
        None | Some(Err(ERROR_WINHTTP_AUTO_PROXY_SERVICE_ERROR)) => {
            Ok(fixed.unwrap_or(Access::Automatic))
        }
        Some(Ok(kinds)) => {
            // Windows leaves out words that it does not know, SOCKS5 too, and would connect without a proxy.
            ensure!(
                !matches!(kinds.first(), None | Some(&WINHTTP_INTERNET_SCHEME_SOCKS)),
                tr!("Скрипт настройки прокси в Windows выбрал SOCKS или неизвестный способ. Выберите \"Свой прокси\" и введите адрес.")
            );
            Ok(Access::Automatic)
        }
        Some(Err(_)) => Ok(Access::Automatic),
    }
}

unsafe extern "system" fn answered(
    _: *mut c_void,
    sender: usize,
    status: u32,
    info: *mut c_void,
    _: u32,
) {
    let error = match status {
        WINHTTP_CALLBACK_STATUS_GETPROXYFORURL_COMPLETE => 0,
        _ => (*info.cast::<WINHTTP_ASYNC_RESULT>()).dwError,
    };
    let _ = (*(sender as *const SyncSender<u32>)).try_send(error);
}

/// Asks the script at this address or, with `detect`, the one that the network names.
fn run_script(url: &str, script: &str, detect: bool, timeout: i32) -> Result<Vec<i32>, u32> {
    let code = |error: io::Error| error.raw_os_error().unwrap_or(0) as u32;
    let good = |error: u32| if error == 0 { Ok(()) } else { Err(error) };
    let (agent, url, script) = (wide("Better-Tools-Starter"), wide(url), wide(script));
    let mut options = WINHTTP_AUTOPROXY_OPTIONS::default();
    if script.len() > 1 {
        options.dwFlags = WINHTTP_AUTOPROXY_CONFIG_URL;
        options.lpszAutoConfigUrl = script.as_ptr();
    }
    if detect {
        options.dwFlags |= WINHTTP_AUTOPROXY_AUTO_DETECT;
        options.dwAutoDetectFlags = WINHTTP_AUTO_DETECT_TYPE_DHCP | WINHTTP_AUTO_DETECT_TYPE_DNS_A;
    }
    let (sender, receiver) = sync_channel::<u32>(1);
    // Never freed: after a timeout Windows may still use it.
    let sender: *const SyncSender<u32> = Box::leak(Box::new(sender));
    unsafe {
        let access = WINHTTP_ACCESS_TYPE_NO_PROXY;
        let session = WinHttpOpen(agent.as_ptr(), access, null(), null(), WINHTTP_FLAG_ASYNC);
        let session = Handle::new(session).map_err(code)?;
        let events =
            WINHTTP_CALLBACK_FLAG_REQUEST_ERROR | WINHTTP_CALLBACK_FLAG_GETPROXYFORURL_COMPLETE;
        WinHttpSetStatusCallback(session.0, Some(answered), events, 0);
        let mut resolver = null_mut();
        good(WinHttpCreateProxyResolver(session.0, &mut resolver))?;
        let resolver = Handle(resolver);
        match WinHttpGetProxyForUrlEx(resolver.0, url.as_ptr(), &options, sender as usize) {
            ERROR_IO_PENDING => {}
            error => return Err(error),
        }
        let wait = Duration::from_millis(timeout as u64);
        good(receiver.recv_timeout(wait).unwrap_or(ERROR_WINHTTP_TIMEOUT))?;
        let mut result = WINHTTP_PROXY_RESULT::default();
        good(WinHttpGetProxyResult(resolver.0, &mut result))?;
        let mut kinds = vec![];
        if result.cEntries > 0 {
            let entries = slice::from_raw_parts(result.pEntries, result.cEntries as usize);
            kinds.extend(entries.iter().map(|entry| match entry.fProxy {
                0 => 0,
                _ => entry.ProxyScheme,
            }));
        }
        WinHttpFreeProxyResult(&mut result);
        Ok(kinds)
    }
}

/// The settings of Windows for this address. The second value means that there is no proxy to blame for a failure.
fn system(url: &str, host: &str, timeout: i32) -> Result<(Access, bool)> {
    let (detect, [script, list, except]) = windows_settings();
    let found = (detect || !script.is_empty()).then(|| run_script(url, &script, detect, timeout));
    let fixed = !from_windows(&list)[0].is_empty();
    let direct = match &found {
        Some(Ok(kinds)) => kinds.first() == Some(&0),
        _ => !fixed || excepted(host, &exceptions(&except)),
    };
    let access = system_access(found, fixed.then_some(Access::Named(list, except)))?;
    Ok((access, direct))
}

/// One address without redirects. The fields close from the first to the last.
struct Request {
    request: Handle,
    _connection: Handle,
    _session: Handle,
    /// No proxy to blame for a failure.
    direct: bool,
    /// How many bytes the server still has to send.
    left: Option<u64>,
}

impl Request {
    fn new(
        host: &str,
        path: &str,
        timeout: i32,
        access: &Access,
        direct: bool,
    ) -> io::Result<Self> {
        let texts = match access {
            Access::Named(name, except) => [wide(name), wide(except)],
            _ => [vec![], vec![]],
        };
        // An empty text is not an empty list.
        let [name, except] = texts.each_ref().map(|text| {
            if text.len() > 1 {
                text.as_ptr()
            } else {
                null()
            }
        });
        let access = match access {
            Access::Direct => WINHTTP_ACCESS_TYPE_NO_PROXY,
            Access::Automatic => WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
            Access::Named(..) => WINHTTP_ACCESS_TYPE_NAMED_PROXY,
        };
        let (host, port) = host.split_once(':').unwrap_or((host, "443"));
        let port = port.parse().map_err(io::Error::other)?;
        let (agent, host, path) = (wide("Better-Tools-Starter"), wide(host), wide(path));
        // The library copies all strings.
        unsafe {
            let session = Handle::new(WinHttpOpen(agent.as_ptr(), access, name, except, 0))?;
            done(WinHttpSetTimeouts(
                session.0, timeout, timeout, timeout, timeout,
            ))?;
            let connection = Handle::new(WinHttpConnect(session.0, host.as_ptr(), port, 0))?;
            let request = Handle::new(WinHttpOpenRequest(
                connection.0,
                null(),
                path.as_ptr(),
                null(),
                null(),
                null(),
                WINHTTP_FLAG_SECURE,
            ))?;
            request.set(WINHTTP_OPTION_DISABLE_FEATURE, WINHTTP_DISABLE_REDIRECTS)?;
            // No account of Windows until a proxy asks for it.
            let never = WINHTTP_AUTOLOGON_SECURITY_LEVEL_HIGH;
            request.set(WINHTTP_OPTION_AUTOLOGON_POLICY, never)?;
            Ok(Self {
                request,
                _connection: connection,
                _session: session,
                direct,
                left: None,
            })
        }
    }
    /// Without a login this is the current account of Windows.
    fn sign_in(&self, way: u32, login: &Option<[Vec<u16>; 2]>) -> io::Result<()> {
        let text;
        let [name, password] = match login {
            Some(login) => {
                let bytes = way == WINHTTP_AUTH_SCHEME_BASIC || way == WINHTTP_AUTH_SCHEME_DIGEST;
                text = login
                    .each_ref()
                    .map(|t| if bytes { narrow(t) } else { t.clone() });
                text.each_ref().map(|t| t.as_ptr())
            }
            None => {
                // A proxy may get the account, and a server only if there is no proxy before it.
                let medium = WINHTTP_AUTOLOGON_SECURITY_LEVEL_MEDIUM;
                self.request.set(WINHTTP_OPTION_AUTOLOGON_POLICY, medium)?;
                [null(); 2]
            }
        };
        let target = WINHTTP_AUTH_TARGET_PROXY;
        done(unsafe {
            WinHttpSetCredentials(self.request.0, target, way, name, password, null_mut())
        })
    }
    fn send(&self, headers: &[u16]) -> io::Result<()> {
        done(unsafe {
            WinHttpSendRequest(self.request.0, headers.as_ptr(), u32::MAX, null(), 0, 0, 0)
        })?;
        done(unsafe { WinHttpReceiveResponse(self.request.0, null_mut()) })
    }
    /// The status of the answer.
    fn ask(&self, headers: &[u16], way: Option<u32>, login: &Option<[Vec<u16>; 2]>) -> Result<u32> {
        let mut again = true;
        loop {
            if let Some(way) = way {
                self.sign_in(way, login).or(Err(SignIn))?;
            }
            match self.send(headers) {
                // The system needs a new connection for the same sign-in.
                Err(e)
                    if again && e.raw_os_error() == Some(ERROR_WINHTTP_RESEND_REQUEST as i32) =>
                {
                    again = false;
                }
                sent => {
                    let status = sent.and_then(|()| self.status());
                    return status.map_err(|e| explain(e, self.direct));
                }
            }
        }
    }
    /// An answer without TLS comes from the proxy, not from the server.
    fn encrypted(&self) -> bool {
        let (mut bits, mut size) = (0u32, 4);
        let option = WINHTTP_OPTION_SECURITY_KEY_BITNESS;
        let buffer = (&raw mut bits).cast();
        unsafe { WinHttpQueryOption(self.request.0, option, buffer, &mut size) != 0 && bits > 0 }
    }
    fn offered(&self) -> u32 {
        let (mut ways, mut first, mut target) = (0, 0, 0);
        // It fails if the proxy names only unknown ways.
        unsafe { WinHttpQueryAuthSchemes(self.request.0, &mut ways, &mut first, &mut target) };
        ways
    }
    fn status(&self) -> io::Result<u32> {
        let (mut status, mut size) = (0u32, 4);
        let info = WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER;
        let buffer = (&raw mut status).cast();
        done(unsafe {
            WinHttpQueryHeaders(self.request.0, info, null(), buffer, &mut size, null_mut())
        })?;
        Ok(status)
    }
    fn header(&self, name: &str) -> Option<String> {
        let name = wide(name);
        let mut buffer = vec![0u16; 8192];
        let mut size = buffer.len() as u32 * 2;
        let info = WINHTTP_QUERY_CUSTOM;
        let start = buffer.as_mut_ptr().cast();
        let found = unsafe {
            WinHttpQueryHeaders(
                self.request.0,
                info,
                name.as_ptr(),
                start,
                &mut size,
                null_mut(),
            )
        };
        (found != 0).then(|| String::from_utf16_lossy(&buffer[..size as usize / 2]))
    }
}
impl Read for Request {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let (mut size, limit) = (0, buffer.len().min(1 << 30) as u32);
        let start = buffer.as_mut_ptr().cast();
        let mut read = done(unsafe { WinHttpReadData(self.request.0, start, limit, &mut size) });
        // WinHTTP does not report that the end is missing.
        if size == 0 && limit > 0 && self.left.is_some_and(|left| left > 0) && read.is_ok() {
            read = Err(io::Error::from_raw_os_error(
                ERROR_WINHTTP_CONNECTION_ERROR as i32,
            ));
        }
        read.map_err(|e| io::Error::other(explain(e, self.direct)))?;
        self.left = self.left.map(|left| left.saturating_sub(size.into()));
        Ok(size as usize)
    }
}

/// The same texts as for curl.
fn explain(error: io::Error, direct: bool) -> Error {
    let code = error.raw_os_error().unwrap_or(0);
    let same = match code as u32 {
        ERROR_WINHTTP_SECURE_FAILURE => 60,
        ERROR_WINHTTP_TIMEOUT => 28,
        ERROR_WINHTTP_NAME_NOT_RESOLVED | ERROR_WINHTTP_CANNOT_CONNECT => 5,
        _ if direct => 0,
        _ => return Error::msg(tr!("GitHub недоступен через прокси (WinHTTP {code}).", { code: code })),
    };
    failure(same, "", direct)
}

pub fn open(url: &str, accept: &str, timeout: &str, route: &Route) -> Result<Reply> {
    let timeout = timeout.parse::<i32>()? * 1000;
    let headers = wide(&format!("Accept: {accept}\r\n"));
    let (proxy, login) = split(route);
    let mut url = url.to_owned();
    let mut failed = 0;
    for _ in 0..20 {
        let address = url.strip_prefix("https://");
        let address = address.ok_or_else(|| failure(1, "", true))?;
        let (host, path) = address.split_at(address.find('/').unwrap_or(address.len()));
        let direct = route.address.is_empty() || excepted(host, &route.except);
        let (access, blameless) = if direct {
            (Access::Direct, true)
        } else if proxy.is_empty() {
            system(&url, host, timeout)?
        } else {
            (Access::Named(proxy.into(), String::new()), false)
        };
        let (mut request, status) = loop {
            // After a failed way Windows Server 2025 does not accept another one in the same request.
            let request = Request::new(host, path, timeout, &access, blameless);
            let request = request.map_err(|e| explain(e, blameless))?;
            let mut status = request.ask(&headers, None, &login)?;
            let mut way = 0;
            if status == 407 && !request.encrypted() {
                way = choose(request.offered(), failed, login.is_some()).ok_or(SignIn)?;
                status = request.ask(&headers, Some(way), &login)?;
            }
            if request.encrypted() {
                break (request, status);
            }
            if status != 407 {
                bail!(tr!("GitHub недоступен через прокси (HTTP {status}).", { status: status }));
            }
            failed |= way;
        };
        if !matches!(status, 301..=303 | 307 | 308) {
            let length = request.header("Content-Length");
            request.left = length.and_then(|value| value.trim().parse().ok());
            let spent = request.header("X-RateLimit-Remaining");
            let spent = spent.is_some_and(|value| value.trim() == "0");
            let total = request.left;
            return Ok(Reply::new(Box::new(request), status, total, spent));
        }
        // No address or a longer one than any real address.
        let next = request.header("Location");
        let next = next.context(tr!("GitHub вернул неверную ссылку для скачивания."))?;
        url = if next.starts_with('/') {
            format!("https://{host}{next}")
        } else {
            next
        };
    }
    bail!(tr!("GitHub недоступен. Повторите попытку."))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn logins() {
        for (address, login, host, name) in [
            ("http://", "", "", None),
            ("http://[::1]:1/", "", "[::1]:1", None),
            (
                "http://a%5Cb:%D1%8E%:@p:1",
                "",
                "p:1",
                Some(["a\\b", "ю%:"]),
            ),
            ("http://p:1", "D\\n:%41:b", "p:1", Some(["D\\n", "%41:b"])),
        ] {
            let route = Route {
                address: address.into(),
                except: String::new(),
                login: login.into(),
            };
            assert_eq!(split(&route), (host, name.map(|pair| pair.map(wide))));
        }
    }
    #[test]
    fn exceptions() {
        for (list, wanted) in [
            ("GitHub.com", true),
            ("x.test, .github.com", true),
            ("x,*", true),
            ("hub.com", false),
            ("", false),
        ] {
            assert_eq!(excepted("api.github.com", list), wanted, "{list}");
        }
    }
    #[test]
    fn every_way_once() {
        let order = |offered, login| {
            let mut failed = 0;
            let ways = std::iter::from_fn(|| {
                let way = choose(offered, failed, login)?;
                failed |= way;
                Some(way)
            });
            ways.take(9).collect::<Vec<_>>()
        };
        assert_eq!(order(31, true), WAYS[..3]);
        assert_eq!(order(31, false), WAYS[..2]);
        assert_eq!(order(WINHTTP_AUTH_SCHEME_BASIC, true), WAYS[3..]);
        assert!(order(WINHTTP_AUTH_SCHEME_BASIC, false).is_empty());
        let (negotiate, basic) = (WINHTTP_AUTH_SCHEME_NEGOTIATE, WINHTTP_AUTH_SCHEME_BASIC);
        assert_eq!(order(negotiate | basic, true), [negotiate, basic]);
        assert_eq!(order(negotiate | basic, false), [negotiate]);
        let digest = WINHTTP_AUTH_SCHEME_DIGEST;
        assert_eq!(order(digest | basic, true), [digest, basic]);
        assert!(order(digest | basic, false).is_empty());
        let all = negotiate | digest | basic;
        assert_eq!(order(all, true), [negotiate, digest, basic]);
        assert_eq!(order(all, false), [negotiate]);
        // The proxy cannot ask for Basic after NTLM.
        let after = choose(WINHTTP_AUTH_SCHEME_BASIC, WINHTTP_AUTH_SCHEME_NTLM, true);
        assert_eq!(after, None);
    }
    #[test]
    fn settings_of_windows() {
        let fixed = Access::Named("https=p:1".into(), "*.test".into());
        let access = |found: Option<Result<Vec<i32>, u32>>| {
            let (with, without) = (Some(fixed.clone()), None);
            [with, without].map(|fixed| system_access(found.clone(), fixed).ok())
        };
        let (http, socks) = (WINHTTP_INTERNET_SCHEME_HTTP, WINHTTP_INTERNET_SCHEME_SOCKS);
        let automatic = [Some(Access::Automatic), Some(Access::Automatic)];
        // The service is off, the proxy that is entered in Windows still works.
        let service = Some(Err(ERROR_WINHTTP_AUTO_PROXY_SERVICE_ERROR));
        for found in [None, service] {
            assert_eq!(
                access(found),
                [Some(fixed.clone()), Some(Access::Automatic)]
            );
        }
        for found in [
            Err(ERROR_WINHTTP_AUTODETECTION_FAILED),
            Err(ERROR_WINHTTP_UNABLE_TO_DOWNLOAD_SCRIPT),
            Ok(vec![0]),
            Ok(vec![http, socks]),
        ] {
            assert_eq!(access(Some(found)), automatic);
        }
        for found in [vec![], vec![socks], vec![socks, http]] {
            assert_eq!(access(Some(Ok(found))), [None, None]);
        }
    }
}
