//! Installed versions.
use crate::{
    app::parse,
    catalog::key,
    download::{aside, check, last_stage, progress, receive, Cancelled},
    github, package, proxy,
};
use anyhow::{anyhow, ensure, Context, Error, Result};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::{
    env::consts::ARCH,
    fs::{self, File},
    io::{self, Read, Write},
    path::{Component, Path, PathBuf},
    thread,
    time::{Duration, Instant},
};

const FILE: &str = "applications.json";
pub const MARKER: &str = ".better-tools-install.json";
/// Temporary folders hold the program in `app`. One of these files says that it can be deleted.
const ARCHIVE: &str = "download.zip";
const CHECKED: &str = "checked";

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
        tr!("Неизвестная версия.")
    );
    let root = parent.join(format!("better-tools-{kind}-{version}"));
    Ok(root.components().collect())
}

/// Python writes a network folder as `\\server\share`, Rust as `\\?\UNC\server\share`.
/// `dunce` would keep the prefix of a long path.
pub fn short(path: &Path) -> PathBuf {
    let Some(rest) = path.to_str().and_then(|s| s.strip_prefix(r"\\?\")) else {
        return path.into();
    };
    match rest.strip_prefix(r"UNC\") {
        Some(share) => format!(r"\\{share}").into(),
        None => rest.into(),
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
        result => result.with_context(|| tr!("Не удалось прочитать \"{path}\"", { path: file.display() }))?,
    };
    read(&bytes)
        .filter(|state| state["directory"].is_string() && state["ide"].is_object())
        .with_context(|| tr!("Повреждён список установленных версий.\n{path}", { path: file.display() }))
}

fn save(home: &Path, state: &Value) -> Result<()> {
    write(&home.join(FILE), state)
}

/// The old file stays whole until the new one takes its place.
pub fn write(file: &Path, data: &Value) -> Result<()> {
    let write = || -> Result<()> {
        let mut temp = tempfile::NamedTempFile::new_in(file.parent().context(tr!("Нет папки"))?)?;
        serde_json::to_writer_pretty(&mut temp, data)?;
        temp.as_file().sync_all()?;
        temp.persist(file).map_err(|e| e.error)?;
        Ok(())
    };
    write().with_context(|| tr!("Не удалось сохранить \"{path}\"", { path: file.display() }))
}

/// The record goes first. Without its folder it does no harm, but a folder without a record blocks the path.
fn record(
    home: &Path,
    old: &Value,
    new: &Value,
    publish: impl FnOnce() -> Result<()>,
) -> Result<()> {
    save(home, new)?;
    publish().inspect_err(|_| {
        let _ = save(home, old);
    })
}

fn snapshot(home: &Path, state: &Value) -> Result<Value> {
    let mut ide = Map::new();
    for (version, parent) in state["ide"].as_object().into_iter().flatten() {
        let parent = parent.as_str().context(tr!("Неверная папка IDE."))?;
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
        .context(tr!("Выберите папку для IDE."))?;
    state["directory"] = json!(short(&folder).to_str().context(tr!("Некорректный путь"))?);
    save(home, &state)?;
    snapshot(home, &state)
}

/// Where new versions come from.
#[derive(Clone)]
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

pub fn target() -> String {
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
    format!("{system}-{arch}")
}

/// The kind and the version when this is an archive for this system with a correct checksum.
fn package(name: &str, digest: &str) -> Option<Value> {
    let suffix = format!("-{}.zip", target());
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
            for asset in github::assets(route)? {
                let Some(mut item) = package(&asset.name, &asset.digest) else {
                    continue;
                };
                let same = |(old, _): &(Value, PathBuf)| {
                    old["kind"] == item["kind"] && old["version"] == item["version"]
                };
                if !found.iter().any(same) {
                    if let Some(date) = asset.date {
                        item["date"] = json!(date);
                    }
                    found.push((item, asset.id.to_string().into()));
                }
            }
        }
        Source::Folder(folder) => {
            let failed = || tr!("Не удалось прочитать \"{path}\"", { path: folder.display() });
            for item in fs::read_dir(folder).with_context(failed)? {
                let file = item.with_context(failed)?.path();
                let checksum = file.with_extension("zip.sha256");
                let name = file.file_name().and_then(|n| n.to_str()).unwrap_or("");
                if !name.ends_with(".zip") || !file.is_file() || !checksum.is_file() {
                    continue;
                }
                let bytes = fs::read(&checksum)
                    .with_context(|| tr!("Не удалось прочитать \"{path}\"", { path: checksum.display() }))?;
                let data = bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&bytes);
                let text = String::from_utf8_lossy(data);
                let digest = text.split_whitespace().next().unwrap_or("");
                if let Some(item) = package(name, digest) {
                    found.push((item, file));
                }
            }
        }
    }
    Ok(found)
}

