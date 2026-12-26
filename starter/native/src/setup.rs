//! One private Python per profile and IDE architecture. Only the starter writes "current".
use crate::{
    app::parse,
    apps::{self, MARKER},
    areas::checked,
    download::{aside, check, last_stage, progress, receive},
    github, package, proxy, python,
};
use anyhow::{anyhow, ensure, Context, Error, Result};
use flate2::read::GzDecoder;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
};
use tempfile::NamedTempFile;

const BUILD: &str = "20261215";
fn refused() -> &'static str {
    tr!("Не удалось распаковать архив Python")
}
const PROGRAM: &str = if cfg!(windows) {
    "python/python.exe"
} else {
    "python/bin/python3"
};

struct Release {
    version: String,
    target: &'static str,
    size: u64,
    digest: String,
}

/// python-build-standalone, install_only_stripped. The native reader must match Python even under emulation.
fn release() -> Option<Release> {
    let (target, size, digest) = match apps::target().as_str() {
        "win-x64" => ("x86_64-pc-windows-msvc", 23_771_439,
            "2f672c11688b2da2978d8cdad544ae6b8260e015a913f0890b57855da0d7a69d"),
        "win-arm64" => ("aarch64-pc-windows-msvc", 22_747_385,
            "4293429d2be4d04c44dfa43310d4e58a96a4c15e57209285837b92fdf5bc04a6"),
        "linux-x64" => ("x86_64-unknown-linux-gnu", 32_766_168,
            "af8720bd1e0d71d84f3da6cbf0d8ac93fc1bc381e868f173c880a3f134bd0b19"),
        "linux-arm64" => ("aarch64-unknown-linux-gnu", 28_284_866,
            "0d5e1d3b73331d78d11d2d8653f20fb6efb1ac2fac62845cd7fdd87dc2da2758"),
        "mac-x64" => ("x86_64-apple-darwin", 24_054_998,
            "9e108fdb39f20ebcd1e618c3ece8d34e9b98731429e5f81729c867e94604b191"),
        "mac-arm64" => ("aarch64-apple-darwin", 24_151_264,
            "31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c"),
        _ => return None,
    };
    // Tests have a small archive of their own. A released program does not contain this branch.
    #[cfg(debug_assertions)]
    if let Ok(text) = std::env::var("BT_TEST_PYTHON") {
        let mut fields = text.split_whitespace();
        let version = fields.next()?;
        parse(version)?;
        return Some(Release {
            version: version.into(),
            target,
            size: fields.next()?.parse().ok()?,
            digest: fields.next()?.into(),
        });
    }
    Some(Release { version: "3.14.11".into(), target, size, digest: digest.into() })
}

pub fn offer() -> Option<Value> {
    let asset = release()?;
    Some(json!({"version":asset.version, "size":asset.size}))
}

fn parent(home: &Path) -> PathBuf {
    home.join("tools/python").join(apps::target())
}

fn build_name(name: &str) -> Option<([u32; 3], &str)> {
    let (version, rest) = name.split_once('-')?;
    let version = parse(version)?;
    let (build, suffix) = rest.split_once('-')?;
    if build.len() != 8 || !build.bytes().all(|b| b.is_ascii_digit())
        || suffix.len() != 6 || !suffix.bytes().all(|b| b.is_ascii_alphanumeric())
    {
        return None;
    }
    Some((version, build))
}

/// The file holds only the name of a sibling directory. Never take a path from a project.
fn current(home: &Path) -> Option<(PathBuf, bool)> {
    let folder = parent(home);
    let name = fs::read_to_string(checked(&folder.join("current")).ok()?).ok()?;
    let (version, build) = build_name(&name)?;
    let update = release().is_some_and(|r| (parse(&r.version), BUILD) > (Some(version), build));
    Some((checked(&folder.join(name)).ok()?, update))
}

pub fn installed(home: &Path, folder: &Path) -> Option<python::Python> {
    let (root, update) = current(home)?;
    let file = root.join(PROGRAM);
    // On Unix python3 is itself a link.
    let real = dunce::canonicalize(&file).ok()?;
    if !real.starts_with(&root) || !real.is_file() {
        return None;
    }
    let mut found = python::check(file, None, folder).ok()?;
    found.direct = true;
    found.update = update;
    Some(found)
}

fn failed(error: Error) -> Error {
    let text = format!("{error:#}").replace(tr!("выберите \"Из папки…\""), tr!("установите Python вручную"));
    anyhow!(tr!("Не удалось скачать Python с GitHub. {text}", { text: text }))
}

/// Keep only the compressed archive in memory. The unpacker reads exactly the bytes that passed SHA-256.
fn download(asset: &Release, route: proxy::Route, report: &dyn Fn(Value)) -> Result<Vec<u8>> {
    let name = format!(
        "cpython-{}%2B{BUILD}-{}-install_only_stripped.tar.gz",
        asset.version, asset.target
    );
    let url = format!("https://github.com/astral-sh/python-build-standalone/releases/download/{BUILD}/{name}");
    report(progress(tr!("Соединяемся с GitHub…"), 0, 0));
    let reply = aside(move || github::open(&url, "application/octet-stream", "60", &route))?;
    let reply = reply.map_err(failed)?;
    let mut data = Vec::with_capacity(asset.size as usize);
    receive(
        reply.take(asset.size + 1),
        |e| failed(e.into()),
        &mut data,
        (tr!("Скачиваем Python…"), asset.size),
        report,
    )?;
    report(progress(tr!("Проверяем SHA-256…"), 0, 0));
    ensure!(
        data.len() as u64 == asset.size && format!("{:x}", Sha256::digest(&data)) == asset.digest,
        tr!("Архив Python не прошёл проверку SHA-256. Повторите попытку.")
    );
    Ok(data)
}

