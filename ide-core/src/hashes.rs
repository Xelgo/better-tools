use crate::scan::check;
use pyo3::prelude::*;
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fs::File;
use std::io::Read;
use std::path::{Path, PathBuf};

#[pyfunction]
pub fn file_digest(py: Python<'_>, path: PathBuf, stop: Option<Py<PyAny>>) -> PyResult<String> {
    py.detach(move || {
        let mut file = File::open(path)?;
        let mut hash = Sha256::new();
        let mut buffer = vec![0; 256 * 1024];
        loop {
            let count = file.read(&mut buffer)?;
            if count == 0 {
                break;
            }
            check(&stop)?;
            hash.update(&buffer[..count]);
        }
        Ok(format!("{:x}", hash.finalize()))
    })
}

#[cfg(windows)]
pub(crate) fn stamp(path: &Path) -> PyResult<Option<Vec<u64>>> {
    use pyo3::exceptions::PyValueError;
    use std::os::windows::ffi::OsStrExt;
    use std::sync::OnceLock;
    use windows_sys::core::{s, w};
    use windows_sys::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress};

    type Query = unsafe extern "system" fn(*const u16, i32, *mut u64, u32) -> i32;
    static QUERY: OnceLock<Option<Query>> = OnceLock::new();
    // FileStatBasicByNameInfo is optional even on NTFS. Match the FILE_STAT_BASIC_INFORMATION
    // fields used by sync_hashes.windows_stamp_reader. Never reuse a digest on query failure.
    let Some(query) = QUERY.get_or_init(|| unsafe {
        let kernel = GetModuleHandleW(w!("kernel32.dll"));
        let address = GetProcAddress(kernel, s!("GetFileInformationByName"))?;
        Some(std::mem::transmute::<
            unsafe extern "system" fn() -> isize,
            Query,
        >(address))
    }) else {
        return Ok(None);
    };
    let wide: Vec<_> = path.as_os_str().encode_wide().chain([0]).collect();
    let mut data = [0_u64; 13];
    // SAFETY: null-terminated path, aligned 104-byte result and correct Windows calling convention.
    if unsafe {
        query(
            wide.as_ptr(),
            3,
            data.as_mut_ptr(),
            std::mem::size_of_val(&data) as u32,
        )
    } == 0
    {
        return Ok(None);
    }
    let [uid, created, _, written, changed, _, size, attrs, links, _, volume, _, _] = data;
    if attrs & 0x410 != 0 {
        return Err(PyValueError::new_err(format!(
            "Недопустимый файл проекта · {}",
            path.display()
        )));
    }
    Ok((links as u32 == 1 && uid != 0 && changed != 0)
        .then(|| vec![volume, uid, size, written, changed, created]))
}

#[cfg(unix)]
pub(crate) fn stamp(path: &Path) -> PyResult<Option<Vec<u64>>> {
    let info = path.symlink_metadata()?;
    if !info.is_file() {
        return Err(pyo3::exceptions::PyValueError::new_err(format!(
            "Недопустимый файл проекта · {}",
            path.display()
        )));
    }
    Ok(metadata_stamp(&info))
}

#[cfg(unix)]
pub(crate) fn metadata_stamp(info: &std::fs::Metadata) -> Option<Vec<u64>> {
    use std::os::unix::fs::MetadataExt;
    let ns = |s: i64, n: i64| u64::try_from(i128::from(s) * 1_000_000_000 + i128::from(n)).ok();
    let (Some(written), Some(changed)) = (
        ns(info.mtime(), info.mtime_nsec()),
        ns(info.ctime(), info.ctime_nsec()),
    ) else {
        return None;
    };
    (info.nlink() == 1 && info.ino() != 0 && changed != 0)
        .then(|| vec![info.dev(), info.ino(), info.size(), written, changed])
}

// Do not put a freshly written file in the search cache. Two same-size
// writes can share a change-time tick even with the NTFS ChangeTime field.
// Compare against the start of the search, not the end of a long read.
pub(crate) fn search_stamp(path: &Path, cutoff: std::time::SystemTime) -> Option<Vec<u64>> {
    trusted_stamp(stamp(path).ok()??, cutoff)
}

pub(crate) fn trusted_stamp(key: Vec<u64>, cutoff: std::time::SystemTime) -> Option<Vec<u64>> {
    use std::time::{Duration, UNIX_EPOCH};

    #[cfg(windows)]
    let ns = key[4].checked_sub(116444736000000000)?.checked_mul(100)?;
    #[cfg(unix)]
    let ns = key[4];
    (UNIX_EPOCH.checked_add(Duration::from_nanos(ns))? < cutoff).then_some(key)
}

type Entries = HashMap<String, (Vec<u64>, String)>;
type Probe = (Option<Vec<u64>>, Option<String>);

#[pyclass(frozen)]
pub struct Cache(Entries);

#[pymethods]
impl Cache {
    #[new]
    fn new(py: Python<'_>, raw: &[u8]) -> Self {
        Self(py.detach(|| serde_json::from_slice(raw).unwrap_or_default()))
    }

    fn __len__(&self) -> usize {
        self.0.len()
    }

    fn probe(&self, py: Python<'_>, root: PathBuf, names: Vec<String>) -> PyResult<Vec<Probe>> {
        py.detach(|| {
            names
                .iter()
                .map(|name| {
                    let info = stamp(&root.join(name))?;
                    let hit = self.0.get(name).filter(|(old, digest)| {
                        Some(old) == info.as_ref()
                            && digest.len() == 64
                            && digest
                                .bytes()
                                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
                    });
                    Ok((info, hit.map(|(_, digest)| digest.clone())))
                })
                .collect()
        })
    }
}