pub fn catalog(source: Source, report: &dyn Fn(Value)) -> Result<Value> {
    let items = if matches!(source, Source::GitHub(_)) {
        report(progress(tr!("Соединяемся с GitHub…"), 0, 0));
        match aside(move || packages(&source)) {
            Err(e) if e.is::<Cancelled>() => {
                return Err(Cancelled(tr!("Проверка обновлений отменена.")).into())
            }
            result => result??,
        }
    } else {
        packages(&source)?
    };
    Ok(items.into_iter().map(|(item, _)| item).collect())
}

struct Hashing<'a>(&'a File, Sha256);
impl Write for Hashing<'_> {
    fn write(&mut self, part: &[u8]) -> io::Result<usize> {
        let size = self.0.write(part)?;
        self.1.update(&part[..size]);
        Ok(size)
    }
    fn flush(&mut self) -> io::Result<()> {
        self.0.flush()
    }
}

/// Checks the copy: nobody replaces it between the check and the unpacking.
/// `failed` explains an error of the source.
fn checked_copy(
    source: impl Read + Send + 'static,
    failed: impl Fn(io::Error) -> Error,
    target: &Path,
    digest: &str,
    stage: (&str, u64),
    report: &dyn Fn(Value),
) -> Result<File> {
    let write = || tr!("Не удалось записать \"{path}\"", { path: target.display() });
    let mut options = File::options();
    let copy = options
        .read(true)
        .write(true)
        .create_new(true)
        .open(target)
        .with_context(write)?;
    let mut both = Hashing(&copy, Sha256::new());
    receive(source, failed, &mut both, stage, report)?;
    ensure!(
        format!("{:x}", both.1.finalize()) == digest,
        tr!("Контрольная сумма пакета не совпала.")
    );
    Ok(copy)
}

/// Deletes our temporary folder. What is left after a failure still has the file that allows to delete it.
fn discard(temp: &Path) -> io::Result<()> {
    match fs::remove_dir_all(temp.join("app")) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => return Err(e),
        _ => (),
    }
    for file in [ARCHIVE, CHECKED] {
        let _ = fs::remove_file(temp.join(file));
    }
    fs::remove_dir(temp)
}

/// Deletes what interrupted operations have left. The caller holds the lock, so nobody uses these folders.
fn clean(parent: &Path) {
    for item in fs::read_dir(parent).into_iter().flatten().flatten() {
        let name = item.file_name();
        let name = name.to_str().unwrap_or("");
        let random = name
            .strip_prefix(".install-")
            .or(name.strip_prefix(".remove-"));
        let ours = random.is_some_and(|s| match s.len() {
            6 => s.bytes().all(|b| b.is_ascii_alphanumeric()),
            // From Python.
            8 => s
                .bytes()
                .all(|b| matches!(b, b'a'..=b'z' | b'0'..=b'9' | b'_')),
            _ => false,
        });
        if !ours || !item.file_type().is_ok_and(|t| t.is_dir()) {
            continue;
        }
        let temp = item.path();
        let allowed = [ARCHIVE, CHECKED].iter().any(|f| temp.join(f).is_file())
            || package::check_own(&temp.join("app")).is_ok();
        let _ = if allowed {
            discard(&temp)
        } else {
            // Somebody's files stay: this deletes only an empty folder.
            fs::remove_dir(&temp)
        };
    }
}

/// A folder on the same disk as the versions. It never disappears by itself: a removed IDE may wait there.
fn temporary(parent: &Path, prefix: &str) -> Result<PathBuf> {
    clean(parent);
    let temp = tempfile::Builder::new().prefix(prefix).tempdir_in(parent);
    let temp = temp.with_context(|| tr!("Не удалось создать временную папку в \"{path}\"", { path: parent.display() }))?;
    Ok(temp.keep())
}