fn unpack(data: &[u8], root: &Path) -> Result<()> {
    let mut archive = tar::Archive::new(GzDecoder::new(data));
    let mut files = vec![];
    #[cfg(unix)]
    let mut links = vec![];
    for entry in archive.entries()? {
        check()?;
        let mut entry = entry?;
        let name = std::str::from_utf8(&entry.path_bytes())?.trim_end_matches('/').to_owned();
        ensure!(package::safe(&name) && Path::new(&name).starts_with("python"), refused());
        let kind = entry.header().entry_type();
        files.push(name.clone());
        #[cfg(unix)]
        if kind.is_symlink() {
            let to = entry.link_name()?.context(refused())?;
            ensure!(to.is_relative(), refused());
            let file = root.join(name);
            fs::create_dir_all(file.parent().context(refused())?)?;
            links.push((file, to.to_str().context(refused())?.to_owned()));
            continue;
        }
        ensure!(kind.is_file() || kind.is_dir(), refused());
        ensure!(entry.unpack_in(root)?, refused());
    }
    #[cfg(unix)]
    package::create_links(root, &links)?;
    let marker = json!({"kind":"python", "files":files});
    File::create_new(root.join(MARKER))?.write_all(marker.to_string().as_bytes())?;
    Ok(())
}

#[cfg(target_os = "macos")]
fn idle(program: &Path) -> bool {
    // macOS allows opening a running executable for writing. lsof returns 1 for no matches.
    std::process::Command::new("/usr/sbin/lsof")
        .args(["-nP", "-t"]).arg(program).output()
        .is_ok_and(|out| out.status.code() == Some(1) && out.stdout.is_empty() && out.stderr.is_empty())
}

#[cfg(not(target_os = "macos"))]
fn idle(program: &Path) -> bool {
    File::options().write(true).open(program).is_ok()
}

/// Never touch a user's system Python, an extra file or a running interpreter.
fn remove_old(root: &Path) {
    let marker = fs::read(root.join(MARKER)).ok().and_then(|bytes| apps::read(&bytes));
    if marker.is_some_and(|m| m["kind"] == "python")
        && idle(&root.join(PROGRAM))
        && package::check_own(root).is_ok()
    {
        let _ = fs::remove_dir_all(root);
    }
}

/// The profile lock excludes other unpackers. Retry busy copies and interrupted extractions.
fn clean(parent: &Path) {
    let current = match fs::read_to_string(parent.join("current")) {
        Ok(name) => name,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(_) => return,
    };
    for item in fs::read_dir(parent).into_iter().flatten().flatten() {
        let name = item.file_name();
        let name = name.to_str().unwrap_or("");
        if name.eq_ignore_ascii_case(&current) || build_name(name).is_none()
            || !item.file_type().is_ok_and(|t| t.is_dir()) || checked(&item.path()).is_err()
        {
            continue;
        }
        let root = item.path();
        if root.join(MARKER).symlink_metadata().is_err_and(|e| e.kind() == std::io::ErrorKind::NotFound) {
            // Only the archive payload can be here before the marker is written.
            if fs::read_dir(&root).is_ok_and(|mut entries| entries.all(|e| e.is_ok_and(|f| f.file_name() == "python"))) {
                let _ = fs::remove_dir_all(root);
            }
        } else {
            remove_old(&root);
        }
    }
}

/// The window or the CLI holds the profile lock. A failure before publication leaves the old Python available.
pub fn run(home: &Path, session: &str, folder: &Path, report: &dyn Fn(Value)) -> Result<()> {
    let parent = checked(&parent(home))?;
    clean(&parent);
    match python::find(home, folder) {
        Ok(found) if !found.update => return Ok(()),
        Err(e) if !e.is::<python::Missing>() => return Err(e),
        _ => (),
    }
    let asset = release().context(tr!("Для этой системы нет сборки Python."))?;
    #[cfg(not(target_os = "macos"))]
    let previous = current(home);
    let data = download(&asset, proxy::saved_route(home, session)?, report)?;
    check()?;
    report(progress(tr!("Распаковываем Python…"), 0, 0));
    fs::create_dir_all(&parent).with_context(|| tr!("Не удалось создать папку \"{path}\"", { path: parent.display() }))?;
    let prefix = format!("{}-{BUILD}-", asset.version);
    let place = tempfile::Builder::new().prefix(&prefix).tempdir_in(&parent)
        .with_context(|| tr!("Не удалось создать временную папку в \"{path}\"", { path: parent.display() }))?;
    if let Err(e) = unpack(&data, place.path()) {
        check()?;
        return Err(if e.to_string() == refused() { e } else { e.context(refused()) });
    }
    report(progress(tr!("Проверяем Python…"), 0, 0));
    let program = place.path().join(PROGRAM);
    let found = python::check(program, None, folder).map_err(|_| {
        anyhow!(tr!("Скачанный Python не запускается. Возможно, его блокирует политика безопасности или антивирус."))
    })?;
    ensure!(found.version == asset.version, tr!("Версия Python не совпадает с выпуском."));
    let current = parent.join("current");
    let failed = || tr!("Не удалось сохранить \"{path}\"", { path: current.display() });
    let mut next = NamedTempFile::new_in(&parent).with_context(failed)?;
    let name = place.path().file_name().and_then(|n| n.to_str()).context(refused())?;
    next.write_all(name.as_bytes()).with_context(failed)?;
    check()?;
    report(last_stage(tr!("Завершаем установку…")));
    next.persist(&current).map_err(|e| e.error).with_context(failed)?;
    let _ = place.keep();
    // On macOS keep the last copy until the next installation, even between two Python processes.
    #[cfg(not(target_os = "macos"))]
    if let Some((old, _)) = previous {
        remove_old(&old);
    }
    Ok(())
}
