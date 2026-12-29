// Read at most one batch of object descriptors. Keep the XML projections in
// Python so both implementations use the same namespace and malformed XML rules.
use crate::hashes::stamp;
use pyo3::prelude::*;
use std::fs;
use std::path::{Path, PathBuf};
use std::thread;

type Input = (String, Option<Vec<u64>>);
type Record = (Vec<u64>, Option<Vec<u8>>);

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
    let real = fs::canonicalize(&path).ok()?;
    if real != path {
        #[cfg(not(windows))]
        return None;
        #[cfg(windows)]
        if Path::new(real.to_str()?.strip_prefix(r"\\?\")?) != path {
            return None;
        }
    }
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

#[pyfunction]
pub fn form_bases(py: Python<'_>, root: PathBuf, files: Vec<Input>) -> Vec<Option<Record>> {
    py.detach(|| {
        let mut rows = vec![None; files.len()];
        let workers = thread::available_parallelism().map_or(2, usize::from).clamp(2, 8);
        let chunk = files.len().div_ceil(workers).max(1);
        thread::scope(|scope| {
            let root = &root;
            for (input, output) in files.chunks(chunk).zip(rows.chunks_mut(chunk)) {
                scope.spawn(move || {
                    for (file, row) in input.iter().zip(output) {
                        *row = read(root, file);
                    }
                });
            }
        });
        rows
    })
}