/// The old folder of this version may be on a disk that is not connected now.
fn reachable(folder: &Path) -> bool {
    // Only Windows shows by the root of the path that the disk is here and the folder was deleted.
    folder.is_dir() || cfg!(windows) && folder.ancestors().last().is_some_and(Path::is_dir)
}

/// Installs a package. `digest` is the one that the user has seen in the list.
pub fn install(
    home: &Path,
    source: &Source,
    item: &[&str; 3],
    report: &dyn Fn(Value),
) -> Result<Value> {
    let [kind, version, digest] = *item;
    let old = load(home)?;
    let mut state = old.clone();
    let parent = match kind {
        "ide" => PathBuf::from(state["directory"].as_str().unwrap_or("")),
        _ => home.into(),
    };
    let dest = location(&parent, kind, version)?;
    let recorded = match kind {
        "ide" => old["ide"][version].as_str().map(Path::new) == Some(parent.as_path()),
        _ => old["starter"] == version,
    };
    if recorded && dest.is_dir() && plain(&dest) && installed(&parent, kind, version)?.is_none() {
        return Err(anyhow!(tr!(
            "Установка повреждена. Переместите папку целиком и повторите установку.\n{path}",
            { path: dest.display() }
        )));
    }
    // Windows can resolve only an existing folder, and this one may be new.
    let mut known = parent.ancestors();
    let known = known.find(|p| cfg!(not(windows)) || p.symlink_metadata().is_ok());
    ensure!(
        dest.symlink_metadata().is_err() && known.is_some_and(plain),
        tr!("Выберите другую папку для установки. Путь занят или изменился.\n{path}", { path: dest.display() })
    );
    if let Some(folder) = old["ide"][version].as_str().filter(|_| kind == "ide") {
        ensure!(
            Path::new(folder) == parent || reachable(Path::new(folder)),
            tr!("Эта версия IDE уже установлена в папку, которая сейчас недоступна.\n{folder}\nПодключите диск с этой папкой. Если папки больше нет, создайте её пустой и повторите установку.", { folder: folder })
        );
    }
    if let Source::GitHub(_) = source {
        report(progress(tr!("Соединяемся с GitHub…"), 0, 0));
    }
    let place = source.clone();
    let (_, file) = aside(move || packages(&place))??
        .into_iter()
        .find(|(p, _)| p["kind"] == kind && p["version"] == version && p["digest"] == digest)
        .context(tr!("Каталог выпусков изменился. Обновите список."))?;
    if kind == "ide" {
        state["ide"][version] = state["directory"].clone();
    } else {
        state["starter"] = json!(version);
    }
    fs::create_dir_all(&parent).with_context(|| tr!("Не удалось создать папку \"{path}\"", { path: parent.display() }))?;
    let temp = temporary(&parent, ".install-")?;
    let stage = temp.join("app");
    let copy = temp.join(ARCHIVE);
    let name = if kind == "ide" {
        "IDE"
    } else {
        tr!("стартер")
    };
    let archive = || match source {
        Source::Folder(_) => {
            let failed = |e: io::Error| Error::from(e).context(tr!("Не удалось прочитать \"{path}\"", { path: file.display() }));
            let archive = File::open(&file).map_err(failed)?;
            let stage = tr!("Копируем {name} {version}…", { name: name, version: version });
            let stage = (stage.as_str(), archive.metadata().map_err(failed)?.len());
            checked_copy(archive, failed, &copy, digest, stage, report)
        }
        Source::GitHub(route) => {
            let (id, route) = (file.to_string_lossy().parse()?, route.clone());
            let reply = aside(move || github::download(&route, id))??;
            let stage = tr!("Скачиваем {name} {version}…", { name: name, version: version });
            let stage = (stage.as_str(), reply.total);
            checked_copy(reply, Error::from, &copy, digest, stage, report)
        }
    };
    let result = archive().and_then(|archive| {
        fs::create_dir(&stage).with_context(|| tr!("Не удалось создать папку \"{path}\"", { path: stage.display() }))?;
        package::unpack(archive, &stage, kind, version, report)?;
        check()?;
        report(last_stage(tr!("Завершаем установку…")));
        record(home, &old, &state, || {
            fs::rename(&stage, &dest)
                .with_context(|| tr!("Не удалось переместить программу в \"{path}\"", { path: dest.display() }))
        })
    });
    let _ = discard(&temp);
    result?;
    snapshot(home, &state)
}

