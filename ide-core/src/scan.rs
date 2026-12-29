use crate::module_index::ModuleIndex;
use pyo3::exceptions::{PyInterruptedError, PyValueError};
use pyo3::prelude::*;
use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::PathBuf;

pub fn check(stop: &Option<Py<PyAny>>) -> PyResult<()> {
    if let Some(event) = stop {
        Python::attach(|py| {
            if event.call_method0(py, "is_set")?.is_truthy(py)? {
                return Err(PyInterruptedError::new_err(()));
            }
            Ok(())
        })?;
    }
    Ok(())
}

#[cfg(windows)]
fn reserved(name: &str) -> bool {
    let stem = name
        .split('.')
        .next()
        .unwrap()
        .trim_end_matches(' ')
        .to_uppercase();
    matches!(
        stem.as_str(),
        "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
    ) || stem
        .strip_prefix("COM")
        .or_else(|| stem.strip_prefix("LPT"))
        .is_some_and(|n| n.chars().count() == 1 && "123456789¹²³".contains(n))
}

pub(crate) fn invalid(name: &str) -> bool {
    #[cfg(windows)]
    if reserved(name) {
        return true;
    }
    name.ends_with([' ', '.']) || name.bytes().any(|c| c < 32 || b"\\:<>\"|?*".contains(&c))
}

type Folders = Vec<(PathBuf, String)>;
type Files = HashMap<String, (u64, i128, u64)>;

#[pyfunction(signature = (folders, kinds, full, recursive, stop, modules=None))]
pub fn scan(
    py: Python<'_>,
    mut folders: Folders,
    kinds: HashSet<String>,
    full: bool,
    recursive: bool,
    stop: Option<Py<PyAny>>,
    modules: Option<&ModuleIndex>,
) -> PyResult<(Files, Folders)> {
    py.detach(move || {
        let mut children = Vec::new();
        let mut files = HashMap::new();
        while let Some((folder, prefix)) = folders.pop() {
            check(&stop)?;
            let mut listing = modules.and_then(|index| index.begin(&folder));
            for (i, entry) in fs::read_dir(&folder)?.enumerate() {
                if i % 512 == 511 {
                    check(&stop)?;
                }
                let entry = entry?;
                let name = entry
                    .file_name()
                    .into_string()
                    .map_err(|_| PyValueError::new_err("Недопустимое имя файла"))?;
                if crate::is_removal_name(&name) {
                    continue;
                }
                if name.starts_with('.')
                    || (prefix.is_empty()
                        && name != "Configuration.xml"
                        && !kinds.contains(&name.to_lowercase()))
                {
                    // Text search covers more names than the metadata inventory.
                    listing = None;
                    continue;
                }
                let rel = format!("{prefix}{name}");
                let info = entry.metadata()?;
                #[cfg(windows)]
                use std::os::windows::fs::MetadataExt;
                #[cfg(windows)]
                let linked = info.file_attributes() & 0x400 != 0;
                #[cfg(unix)]
                let linked = info.is_symlink();
                if linked {
                    return Err(PyValueError::new_err(format!(
                        "В метаданных обнаружена ссылка · {rel}"
                    )));
                }
                if let Some(listing) = &mut listing {
                    listing.record(&name, &info);
                }
                if invalid(&name) {
                    if full {
                        return Err(PyValueError::new_err(format!(
                            "Недопустимое имя файла · {rel}"
                        )));
                    }
                    continue;
                }
                if info.is_dir() {
                    if rel != "Configuration.xml"
                        && (full || !rel.eq_ignore_ascii_case("ext/parentconfigurations"))
                    {
                        let target = if recursive {
                            &mut folders
                        } else {
                            &mut children
                        };
                        target.push((entry.path(), format!("{rel}/")));
                    }
                } else if info.is_file() && (!prefix.is_empty() || rel == "Configuration.xml") {
                    // Match DirEntry.stat(), including its zero inode on Windows.
                    #[cfg(windows)]
                    let stamp = (
                        (i128::from(info.last_write_time()) - 116444736000000000) * 100,
                        0,
                    );
                    #[cfg(unix)]
                    let stamp = {
                        use std::os::unix::fs::MetadataExt;
                        (
                            i128::from(info.mtime()) * 1_000_000_000
                                + i128::from(info.mtime_nsec()),
                            info.ino(),
                        )
                    };
                    files.insert(rel, (info.len(), stamp.0, stamp.1));
                }
            }
            if let (Some(index), Some(listing)) = (modules, listing) {
                index.save(folder, listing);
            }
        }
        Ok((files, children))
    })
}
