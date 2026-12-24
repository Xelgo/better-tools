//! Installed versions. The same rules, file and JSON as in packages.py.
use crate::{app::parse, catalog::key, github, package, proxy};
use anyhow::{anyhow, ensure, Context, Error, Result};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::{
    env::consts::ARCH,
    fs::{self, File},
    io::{self, Read, Write},
    path::{Component, Path, PathBuf},
};

const FILE: &str = "applications.json";
pub const MARKER: &str = ".better-tools-install.json";

fn product(kind: &str) -> &str {
    if kind == "ide" {
        "Better Tools IDE"
    } else {
        "Better Tools Starter"
    }
}
pub fn executable(kind: &str) -> String {
    let name = product(kind);
    if cfg!(target_os = "macos") {
        format!("{name}.app/Contents/MacOS/{name}")
    } else if cfg!(windows) {
        format!("{name}.exe")
    } else {
        format!("better-tools-{kind}")
    }
}
pub fn resources(kind: &str) -> String {
    if cfg!(target_os = "macos") {
        format!("{}.app/Contents/Resources/app", product(kind))
    } else {
        "resources/app".into()
    }
}

pub fn main(kind: &str) -> &str {
    if kind == "ide" {
        "out/main/ide.js"
    } else {
        "starter/main.cjs"
    }
}
fn location(parent: &Path, kind: &str, version: &str) -> Result<PathBuf> {
    ensure!(
        matches!(kind, "ide" | "starter") && parse(version).is_some(),
        "Неизвестная версия."
    );
    let root = parent.join(format!("better-tools-{kind}-{version}"));
    Ok(root.components().collect())
}

/// Python writes a network folder as `\\server\share`, Rust as `\\?\UNC\server\share`.
fn short(path: &Path) -> PathBuf {
    match path.to_str().and_then(|s| s.strip_prefix(r"\\?\UNC\")) {
        Some(rest) => format!(r"\\{rest}").into(),
        None => dunce::simplified(path).into(),
    }
}

/// There is no link on the way, like `path.resolve() == path` in Python.
fn plain(path: &Path) -> bool {
    if cfg!(windows) {
        return fs::canonicalize(path).is_ok_and(|p| key(&short(&p)) == key(&short(path)));
    }
    // macOS would return the name as it is on the disk, and another letter case would look like a link.
    path.is_absolute()
        && !path.components().any(|c| c == Component::ParentDir)
        && !path.ancestors().any(Path::is_symlink)
}

/// An editor could add the byte order mark. Python skips it too.
pub fn read(bytes: &[u8]) -> Option<Value> {
    serde_json::from_slice(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes)).ok()
}

fn installed(parent: &Path, kind: &str, version: &str) -> Result<Option<PathBuf>> {
    let root = location(parent, kind, version)?;
    let app = root.join(resources(kind));
    let required = [
        root.join(executable(kind)),
        app.join("package.json"),
        app.join(main(kind)),
    ];
    let marker = fs::read(root.join(MARKER));
    let valid = required.iter().all(|p| p.is_file() && plain(p))
        && marker
            .ok()
            .and_then(|bytes| read(&bytes))
            .is_some_and(|m| m["kind"] == kind && m["version"] == version);
    Ok(valid.then_some(root))
}

fn load(home: &Path) -> Result<Value> {
    let file = home.join(FILE);
    let bytes = match fs::read(&file) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => {
            let directory = home.join("IDE");
            return Ok(json!({"directory":directory.to_string_lossy(),"ide":{}}));
        }
        result => result.with_context(|| file.display().to_string())?,
    };
    read(&bytes)
        .filter(|state| state["directory"].is_string() && state["ide"].is_object())
        .with_context(|| format!("Повреждён список установленных версий.\n{}", file.display()))
}

fn save(home: &Path, state: &Value) -> Result<()> {
    write(&home.join(FILE), state)
}

/// The old file stays whole until the new one takes its place.
pub fn write(file: &Path, data: &Value) -> Result<()> {
    let mut temp = tempfile::NamedTempFile::new_in(file.parent().context("Нет папки")?)?;
    serde_json::to_writer_pretty(&mut temp, data)?;
    temp.as_file().sync_all()?;
    temp.persist(file)?;
    Ok(())
}