/// Windows does not let anyone write to a running program or move an open file,
/// in Linux a running program is a busy text file.
fn occupied(error: &io::Error) -> bool {
    let shared = cfg!(windows) && matches!(error.raw_os_error(), Some(32 | 33));
    let kinds = [
        io::ErrorKind::PermissionDenied,
        io::ErrorKind::ExecutableFileBusy,
    ];
    shared || kinds.contains(&error.kind())
}

fn busy(error: io::Error, root: &Path) -> Error {
    if occupied(&error) {
        return anyhow!(tr!("Закройте запущенную версию IDE и повторите удаление."));
    }
    Error::from(error).context(tr!("Не удалось переместить папку \"{path}\"", { path: root.display() }))
}

/// Returns the reason of the failure together with the place where the IDE is now.
fn put_back(stage: &Path, root: &Path, error: Error) -> Error {
    match fs::rename(stage, root) {
        // The foreign file has its old path again.
        Ok(()) => package::check_own(root).err().unwrap_or(error),
        Err(e) => error.context(format!(
            "{} ({e})",
            tr!("Не удалось вернуть папку IDE на место, теперь она здесь: \"{path}\"", { path: stage.display() })
        )),
    }
}

/// Takes the folder out of its place, but not if a foreign file has appeared there since the first check.
fn withdraw(root: &Path, stage: &Path) -> Result<()> {
    let exe = root.join(executable("ide"));
    let take = || {
        let opened = File::options().read(true).write(true).open(&exe);
        // The file must be closed again before its folder moves.
        opened.map(drop).and_then(|()| fs::rename(root, stage))
    };
    let begin = Instant::now();
    let mut moved = take();
    // In Windows the last processes of a closed IDE or an antivirus can hold its files a little longer.
    while cfg!(windows)
        && moved.as_ref().is_err_and(occupied)
        && begin.elapsed() < Duration::from_secs(3)
    {
        thread::sleep(Duration::from_millis(100));
        moved = take();
    }
    moved.map_err(|e| busy(e, root))?;
    package::check_own(stage).map_err(|e| put_back(stage, root, e))
}

