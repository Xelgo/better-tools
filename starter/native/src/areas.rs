//! Settings of workspaces: the same file, keys and answers as in workspace_mcp.py, which the IDE runs.
use anyhow::{bail, ensure, Context, Result};
use rusqlite::{Connection, ErrorCode, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs, io,
    net::TcpListener,
    path::{Path, PathBuf},
    time::Duration,
};

const FILE: &str = "workspace-mcp.sqlite3";
const THREADS: i64 = 16;
fn wrong_port() -> &'static str {
    tr!("Укажите порт MCP от 1 до 65535.")
}
fn wrong_threads() -> &'static str {
    tr!("Укажите целое число потоков SHA-256 от 1 до 32")
}

/// `None` keeps the saved value.
#[derive(Default)]
pub struct Options {
    port: Option<i64>,
    enabled: Option<bool>,
    threads: Option<i64>,
    pub designer_password_in_args: Option<bool>,
    pub debug_start: Option<bool>,
    pub terminate_sessions: Option<bool>,
    /// The MCP tools that the person has turned on or off. The others keep their state.
    pub tools: Vec<(String, bool)>,
}
impl Options {
    /// The arguments of workspace.py.
    pub fn parse(args: &[&str]) -> Result<Self> {
        let mut result = Self::default();
        let mut args = args.iter();
        while let Some(name) = args.next() {
            let mut number = |error| {
                args.next()
                    .and_then(|s| s.trim().parse().ok())
                    .context(error)
            };
            match *name {
                "--port" => result.port = Some(number(wrong_port())?),
                "--hash-threads" => result.threads = Some(number(wrong_threads())?),
                "--designer-password-in-args" => result.designer_password_in_args = Some(true),
                "--no-designer-password-in-args" => result.designer_password_in_args = Some(false),
                "--enable" => result.enabled = Some(true),
                "--disable" => result.enabled = Some(false),
                _ => bail!(tr!("Неизвестный параметр: {name}", { name: name })),
            }
        }
        Ok(result)
    }
}

