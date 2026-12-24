//! Installed versions. The same rules, file and JSON as in packages.py.
use crate::{app::parse, catalog::key};
use anyhow::{ensure, Context, Result};
use serde_json::{json, Map, Value};
use std::{
    fs, io,
    path::{Component, Path, PathBuf},
};

const FILE: &str = "applications.json";

fn product(kind: &str) -> &str {
    if kind == "ide" {
        "Better Tools IDE"
    } else {
        "Better Tools Starter"
    }
}
fn executable(kind: &str) -> String {
    let name = product(kind);
    if cfg!(target_os = "macos") {
        format!("{name}.app/Contents/MacOS/{name}")
    } else if cfg!(windows) {
        format!("{name}.exe")
    } else {
        format!("better-tools-{kind}")
    }
}
fn resources(kind: &str) -> String {
    if cfg!(target_os = "macos") {
        format!("{}.app/Contents/Resources/app", product(kind))
    } else {
        "resources/app".into()
    }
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
fn read(bytes: &[u8]) -> Option<Value> {
    serde_json::from_slice(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes)).ok()
}

fn installed(parent: &Path, kind: &str, version: &str) -> Result<Option<PathBuf>> {
    ensure!(parse(version).is_some(), "Неизвестная версия.");
    let root = parent.join(format!("better-tools-{kind}-{version}"));
    let root: PathBuf = root.components().collect();
    let app = root.join(resources(kind));
    let entry = if kind == "ide" {
        "out/main/ide.js"
    } else {
        "starter/main.cjs"
    };
    let required = [
        root.join(executable(kind)),
        app.join("package.json"),
        app.join(entry),
    ];
    let marker = fs::read(root.join(".better-tools-install.json"));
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
    let mut temp = tempfile::NamedTempFile::new_in(home)?;
    serde_json::to_writer_pretty(&mut temp, &state)?;
    temp.as_file().sync_all()?;
    temp.persist(home.join(FILE))?;
    snapshot(home, &state)
}