pub fn remove(home: &Path, version: &str) -> Result<Value> {
    let mut state = load(home)?;
    let parent = state["ide"][version].as_str().map(PathBuf::from);
    let root = match &parent {
        Some(parent) => installed(parent, "ide", version)?,
        None => None,
    };
    let (Some(parent), Some(root)) = (parent, root) else {
        return Err(anyhow!(tr!("Эта версия IDE не установлена.")));
    };
    package::check_own(&root)?;
    if let Some(ide) = state["ide"].as_object_mut() {
        ide.remove(version);
    }
    let temp = temporary(&parent, ".remove-")?;
    let stage = temp.join("app");
    let result = withdraw(&root, &stage)
        .and_then(|()| save(home, &state).map_err(|e| put_back(&stage, &root, e)));
    if result.is_err() {
        // Not empty if the IDE could not return.
        let _ = fs::remove_dir(&temp);
    } else {
        // The version is removed. An antivirus can hold a file, then the next operation cleans up.
        let _ = File::create(temp.join(CHECKED));
        let _ = discard(&temp);
    }
    result?;
    snapshot(home, &state)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn write(root: &Path, names: &[&str]) {
        for name in names {
            let file = root.join(name);
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(file, "").unwrap();
        }
    }

    fn ide(root: &Path) {
        let exe = executable("ide");
        write(root, &[&exe]);
        let marker = json!({"kind":"ide","version":"1.2.3","files":[exe]});
        fs::write(root.join(MARKER), marker.to_string()).unwrap();
    }

    #[test]
    fn record_goes_first_and_returns() {
        let home = tempfile::tempdir().unwrap();
        let home = home.path();
        let [old, new] = [1, 2].map(|n| json!({"directory":"","ide":{},"n":n}));
        let result = record(home, &old, &new, || {
            assert_eq!(load(home)?, new);
            Err(anyhow!("reason"))
        });
        assert_eq!(result.unwrap_err().to_string(), "reason");
        assert_eq!(load(home).unwrap(), old);
    }

    #[test]
    fn foreign_file_after_the_check() {
        let folder = tempfile::tempdir().unwrap();
        let [root, stage] = ["ide", "stage"].map(|n| folder.path().join(n));
        ide(&root);
        write(&root, &["mine"]);
        let error = format!("{:#}", withdraw(&root, &stage).unwrap_err());
        assert!(error.contains("посторонние"), "{error}");
        assert!(
            error.contains(root.join("mine").to_str().unwrap()),
            "{error}"
        );
        assert!(root.join("mine").is_file() && !stage.exists());
        fs::remove_file(root.join("mine")).unwrap();
        withdraw(&root, &stage).unwrap();
        assert!(!root.exists());
    }

    #[cfg(windows)]
    #[test]
    fn closed_ide_holds_its_files_a_little_longer() {
        use std::os::windows::fs::OpenOptionsExt;
        let folder = tempfile::tempdir().unwrap();
        let [root, stage] = ["ide", "stage"].map(|n| folder.path().join(n));
        ide(&root);
        let exe = root.join(executable("ide"));
        let hold = || {
            let mut options = File::options();
            options.read(true).share_mode(0).open(&exe).unwrap()
        };
        let held = hold();
        let error = withdraw(&root, &stage).unwrap_err().to_string();
        assert!(error.contains("Закройте"), "{error}");
        drop(held);
        let held = hold();
        thread::spawn(move || {
            thread::sleep(Duration::from_millis(700));
            drop(held);
        });
        withdraw(&root, &stage).unwrap();
        assert!(!root.exists());
    }

    #[test]
    fn ide_that_cannot_return() {
        let folder = tempfile::tempdir().unwrap();
        let root = folder.path().join("ide");
        let stage = folder.path().join(".remove-abc123/app");
        ide(&stage);
        write(&stage, &["mine"]);
        write(&root, &["other"]);
        let error = format!("{:#}", put_back(&stage, &root, anyhow!("reason")));
        assert!(error.contains(stage.to_str().unwrap()), "{error}");
        assert!(error.ends_with(": reason"), "{error}");
        // The next operation must not delete it either.
        clean(folder.path());
        assert!(stage.join("mine").is_file() && root.join("other").is_file());
    }

    #[test]
    fn only_own_leftovers_are_cleaned() {
        let folder = tempfile::tempdir().unwrap();
        let parent = folder.path();
        for name in [".install-aB3dE6", ".install-ab_defg8", ".remove-Ab3dE6"] {
            write(&parent.join(name), &["download.zip", "app/a/b"]);
        }
        write(&parent.join(".remove-ab_defg8"), &["checked", "app/a"]);
        ide(&parent.join(".remove-aaaaaa/app"));
        fs::create_dir(parent.join(".install-aaaaaa")).unwrap();
        let foreign = [
            ".install-aB3dE",
            ".install-aB3dE67",
            ".install-aB_dE6",
            ".install-aB_defg9",
            ".remove-",
            "x.remove-aB3dE6",
            "install-aB3dE6",
            ".remover-aB3dE6",
        ];
        for name in foreign {
            write(&parent.join(name), &["download.zip", "checked", "app/a"]);
        }
        // The name is right, but nothing allows to delete the content.
        write(&parent.join(".remove-bbbbbb"), &["app/mine"]);
        write(&parent.join(".install-bbbbbb"), &["mine"]);
        write(parent, &[".install-cccccc"]);
        clean(parent);
        let mut left: Vec<_> = fs::read_dir(parent)
            .unwrap()
            .map(|item| item.unwrap().file_name().into_string().unwrap())
            .collect();
        left.sort();
        let mut want = foreign.to_vec();
        want.extend([".remove-bbbbbb", ".install-bbbbbb", ".install-cccccc"]);
        want.sort();
        assert_eq!(left, want);
        assert!(parent.join(".remove-bbbbbb/app/mine").is_file());
    }
}