/// Python ends the root of a share with a separator, but no other path.
#[cfg(windows)]
fn tidy(path: &Path) -> PathBuf {
    let mut path: PathBuf = path.components().collect();
    if path.components().count() == 1 {
        path.push(r"\");
    }
    path
}

/// `Path.resolve()` of Python. A path with the prefix `\\?\` keeps it, any other path gets none.
#[cfg(windows)]
pub fn resolve(path: &Path) -> Result<PathBuf> {
    let path = std::path::absolute(path)?;
    let found = fs::canonicalize(&path);
    let full = match &found {
        Ok(full) => full.clone(),
        // The end of the path does not exist, or its drive cannot tell the final name.
        Err(_) => path
            .ancestors()
            .skip(1)
            .find_map(|dir| {
                Some(
                    fs::canonicalize(dir)
                        .ok()?
                        .join(path.strip_prefix(dir).ok()?),
                )
            })
            .unwrap_or_else(|| path.clone()),
    };
    let full = tidy(&full);
    let short = crate::apps::short(&full);
    // Without the prefix a name like "NUL" or "a." means something else.
    let same = match fs::canonicalize(&short) {
        Ok(other) => tidy(&other) == full,
        Err(_) => found.is_err(),
    };
    let prefixed = path.to_string_lossy().starts_with(r"\\?\");
    Ok(if prefixed || !same {
        full
    } else {
        tidy(&short)
    })
}

/// `Path.resolve()` of Python. The system call would change the letter case in macOS.
#[cfg(not(windows))]
pub fn resolve(path: &Path) -> Result<PathBuf> {
    use std::path::Component;
    let parts = |path: &Path| -> Vec<PathBuf> {
        let parts = path.components().rev();
        parts.map(|c| c.as_os_str().into()).collect()
    };
    let mut rest = parts(&std::path::absolute(path)?);
    let (mut done, mut links) = (PathBuf::new(), 0);
    while let Some(part) = rest.pop() {
        match part.components().next() {
            // Only the target of a link can begin with it.
            Some(Component::CurDir) => continue,
            Some(Component::ParentDir) => {
                done.pop();
                continue;
            }
            _ => (),
        }
        let next = done.join(part);
        match fs::read_link(&next) {
            Ok(target) => {
                links += 1;
                ensure!(links < 100, tr!("Слишком много ссылок в пути \"{path}\"", { path: path.display() }));
                rest.extend(parts(&target));
            }
            Err(_) => done = next,
        }
    }
    Ok(done)
}

/// `os.path.normcase`: the system changes each letter alone, `to_lowercase` looks at its neighbours.
#[cfg(windows)]
fn normcase(path: &Path) -> Result<Vec<u8>> {
    use std::{
        ffi::OsString,
        os::windows::ffi::{OsStrExt, OsStringExt},
        ptr::null,
    };
    use windows_sys::Win32::Globalization::{
        LCMapStringEx, LCMAP_LOWERCASE, LOCALE_NAME_INVARIANT,
    };
    let text: Vec<u16> = path.as_os_str().encode_wide().collect();
    let mut lower = vec![0; text.len()];
    let size = i32::try_from(text.len())?;
    let done = unsafe {
        LCMapStringEx(
            LOCALE_NAME_INVARIANT,
            LCMAP_LOWERCASE,
            text.as_ptr(),
            size,
            lower.as_mut_ptr(),
            size,
            null(),
            null(),
            0,
        )
    };
    ensure!(done == size, io::Error::last_os_error());
    Ok(OsString::from_wide(&lower).into_encoded_bytes())
}
#[cfg(not(windows))]
fn normcase(path: &Path) -> Result<Vec<u8>> {
    Ok(path.as_os_str().as_encoded_bytes().into())
}

/// The same function as in storage.py: no link leads to a file of ours.
pub fn checked(path: &Path) -> Result<PathBuf> {
    let path: PathBuf = path.components().collect();
    ensure!(
        normcase(&resolve(&path)?)? == normcase(&path)?,
        tr!("Служебный путь не должен содержать ссылок: {path}", { path: path.display() })
    );
    Ok(path)
}

/// `root_key` in storage.py for a resolved path. Another key would give the workspace a second port.
pub fn key(_home: &Path, root: &Path) -> Result<String> {
    #[cfg(target_os = "macos")]
    let root = &crate::mac_path::workspace(_home, root.to_path_buf());
    resolved_key(root)
}

fn resolved_key(root: &Path) -> Result<String> {
    Ok(format!("{:x}", Sha256::digest(normcase(root)?)))
}

/// The old value lives in the registry of the IDE, see `load_registry` in storage.py.
fn legacy_threads(home: &Path, key: &str) -> Result<i64> {
    let read = |file: &Path| -> Result<Value> {
        let bytes = fs::read(file).with_context(|| tr!("Не удалось прочитать \"{path}\"", { path: file.display() }))?;
        serde_json::from_slice(&bytes).with_context(|| tr!("Повреждён файл \"{path}\"", { path: file.display() }))
    };
    let index = home.join("workspaces").join(format!("{key}.json"));
    if !index.is_file() {
        return Ok(THREADS);
    }
    let mut state = read(&index)?;
    if let Some(id) = state.get("storageId") {
        let id = id
            .as_str()
            .filter(|s| s.len() == 32 && s.bytes().all(|b| matches!(b, b'a'..=b'f' | b'0'..=b'9')));
        let id = id.context(tr!("Неверный идентификатор хранилища рабочей области"))?;
        let root = state["workspacePath"].as_str();
        let root = Path::new(root.with_context(|| tr!("Повреждён файл \"{path}\"", { path: index.display() }))?);
        for folder in [root.join(".BetterTools"), root.join(".build/BetterTools")] {
            let file = checked(&folder.join(id).join("workspace.json"))?;
            if file.try_exists()? {
                let saved = read(&file)?;
                ensure!(
                    saved["workspacePath"] == state["workspacePath"],
                    tr!("Корень рабочей области изменён")
                );
                state = saved;
                break;
            }
        }
    }
    let projects = state["projects"].as_array();
    let projects = projects.with_context(|| tr!("Повреждён файл \"{path}\"", { path: index.display() }))?;
    let count = |kind| {
        projects.iter().find_map(|p| {
            let same = p.get("kind").map_or("configuration" == kind, |k| k == kind);
            let count = p["hashThreads"].as_i64()?;
            (same && count != THREADS && (1..=32).contains(&count)).then_some(count)
        })
    };
    Ok(count("configuration")
        .or_else(|| count("extension"))
        .unwrap_or(THREADS))
}

/// One write transaction. The IDE, workspace.py and another starter wait for its end.
fn change<T>(home: &Path, work: impl FnOnce(&Transaction) -> Result<T>) -> Result<T> {
    let file = home.join(FILE);
    let run = || -> Result<T> {
        let mut db = Connection::open(&file)?;
        db.busy_timeout(Duration::from_secs(5))?;
        let db = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        for table in [
            "hash_settings (workspace TEXT PRIMARY KEY, threads INTEGER NOT NULL CHECK(threads BETWEEN 1 AND 32))",
            "persistent_connections (workspace TEXT PRIMARY KEY)",
            "designer_password_args (workspace TEXT PRIMARY KEY)",
            "mcp_permissions (workspace TEXT, action TEXT, allowed INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(workspace, action))",
            "settings (workspace TEXT PRIMARY KEY, port INTEGER UNIQUE NOT NULL, enabled INTEGER NOT NULL)",
        ] {
            db.execute(&format!("CREATE TABLE IF NOT EXISTS {table}"), [])?;
        }
        let has_value: bool = db.query_row(
            "SELECT EXISTS(SELECT 1 FROM pragma_table_info('mcp_permissions') WHERE name = 'allowed')",
            [],
            |row| row.get(0),
        )?;
        if !has_value {
            db.execute(
                "ALTER TABLE mcp_permissions ADD COLUMN allowed INTEGER NOT NULL DEFAULT 1",
                [],
            )?;
        }
        let result = work(&db)?;
        db.commit()?;
        Ok(result)
    };
    run().map_err(|e| {
        let text = match e.downcast_ref::<rusqlite::Error>() {
            None => return e,
            Some(cause) if cause.sqlite_error_code() == Some(ErrorCode::DatabaseBusy) => {
                tr!("Настройки рабочих областей заняты другой программой. Повторите через несколько секунд")
                    .into()
            }
            Some(_) => tr!("Не удалось открыть настройки рабочих областей \"{path}\"", { path: file.display() }),
        };
        e.context(text)
    })
}

/// Fails if the settings cannot be written now.
pub fn check(home: &Path) -> Result<()> {
    change(home, |_| Ok(()))
}

pub fn forget(home: &Path, key: &str) -> Result<Value> {
    change(home, |db| {
        for table in [
            "settings",
            "hash_settings",
            "persistent_connections",
            "designer_password_args",
            "mcp_permissions",
        ] {
            db.execute(&format!("DELETE FROM {table} WHERE workspace = ?"), [key])?;
        }
        Ok(json!({}))
    })
}

fn free_port(db: &Transaction, port: Option<i64>) -> Result<i64> {
    let valid = |port| u16::try_from(port).ok().filter(|port| *port > 0);
    let wanted = port.map_or(Some(0), valid).context(wrong_port())?;
    for _ in 0..100 {
        // Outside Windows the library also allows a port with closed connections, like the server of the IDE.
        let Ok(socket) = TcpListener::bind(("127.0.0.1", wanted)) else {
            bail!(tr!("Порт MCP {wanted} занят или недоступен. Укажите другой порт.", { wanted: wanted }));
        };
        let found = i64::from(socket.local_addr()?.port());
        let owner = db
            .query_row("SELECT 1 FROM settings WHERE port = ?", [found], |_| Ok(()))
            .optional()?;
        if owner.is_none() {
            return Ok(found);
        }
        ensure!(
            port.is_none(),
            tr!("Порт MCP {wanted} закреплён за другой рабочей областью.", { wanted: wanted })
        );
    }
    bail!(tr!("Не удалось подобрать свободный порт MCP. Укажите порт вручную."))
}

fn save(home: &Path, root: &Path, options: &Options, create: bool) -> Result<Value> {
    #[cfg(target_os = "macos")]
    let root = &crate::mac_path::workspace(home, root.to_path_buf());
    let key = resolved_key(root)?;
    change(home, |db| {
        let saved: Option<i64> = db
            .query_row(
                "SELECT threads FROM hash_settings WHERE workspace = ?",
                [&key],
                |row| row.get(0),
            )
            .optional()?;
        let threads = match options.threads.or(saved) {
            Some(count) => count,
            None => legacy_threads(home, &key)?,
        };
        ensure!((1..=32).contains(&threads), wrong_threads());
        if saved != Some(threads) {
            db.execute(
                "INSERT INTO hash_settings VALUES (?, ?) ON CONFLICT(workspace) DO UPDATE \
                 SET threads=excluded.threads",
                (&key, threads),
            )?;
        }
        let saved: Option<(i64, bool)> = db
            .query_row(
                "SELECT port, enabled FROM settings WHERE workspace = ?",
                [&key],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?;
        // The saved port may be busy: the workspace itself is open.
        let port = match saved {
            Some((port, _)) if options.port.is_none_or(|wanted| wanted == port) => port,
            _ => free_port(db, options.port)?,
        };
        let enabled = options.enabled.unwrap_or(saved.is_none_or(|(_, on)| on));
        if saved != Some((port, enabled)) {
            db.execute(
                "INSERT INTO settings VALUES (?, ?, ?) ON CONFLICT(workspace) DO UPDATE \
                 SET port=excluded.port, enabled=excluded.enabled",
                (&key, port, enabled),
            )?;
        }
        let in_args: bool = db.query_row(
            "SELECT EXISTS(SELECT 1 FROM designer_password_args WHERE workspace = ?)",
            [&key],
            |row| row.get(0),
        )?;
        let requested = options.designer_password_in_args.unwrap_or(in_args);
        if in_args != requested {
            let sql = if requested {
                "INSERT INTO designer_password_args VALUES (?)"
            } else {
                "DELETE FROM designer_password_args WHERE workspace = ?"
            };
            db.execute(sql, [&key])?;
        }
        if create {
            db.execute("DELETE FROM mcp_permissions WHERE workspace = ?", [&key])?;
        }
        let mut permissions = json!({});
        for (action, value) in [
            ("debugStart", options.debug_start),
            ("terminateSessions", options.terminate_sessions),
        ] {
            if let Some(allowed) = value {
                db.execute(
                    "INSERT INTO mcp_permissions (workspace, action, allowed) VALUES (?, ?, ?) \
                     ON CONFLICT(workspace, action) DO UPDATE SET allowed=excluded.allowed",
                    (&key, action, allowed),
                )?;
            }
            let allowed: bool = db.query_row(
                "SELECT EXISTS(SELECT 1 FROM mcp_permissions WHERE workspace = ? AND action = ? AND allowed = 1)",
                (&key, action),
                |row| row.get(0),
            )?;
            permissions[action] = json!(allowed);
        }
        // Only the names turned off are stored, like in workspace_mcp.py.
        for (name, on) in &options.tools {
            let sql = if *on {
                "DELETE FROM mcp_permissions WHERE workspace = ? AND action = ?"
            } else {
                "INSERT OR REPLACE INTO mcp_permissions (workspace, action, allowed) VALUES (?, ?, 0)"
            };
            db.execute(sql, (&key, format!("tool:{name}")))?;
        }
        let disabled = db
            .prepare(
                "SELECT substr(action, 6) FROM mcp_permissions \
                 WHERE workspace = ? AND action GLOB 'tool:*' AND allowed = 0 ORDER BY action",
            )?
            .query_map([&key], |row| row.get(0))?
            .collect::<rusqlite::Result<Vec<String>>>()?;
        Ok(
            json!({"workspacePath":root.to_string_lossy(),"port":port,"enabled":enabled,
            "hashThreads":threads,"designerPasswordInArgs":requested,"mcpPermissions":permissions,
            "mcpDisabledTools":disabled}),
        )
    })
}

pub fn existing(root: &Path) -> Result<PathBuf> {
    let root = resolve(root)?;
    ensure!(
        root.is_dir(),
        tr!("Нет папки рабочей области: {path}", { path: root.display() })
    );
    Ok(root)
}

pub fn settings(home: &Path, root: &Path, options: &Options) -> Result<Value> {
    save(home, &existing(root)?, options, false)
}

fn folder_error(path: &Path, kind: io::ErrorKind) -> String {
    match kind {
        io::ErrorKind::PermissionDenied => tr!("Нет прав на создание папки \"{path}\".", { path: path.display() }),
        io::ErrorKind::NotFound => tr!("Путь \"{path}\" недоступен. Проверьте подключение диска.", { path: path.display() }),
        io::ErrorKind::AlreadyExists | io::ErrorKind::NotADirectory =>
            tr!("Вместо папки в пути \"{path}\" указан файл или недоступная ссылка.", { path: path.display() }),
        _ => tr!("Не удалось создать папку \"{path}\"", { path: path.display() }),
    }
}

/// Only empty directories made by this request may be rolled back.
#[derive(Default)]
pub struct NewFolders(Vec<PathBuf>);

impl NewFolders {
    pub fn record(&mut self, path: &Path) {
        self.0.push(path.to_owned());
    }

    pub fn keep(&mut self) {
        self.0.clear();
    }

    pub fn parent(&mut self, path: &Path) -> Result<PathBuf> {
        ensure!(path.is_absolute() && !path.components().any(|c| c == std::path::Component::ParentDir),
                tr!("Укажите полный путь к папке без \"..\"."));
        let mut missing = Vec::new();
        for folder in path.ancestors() {
            match fs::metadata(folder) {
                Ok(info) if info.is_dir() => break,
                Ok(_) => bail!(folder_error(folder, io::ErrorKind::NotADirectory)),
                Err(e) if e.kind() == io::ErrorKind::NotFound && folder.parent().is_some()
                    && !(cfg!(target_os = "macos") && folder.parent() == Some(Path::new("/Volumes"))) => {
                    missing.push(folder);
                }
                Err(e) => {
                    let message = folder_error(folder, e.kind());
                    return Err(e).context(message);
                }
            }
        }
        for folder in missing.into_iter().rev() {
            match fs::create_dir(folder) {
                Ok(()) => self.record(folder),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists && folder.is_dir() => (),
                Err(e) => {
                    let message = folder_error(folder, e.kind());
                    return Err(e).context(message);
                }
            }
        }
        Ok(dunce::canonicalize(path)?)
    }
}

impl Drop for NewFolders {
    fn drop(&mut self) {
        for path in self.0.iter().rev() {
            let _ = fs::remove_dir(path);
        }
    }
}

pub fn create(home: &Path, root: &Path, options: &Options) -> Result<Value> {
    let root = resolve(root)?;
    let failed = || tr!("Не удалось создать папку \"{path}\"", { path: root.display() });
    fs::create_dir_all(root.parent().unwrap_or(&root)).with_context(failed)?;
    match fs::create_dir(&root) {
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists && root.is_dir() => {
            bail!(tr!("Такая папка уже есть. Используйте \"Добавить\" или измените название."))
        }
        Err(e) => {
            let message = folder_error(&root, e.kind());
            return Err(e).context(message);
        }
        Ok(()) => (),
    }
    // A previous workspace at this path may have allowed plaintext passwords.
    let options = Options {
        designer_password_in_args: Some(options.designer_password_in_args.unwrap_or(false)),
        tools: options.tools.clone(),
        ..*options
    };
    save(home, &root, &options, true).inspect_err(|_| {
        let _ = fs::remove_dir(&root);
    })
}

/// JSON for an MCP client. `script` belongs to the IDE that opens this workspace.
pub fn config(home: &Path, root: &Path, script: &Path) -> Result<Value> {
    let options = settings(home, root, &Options::default())?;
    ensure!(
        options["enabled"] == true,
        tr!("MCP отключён. Включите его в настройках рабочей области.")
    );
    let address = format!("http://127.0.0.1:{}", options["port"]);
    let args = json!([script.to_string_lossy(), address, key(home, &resolve(root)?)?]);
    Ok(json!({"mcpServers":{"better-tools":{"command":"node","args":args}}}))
}
