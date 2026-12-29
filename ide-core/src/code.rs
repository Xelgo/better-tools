use aho_corasick::AhoCorasick;
use pyo3::prelude::*;
use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

#[pyclass(frozen)]
pub struct UsageFilter {
    fold: [u8; 256],
    matcher: AhoCorasick,
}

#[pymethods]
impl UsageFilter {
    #[new]
    fn new(fold: &[u8], patterns: Vec<Vec<u8>>) -> PyResult<Self> {
        let fold = fold
            .try_into()
            .map_err(|_| pyo3::exceptions::PyValueError::new_err("Invalid fold table"))?;
        let matcher = AhoCorasick::new(patterns)
            .map_err(|e| pyo3::exceptions::PyValueError::new_err(e.to_string()))?;
        Ok(Self { fold, matcher })
    }

    // Only potential matches cross the Python boundary. The caller parses these in path order.
    fn rename_candidates(
        &self,
        py: Python<'_>,
        root: PathBuf,
        excluded: HashSet<String>,
        nested: HashSet<PathBuf>,
        workers: usize,
    ) -> PyResult<Vec<String>> {
        py.detach(|| {
            let scan = RenameScan {
                filter: self,
                root: &root,
                excluded,
                nested,
                pending: Mutex::new(Vec::new()),
            };
            let mut hits = Vec::new();
            scan.folder(&root, &mut hits)?;
            std::thread::scope(|scope| -> PyResult<()> {
                let readers: Vec<_> = (0..workers.clamp(1, 8))
                    .map(|_| scope.spawn(|| scan.read()))
                    .collect();
                for reader in readers {
                    hits.extend(reader.join().expect("rename reader")?);
                }
                Ok(())
            })?;
            Ok(hits)
        })
    }

    fn contains(&self, py: Python<'_>, raw: &[u8]) -> bool {
        py.detach(|| {
            let data: Vec<_> = raw.iter().map(|&b| self.fold[b as usize]).collect();
            self.matcher.is_match(&data)
        })
    }
}

struct RenameScan<'a> {
    filter: &'a UsageFilter,
    root: &'a Path,
    excluded: HashSet<String>,
    nested: HashSet<PathBuf>,
    pending: Mutex<Vec<PathBuf>>,
}

impl RenameScan<'_> {
    fn read(&self) -> PyResult<Vec<String>> {
        let mut hits = Vec::new();
        loop {
            let folder = self.pending.lock().unwrap().pop();
            let Some(folder) = folder else { break };
            self.folder(&folder, &mut hits)?;
        }
        Ok(hits)
    }

    fn folder(&self, folder: &Path, hits: &mut Vec<String>) -> PyResult<()> {
        for entry in fs::read_dir(folder)? {
            let entry = entry?;
            let name = entry.file_name().into_string().map_err(|_| {
                pyo3::exceptions::PyValueError::new_err("Недопустимое имя файла")
            })?;
            let lower = name.to_lowercase();
            if self.excluded.contains(&lower) {
                continue;
            }
            let info = entry.metadata()?;
            #[cfg(windows)]
            use std::os::windows::fs::MetadataExt;
            #[cfg(windows)]
            let linked = info.file_attributes() & 0x400 != 0;
            #[cfg(not(windows))]
            let linked = info.is_symlink();
            let xml = lower.ends_with(".xml");
            let source = xml || lower.ends_with(".bsl");
            if linked {
                if source || entry.path().is_dir() {
                    return Err(pyo3::exceptions::PyValueError::new_err(format!(
                        "Нельзя проверить ссылку в проекте: {name}"
                    )));
                }
                continue;
            }
            if info.is_dir() {
                let path = entry.path();
                if !self.nested.contains(&path) {
                    self.pending.lock().unwrap().push(path);
                }
            } else if source && info.is_file() {
                let path = entry.path();
                let relative = path.strip_prefix(self.root).unwrap();
                if relative == Path::new("ConfigDumpInfo.xml") {
                    continue;
                }
                let mut raw = fs::read(&path)?;
                // UTF-16 and numeric XML entities require the full parser.
                let decode = raw.starts_with(&[0xff, 0xfe])
                    || raw.starts_with(&[0xfe, 0xff])
                    || xml && raw.windows(2).any(|pair| pair == b"&#");
                if !decode {
                    for byte in &mut raw {
                        *byte = self.filter.fold[*byte as usize];
                    }
                    if !self.filter.matcher.is_match(&raw) {
                        continue;
                    }
                }
                hits.push(relative.to_string_lossy().replace(std::path::MAIN_SEPARATOR, "/"));
            }
        }
        Ok(())
    }
}

#[pyfunction]
pub fn modules(
    py: Python<'_>,
    root: PathBuf,
    excluded: HashSet<String>,
    locked: HashSet<PathBuf>,
    forms: bool,
) -> PyResult<Vec<String>> {
    py.detach(move || {
        let mut folders = vec![root];
        let mut paths = Vec::new();
        while let Some(folder) = folders.pop() {
            for entry in fs::read_dir(folder)? {
                let entry = entry?;
                let kind = entry.file_type()?;
                if kind.is_symlink() {
                    continue;
                }
                #[cfg(windows)]
                {
                    use std::os::windows::fs::MetadataExt;
                    if entry.metadata()?.file_attributes() & 0x400 != 0 {
                        continue;
                    }
                }
                let name = entry.file_name();
                let name = name.to_string_lossy();
                if kind.is_dir() {
                    if !excluded.contains(&name.to_lowercase()) && !locked.contains(&entry.path()) {
                        folders.push(entry.path());
                    }
                } else if kind.is_file()
                    && (name.to_ascii_lowercase().ends_with(".bsl")
                        || (forms && name == "Form.xml"))
                {
                    paths.push(entry.path().to_string_lossy().into_owned());
                }
            }
        }
        Ok(paths)
    })
}

// After universal newline translation Monaco splits on LF, MCP uses splitlines().
pub(crate) fn lines(text: &str, panel: bool) -> impl Iterator<Item = &str> {
    text.split(move |c| {
        c == '\n'
            || !panel
                && matches!(
                    c,
                    '\r' | '\x0b' | '\x0c' | '\x1c'..='\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}'
                )
    })
}

#[pyfunction]
pub fn code_matches(
    py: Python<'_>,
    original: &str,
    folded: &str,
    needle: &str,
    count: usize,
) -> Vec<(usize, String)> {
    py.detach(|| {
        if !folded.contains(needle) {
            return Vec::new();
        }
        lines(folded, false)
            .zip(lines(original, false))
            .enumerate()
            .filter(|(_, (line, _))| line.contains(needle))
            .take(count)
            .map(|(i, (_, line))| (i + 1, line.to_owned()))
            .collect()
    })
}
