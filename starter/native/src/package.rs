//! The archive of a program and its unpacked folder. The same checks as in packages.py.
use crate::apps::{executable, main, read, resources, MARKER};
use anyhow::{anyhow, ensure, Context, Error, Result};
use serde_json::json;
use std::{
    collections::HashSet,
    fs::{self, File},
    io::{self, BufWriter, ErrorKind, Read, Write},
    path::{Path, PathBuf},
};
use zip::{result::ZipError, ZipArchive};

const REFUSED: &str = "Недопустимое содержимое пакета.";

/// The archive is to blame for these errors, but not for a full disk.
fn refused(error: impl Into<ZipError>) -> Error {
    use ErrorKind::*;
    match error.into() {
        ZipError::Io(e)
            if !matches!(
                e.kind(),
                AlreadyExists | InvalidData | InvalidInput | NotADirectory | UnexpectedEof
            ) =>
        {
            e.into()
        }
        _ => anyhow!(REFUSED),
    }
}

/// The name is allowed in every system.
fn ordinary(part: &str) -> bool {
    let name = part.split('.').next().unwrap_or("").to_ascii_lowercase();
    let port = name.strip_prefix("com").or(name.strip_prefix("lpt"));
    let device = matches!(name.as_str(), "con" | "prn" | "aux" | "nul")
        || port.is_some_and(|n| matches!(n.as_bytes(), [b'1'..=b'9']));
    !part.is_empty() && !part.ends_with(['.', ' ']) && !device
}

/// A plain relative path that leads only down the tree.
fn safe(path: &str) -> bool {
    path.split('/').all(ordinary) && !path.contains(|c: char| c < ' ' || "\\:<>\"|?*".contains(c))
}

#[cfg(unix)]
fn allow_run(file: &Path) -> io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(file, fs::Permissions::from_mode(0o755))
}

/// Returns the names of files and links as they are in the archive.
fn extract(archive: File, dest: &Path) -> Result<Vec<String>> {
    let mut package = ZipArchive::new(archive).map_err(refused)?;
    // The crate keeps only the last of the entries with one name.
    ensure!(!package.has_duplicate_names(), REFUSED);
    let mut files = vec![];
    let mut links = vec![];
    let mut total = 0u64;
    for index in 0..package.len() {
        let mut entry = package.by_index(index).map_err(refused)?;
        let name = entry.name().map_err(refused)?.into_owned();
        let path = name.trim_end_matches('/');
        let mode = entry.external_attributes() >> 16;
        // Frameworks in a macOS application need links.
        let link = mode & 0o170000 == 0o120000;
        total = total.saturating_add(entry.size());
        ensure!(
            safe(path) && !(link && cfg!(windows)) && total <= 2 << 30 && files.len() <= 20000,
            REFUSED
        );
        if name.ends_with('/') {
            continue;
        }
        let target = dest.join(path);
        fs::create_dir_all(target.parent().context(REFUSED)?).map_err(refused)?;
        if link {
            let mut to = String::new();
            ensure!(entry.size() <= 1024, REFUSED);
            entry.read_to_string(&mut to).map_err(refused)?;
            ensure!(safe(&to), REFUSED);
            links.push((target, to));
        } else {
            let file = File::create_new(&target).map_err(refused)?;
            let mut out = BufWriter::with_capacity(1 << 20, file);
            // The crate checks CRC and stops after the declared size.
            let size = io::copy(&mut entry, &mut out).map_err(refused)?;
            out.flush()?;
            ensure!(size == entry.size(), REFUSED);
            #[cfg(unix)]
            if mode & 0o111 != 0 {
                allow_run(&target)?;
            }
        }
        files.push(name);
    }
    // Links come last: no file can be written through them.
    #[cfg(unix)]
    {
        for (file, to) in &links {
            std::os::unix::fs::symlink(to, file).ok().context(REFUSED)?;
        }
        let dest = fs::canonicalize(dest)?;
        for (file, _) in &links {
            let real = fs::canonicalize(file).ok();
            ensure!(real.is_some_and(|p| p.starts_with(&dest)), REFUSED);
        }
    }
    Ok(files)
}

/// Unpacks the program of this version into an empty folder and adds the marker.
pub fn unpack(archive: File, dest: &Path, kind: &str, version: &str) -> Result<()> {
    let files = extract(archive, dest)?;
    let (exe, app) = (executable(kind), resources(kind));
    let metadata = fs::read(dest.join(&app).join("package.json")).unwrap_or_default();
    let metadata = read(&metadata).unwrap_or_default();
    ensure!(
        metadata["name"] == format!("better-tools-{kind}")
            && metadata["version"] == version
            && metadata["main"] == main(kind)
            && files.contains(&exe)
            && files.contains(&format!("{app}/{}", main(kind))),
        "Пакет не соответствует выбранной версии."
    );
    #[cfg(unix)]
    allow_run(&dest.join(exe))?;
    let marker = json!({"kind":kind,"version":version,"files":files});
    let mut file = File::create_new(dest.join(MARKER)).map_err(refused)?;
    file.write_all(marker.to_string().as_bytes())?;
    Ok(())
}

/// Never erase unrelated content even if a workspace was put in the application folder.
pub fn check_own(root: &Path) -> Result<()> {
    let marker = read(&fs::read(root.join(MARKER))?).unwrap_or_default();
    let mut files = HashSet::from([PathBuf::from(MARKER)]);
    let names = marker["files"].as_array().into_iter().flatten();
    files.extend(names.filter_map(|f| f.as_str()).map(PathBuf::from));
    let reader = Path::new(&resources("ide")).join("one-c");
    let cache = reader.join("__pycache__");
    let mut folders: HashSet<_> = files.iter().flat_map(|f| f.ancestors().skip(1)).collect();
    folders.insert(&cache);
    let compiled = |file: &Path| {
        let name = file.file_name().unwrap_or_default().to_string_lossy();
        let source = name.split('.').next().unwrap_or("").to_owned() + ".py";
        file.parent() == Some(cache.as_path())
            && name.ends_with(".pyc")
            && files.contains(&reader.join(source))
    };
    let mut queue = vec![root.to_owned()];
    while let Some(folder) = queue.pop() {
        for item in fs::read_dir(folder)? {
            let item = item?;
            let path = item.path();
            let info = item.metadata()?;
            let own = path.strip_prefix(root)?;
            // Finder leaves this file in every folder it has shown.
            let finder = cfg!(target_os = "macos") && info.is_file();
            let known = if info.is_dir() {
                folders.contains(own)
            } else {
                files.contains(own) || compiled(own) || finder && item.file_name() == ".DS_Store"
            };
            #[cfg(windows)]
            let known = {
                use std::os::windows::fs::MetadataExt;
                const REPARSE_POINT: u32 = 0x400;
                known && info.file_attributes() & REPARSE_POINT == 0
            };
            ensure!(
                known,
                "В папке IDE есть посторонние файлы. Перенесите их перед удалением.\n{}",
                path.display()
            );
            if info.is_dir() {
                queue.push(path);
            }
        }
    }
    Ok(())
}
