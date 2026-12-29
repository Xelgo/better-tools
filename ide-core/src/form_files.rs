// Read at most one batch of object descriptors. Keep the XML projections in
// Python so both implementations use the same namespace and malformed XML rules.
use crate::hashes::stamp;
use pyo3::prelude::*;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::thread;

type Input = (String, Option<Vec<u64>>);
type Record = (Vec<u64>, Option<Vec<u8>>);

fn ordinary(path: &Path) -> Option<()> {
    let real = fs::canonicalize(path).ok()?;
    if real != path {
        #[cfg(not(windows))]
        return None;
        #[cfg(windows)]
        if Path::new(real.to_str()?.strip_prefix(r"\\?\")?) != path {
            return None;
        }
    }
    Some(())
}

fn read(root: &Path, (name, old): &Input) -> Option<Record> {
    let path = root.join(name);
    let before = stamp(&path).ok()??;
    if old.as_ref() == Some(&before) {
        return Some((before, None));
    }
    // The caller checks the object directory before each batch. Require
    // an ordinary file in it and send unusual paths to Dump.path.
    if before[2] > 4 * 1024 * 1024 {
        return None;
    }
    ordinary(&path)?;
    let mut raw = fs::read(&path).ok()?;
    if raw.len() as u64 != before[2] || stamp(&path).ok()?? != before {
        return None;
    }
    let tag = b"</BasedOn>";
    if !raw.windows(tag.len()).any(|s| s == tag) {
        raw = Vec::new();
    }
    Some((before, Some(raw)))
}

fn parallel<I: Sync, R: Send>(
    files: &[I],
    load: impl Fn(&I) -> Option<R> + Sync,
) -> Vec<Option<R>> {
    let mut rows: Vec<_> = (0..files.len()).map(|_| None).collect();
    let workers = thread::available_parallelism()
        .map_or(2, usize::from)
        .clamp(2, 8);
    let chunk = files.len().div_ceil(workers).max(1);
    thread::scope(|scope| {
        for (input, output) in files.chunks(chunk).zip(rows.chunks_mut(chunk)) {
            let load = &load;
            scope.spawn(move || {
                for (file, row) in input.iter().zip(output) {
                    *row = load(file);
                }
            });
        }
    });
    rows
}

#[pyfunction]
pub fn form_bases(py: Python<'_>, root: PathBuf, files: Vec<Input>) -> Vec<Option<Record>> {
    py.detach(|| parallel(&files, |file| read(&root, file)))
}

// Only prevalidated relative names from the form resolver. Return None for
// unusual paths and large reads: the scoped Python reader handles those.
#[pyfunction]
pub fn form_files(
    py: Python<'_>,
    root: PathBuf,
    files: Vec<String>,
    limit: usize,
    exists: bool,
) -> Vec<Option<(bool, Vec<u8>)>> {
    let left = Mutex::new(64_usize * 1024 * 1024);
    py.detach(|| {
        parallel(&files, |name| {
            if !Path::new(name)
                .components()
                .all(|part| matches!(part, std::path::Component::Normal(_)))
            {
                return None;
            }
            let path = root.join(name);
            let info = match path.symlink_metadata() {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                    return Some((false, Vec::new()));
                }
                other => other.ok()?,
            };
            if !info.is_file() {
                return None;
            }
            ordinary(&path)?;
            if exists {
                return Some((true, Vec::new()));
            }
            let size = usize::try_from(info.len()).ok()?;
            if size > limit {
                return Some((false, Vec::new()));
            }
            {
                let mut available = left.lock().ok()?;
                *available = available.checked_sub(size)?;
            }
            let mut bytes = Vec::with_capacity(size);
            fs::File::open(&path)
                .ok()?
                .take(info.len() + 1)
                .read_to_end(&mut bytes)
                .ok()?;
            (bytes.len() == size).then_some((true, bytes))
        })
    })
}
