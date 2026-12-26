//! The archive of a program and its unpacked folder.
use crate::{
    apps::{executable, main, read, resources, MARKER},
    download::{check, Pace},
};
use anyhow::{anyhow, ensure, Context, Error, Result};
use serde_json::{json, Value};
use std::{
    collections::HashSet,
    fs::{self, File},
    io::{self, BufWriter, ErrorKind, Read, Write},
    path::{Path, PathBuf},
};
use zip::{result::ZipError, ZipArchive};

fn invalid_package() -> &'static str {
    tr!("Недопустимое содержимое пакета.")
}
const MAX_SIZE: u64 = 2 << 30;

/// The archive is to blame for these errors, but not for a full disk.
fn refused(error: impl Into<ZipError>, path: &Path) -> Error {
    use ErrorKind::*;
    match error.into() {
        ZipError::Io(e)
            if !matches!(
                e.kind(),
                AlreadyExists | InvalidData | InvalidInput | NotADirectory | UnexpectedEof
            ) =>
        {
            Error::from(e).context(tr!("Не удалось распаковать \"{path}\"", { path: path.display() }))
        }
        _ => anyhow!(invalid_package()),
    }
}

/// The name is allowed in every system.
fn ordinary(part: &str) -> bool {
    let name = part.split('.').next().unwrap_or("").to_ascii_lowercase();
    let name = name.trim_end_matches(' ');
    let port = name.strip_prefix("com").or(name.strip_prefix("lpt"));
    let number =
        port.and_then(|n| n.strip_prefix(|c: char| matches!(c, '1'..='9' | '¹' | '²' | '³')));
    let device = matches!(name, "con" | "prn" | "aux" | "nul") || number == Some("");
    !part.is_empty() && !part.ends_with(['.', ' ']) && !device
}

/// A plain relative path that leads only down the tree.
pub fn safe(path: &str) -> bool {
    path.split('/').all(ordinary) && !path.contains(|c: char| c < ' ' || "\\:<>\"|?*".contains(c))
}

#[cfg(unix)]
pub fn allow_run(file: &Path) -> io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(file, fs::Permissions::from_mode(0o755))
}

/// Links come last: no file can be written through them.
#[cfg(unix)]
pub fn create_links(dest: &Path, links: &[(PathBuf, String)]) -> Result<()> {
    for (file, to) in links {
        std::os::unix::fs::symlink(to, file).ok().context(invalid_package())?;
    }
    let dest = fs::canonicalize(dest).with_context(|| tr!("Не удалось прочитать \"{path}\"", { path: dest.display() }))?;
    for (file, _) in links {
        let real = fs::canonicalize(file).ok();
        ensure!(real.is_some_and(|p| p.starts_with(&dest)), invalid_package());
    }
    Ok(())
}

/// Returns the names of files and links as they are in the archive.
fn extract(
    archive: File,
    dest: &Path,
    max_size: u64,
    report: &dyn Fn(Value),
) -> Result<Vec<String>> {
    let mut package = ZipArchive::new(archive).map_err(|e| refused(e, dest))?;
    // The crate keeps only the last of the entries with one name.
    ensure!(!package.has_duplicate_names(), invalid_package());
    let mut files = vec![];
    let mut links = vec![];
    let mut total = 0u64;
    let mut pace = Pace::new();
    let show = |percent| {
        report(json!({"progress":{"step":tr!("Проверяем и распаковываем пакет…"),"percent":percent}}))
    };
    show(0);
    for index in 0..package.len() {
        check()?;
        if pace.due() {
            show(index * 100 / package.len());
        }
        let mut entry = package.by_index(index).map_err(|e| refused(e, dest))?;
        let name = entry.name().map_err(|e| refused(e, dest))?.into_owned();
        let path = name.trim_end_matches('/');
        let mode = entry.external_attributes() >> 16;
        // Frameworks in a macOS application need links.
        let link = mode & 0o170000 == 0o120000;
        total = total.saturating_add(entry.size());
        ensure!(
            safe(path) && !(link && cfg!(windows)) && total <= max_size && files.len() <= 20000,
            invalid_package()
        );
        if name.ends_with('/') {
            continue;
        }
        let target = dest.join(path);
        let failed = |e: io::Error| refused(e, &target);
        fs::create_dir_all(target.parent().context(invalid_package())?).map_err(failed)?;
        if link {
            let mut to = String::new();
            ensure!(entry.size() <= 1024, invalid_package());
            entry.read_to_string(&mut to).map_err(failed)?;
            ensure!(safe(&to), invalid_package());
            links.push((target.clone(), to));
        } else {
            let file = File::create_new(&target).map_err(failed)?;
            let mut out = BufWriter::with_capacity(1 << 20, file);
            // The crate checks CRC and stops after the declared size.
            let size = io::copy(&mut entry, &mut out).map_err(failed)?;
            out.flush().map_err(failed)?;
            ensure!(size == entry.size(), invalid_package());
            #[cfg(unix)]
            if mode & 0o111 != 0 {
                allow_run(&target).map_err(failed)?;
            }
        }
        files.push(name);
    }
    #[cfg(unix)]
    create_links(dest, &links)?;
    Ok(files)
}