fn snapshot(home: &Path, state: &Value) -> Result<Value> {
    let mut ide = Map::new();
    for (version, parent) in state["ide"].as_object().into_iter().flatten() {
        let parent = parent.as_str().context("Неверная папка IDE.")?;
        if let Some(root) = installed(Path::new(parent), "ide", version)? {
            let exe = root.join(executable("ide"));
            ide.insert(version.clone(), json!(exe.to_string_lossy()));
        }
    }
    let mut update = state["starter"].as_str().filter(|v| !v.is_empty());
    let mut path = None;
    if let Some(version) = update {
        path = installed(home, "starter", version)?.map(|root| root.join(executable("starter")));
        update = update.filter(|_| path.is_some());
    }
    let path = path.as_ref().map(|p| p.to_string_lossy());
    Ok(json!({"directory":state["directory"],"ide":ide,"update":update,"starterPath":path}))
}

pub fn list(home: &Path) -> Result<Value> {
    snapshot(home, &load(home)?)
}

/// Chooses the folder for the next installations.
pub fn directory(home: &Path, folder: &Path) -> Result<Value> {
    let mut state = load(home)?;
    let folder = fs::canonicalize(folder)
        .ok()
        .filter(|p| p.is_dir())
        .context("Выберите папку для IDE.")?;
    state["directory"] = json!(short(&folder).to_str().context("Некорректный путь")?);
    save(home, &state)?;
    snapshot(home, &state)
}

/// Where new versions come from.
pub enum Source {
    Folder(PathBuf),
    GitHub(proxy::Route),
}
impl Source {
    /// No folder means GitHub.
    pub fn new(home: &Path, folder: &str, session: &str) -> Result<Self> {
        Ok(if folder.is_empty() {
            Self::GitHub(proxy::saved_route(home, session)?)
        } else {
            Self::Folder(folder.into())
        })
    }
}

/// The kind and the version when this is an archive for this system with a correct checksum.
fn package(name: &str, digest: &str) -> Option<Value> {
    let system = if cfg!(windows) {
        "win"
    } else if cfg!(target_os = "macos") {
        "mac"
    } else {
        "linux"
    };
    let arch = match ARCH {
        "x86_64" => "x64",
        "aarch64" => "arm64",
        other => other,
    };
    let suffix = format!("-{system}-{arch}.zip");
    let name = name.strip_prefix("better-tools-")?.strip_suffix(&suffix)?;
    let (kind, version) = name.split_once('-')?;
    let known = matches!(kind, "ide" | "starter") && parse(version).is_some();
    let hash = digest.len() == 64
        && digest
            .bytes()
            .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
    (known && hash).then(|| json!({"kind":kind,"version":version,"digest":digest}))
}

/// Every version with its file, or with the number of its file on GitHub.
fn packages(source: &Source) -> Result<Vec<(Value, PathBuf)>> {
    let mut found: Vec<(Value, PathBuf)> = vec![];
    match source {
        Source::GitHub(route) => {
            for (name, digest, id) in github::assets(route)? {
                let Some(item) = package(&name, &digest) else {
                    continue;
                };
                let same = |(old, _): &(Value, PathBuf)| {
                    old["kind"] == item["kind"] && old["version"] == item["version"]
                };
                if !found.iter().any(same) {
                    found.push((item, id.to_string().into()));
                }
            }
        }
        Source::Folder(folder) => {
            for item in fs::read_dir(folder).with_context(|| folder.display().to_string())? {
                let file = item?.path();
                let checksum = file.with_extension("zip.sha256");
                let name = file.file_name().and_then(|n| n.to_str()).unwrap_or("");
                if !name.ends_with(".zip") || !file.is_file() || !checksum.is_file() {
                    continue;
                }
                let text = fs::read_to_string(&checksum)?;
                let digest = text.split_whitespace().next().unwrap_or("");
                if let Some(item) = package(name, digest) {
                    found.push((item, file));
                }
            }
        }
    }
    Ok(found)
}

pub fn catalog(source: &Source) -> Result<Value> {
    Ok(packages(source)?
        .into_iter()
        .map(|(item, _)| item)
        .collect())
}