/// Unpacks the program of this version into an empty folder and adds the marker.
pub fn unpack(
    archive: File,
    dest: &Path,
    kind: &str,
    version: &str,
    report: &dyn Fn(Value),
) -> Result<()> {
    let files = extract(archive, dest, MAX_SIZE, report)?;
    let (exe, app) = (executable(kind), resources(kind));
    let metadata = fs::read(dest.join(&app).join("package.json")).unwrap_or_default();
    let metadata = read(&metadata).unwrap_or_default();
    ensure!(
        metadata["name"] == format!("better-tools-{kind}")
            && metadata["version"] == version
            && metadata["main"] == main(kind)
            && files.contains(&exe)
            && files.contains(&format!("{app}/{}", main(kind))),
        tr!("Пакет не соответствует выбранной версии.")
    );
    #[cfg(unix)]
    {
        let exe = dest.join(exe);
        allow_run(&exe).map_err(|e| refused(e, &exe))?;
    }
    let marker = json!({"kind":kind,"version":version,"files":files});
    let path = dest.join(MARKER);
    let mut file = File::create_new(&path).map_err(|e| refused(e, &path))?;
    file.write_all(marker.to_string().as_bytes())
        .map_err(|e| refused(e, &path))
}

/// Never erase unrelated content even if a workspace was put in the application folder.
pub fn check_own(root: &Path) -> Result<()> {
    let failed = |path: &Path| tr!("Не удалось прочитать \"{path}\"", { path: path.display() });
    let marker = root.join(MARKER);
    let marker = fs::read(&marker).with_context(|| failed(&marker))?;
    let marker = read(&marker).unwrap_or_default();
    let python = marker["kind"] == "python";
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
        if python {
            let Some(parent) = file.parent() else { return false };
            return name.ends_with(".pyc") && parent.ends_with("__pycache__")
                && parent.parent().is_some_and(|dir| files.contains(&dir.join(source)));
        }
        file.parent() == Some(cache.as_path())
            && name.ends_with(".pyc")
            && files.contains(&reader.join(source))
    };
    let mut queue = vec![root.to_owned()];
    while let Some(folder) = queue.pop() {
        for item in fs::read_dir(&folder).with_context(|| failed(&folder))? {
            let item = item.with_context(|| failed(&folder))?;
            let path = item.path();
            let info = item.metadata().with_context(|| failed(&path))?;
            let own = path.strip_prefix(root)?;
            // Finder leaves this file in every folder it has shown.
            let finder = cfg!(target_os = "macos") && info.is_file();
            let known = if info.is_dir() {
                folders.contains(own)
                    || python && (files.contains(own) || own.ends_with("__pycache__"))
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
                tr!("В папке IDE есть посторонние файлы. Перенесите их перед удалением.\n{path}", { path: path.display() })
            );
            if info.is_dir() {
                queue.push(path);
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn limit_is_for_the_sum_of_sizes() {
        let folder = tempfile::tempdir().unwrap();
        let archive = folder.path().join("zip");
        let mut package = zip::ZipWriter::new(File::create(&archive).unwrap());
        for name in ["a", "b"] {
            let options = zip::write::SimpleFileOptions::default();
            package.start_file(name, options).unwrap();
            package.write_all(&[0; 10]).unwrap();
        }
        package.finish().unwrap();
        for (limit, good) in [(19, false), (20, true)] {
            let dest = folder.path().join(limit.to_string());
            fs::create_dir(&dest).unwrap();
            let result = extract(File::open(&archive).unwrap(), &dest, limit, &|_| ());
            assert_eq!(result.is_ok(), good, "{limit}");
        }
    }

    #[test]
    #[cfg(unix)]
    fn link_to_the_outside() {
        let folder = tempfile::tempdir().unwrap();
        let dest = folder.path().join("app");
        fs::create_dir(&dest).unwrap();
        for file in [folder.path().join("file"), dest.join("file")] {
            fs::write(file, "").unwrap();
        }
        create_links(&dest, &[(dest.join("good"), "file".into())]).unwrap();
        create_links(&dest, &[(dest.join("bad"), "../file".into())]).unwrap_err();
    }
}