/// Checks the copy: nobody replaces it between the check and the unpacking.
fn checked_copy(mut source: impl Read, target: &Path, digest: &str) -> Result<File> {
    let mut options = File::options();
    let mut copy = options
        .read(true)
        .write(true)
        .create_new(true)
        .open(target)?;
    let mut hash = Sha256::new();
    let mut buffer = vec![0; 1 << 20];
    loop {
        let size = source.read(&mut buffer)?;
        if size == 0 {
            break;
        }
        hash.update(&buffer[..size]);
        copy.write_all(&buffer[..size])?;
    }
    ensure!(
        format!("{:x}", hash.finalize()) == digest,
        "Контрольная сумма пакета не совпала."
    );
    Ok(copy)
}

/// Installs a package. `digest` is the one that the user has seen in the list.
pub fn install(home: &Path, source: &Source, item: &[&str; 3]) -> Result<Value> {
    let [kind, version, digest] = *item;
    let mut state = load(home)?;
    let parent = match kind {
        "ide" => PathBuf::from(state["directory"].as_str().unwrap_or("")),
        _ => home.into(),
    };
    let dest = location(&parent, kind, version)?;
    // Windows can resolve only an existing folder, and this one may be new.
    let mut known = parent.ancestors();
    let known = known.find(|p| cfg!(not(windows)) || p.symlink_metadata().is_ok());
    ensure!(
        dest.symlink_metadata().is_err() && known.is_some_and(plain),
        "Выберите другую папку для установки. Путь занят или изменился.\n{}",
        dest.display()
    );
    let wanted = json!({"kind":kind,"version":version,"digest":digest});
    let (_, file) = packages(source)?
        .into_iter()
        .find(|(item, _)| *item == wanted)
        .context("Каталог выпусков изменился. Обновите список.")?;
    fs::create_dir_all(&parent)?;
    let temp = tempfile::Builder::new()
        .prefix(".install-")
        .tempdir_in(&parent)?;
    let copy = temp.path().join("download.zip");
    let archive = match source {
        Source::Folder(_) => checked_copy(File::open(file)?, &copy, digest)?,
        Source::GitHub(route) => {
            let id = file.to_string_lossy().parse()?;
            checked_copy(github::download(route, id)?, &copy, digest)?
        }
    };
    let stage = temp.path().join("app");
    fs::create_dir(&stage)?;
    package::unpack(archive, &stage, kind, version)?;
    fs::rename(&stage, &dest)?;
    if kind == "ide" {
        state["ide"][version] = state["directory"].clone();
    } else {
        state["starter"] = json!(version);
    }
    if let Err(error) = save(home, &state) {
        fs::rename(&dest, &stage)?;
        return Err(error);
    }
    snapshot(home, &state)
}

/// Windows does not let anyone write to a running program or move an open file,
/// in Linux a running program is a busy text file.
fn busy(error: io::Error) -> Error {
    let shared = cfg!(windows) && matches!(error.raw_os_error(), Some(32 | 33));
    match error.kind() {
        io::ErrorKind::PermissionDenied | io::ErrorKind::ExecutableFileBusy => (),
        _ if shared => (),
        _ => return error.into(),
    }
    anyhow!("Закройте запущенную версию IDE и повторите удаление.")
}

pub fn remove(home: &Path, version: &str) -> Result<Value> {
    let mut state = load(home)?;
    let parent = state["ide"][version].as_str().map(PathBuf::from);
    let root = match &parent {
        Some(parent) => installed(parent, "ide", version)?,
        None => None,
    };
    let (Some(parent), Some(root)) = (parent, root) else {
        return Err(anyhow!("Эта версия IDE не установлена."));
    };
    package::check_own(&root)?;
    let temp = tempfile::Builder::new()
        .prefix(".remove-")
        .tempdir_in(parent)?;
    let stage = temp.path().join("app");
    let exe = root.join(executable("ide"));
    let opened = File::options().read(true).write(true).open(exe);
    // The file must be closed again before its folder moves.
    let moved = opened.map(drop).and_then(|()| fs::rename(&root, &stage));
    moved.map_err(busy)?;
    if let Some(ide) = state["ide"].as_object_mut() {
        ide.remove(version);
    }
    if let Err(error) = save(home, &state) {
        fs::rename(&stage, &root)?;
        return Err(error);
    }
    temp.close()?;
    snapshot(home, &state)
}
