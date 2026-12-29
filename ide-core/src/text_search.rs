// One query shared by the reader threads. Path selection, word boundaries,
// UTF-16 columns and the order of publication belong to the reader.
use pyo3::prelude::*;
use pyo3::types::PyString;
use sha2::{Digest, Sha256};
use std::collections::{hash_map::Entry, HashMap};
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};

#[pyclass(frozen)]
pub struct ModuleSearch {
    needle: String,
    sensitive: bool,
    panel: bool,
    line_limit: usize,
    stopped: AtomicBool,
}

type Matches = (String, Vec<(usize, String)>);

#[pymethods]
impl ModuleSearch {
    #[new]
    fn new(needle: String, sensitive: bool, panel: bool, line_limit: usize) -> Self {
        Self {
            needle,
            sensitive,
            panel,
            line_limit,
            stopped: AtomicBool::new(false),
        }
    }

    fn stop(&self) {
        self.stopped.store(true, Ordering::Relaxed);
    }

    fn read(&self, py: Python<'_>, path: PathBuf, draft: Option<&str>) -> PyResult<Matches> {
        py.detach(|| {
            if self.stopped.load(Ordering::Relaxed) {
                return Ok(Matches::default());
            }
            let raw = fs::read(path)?;
            // Validate even when a draft replaces the text. The revision always
            // describes the original bytes, including the BOM and line endings.
            let disk = std::str::from_utf8(raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&raw))
                .map_err(|_| pyo3::exceptions::PyValueError::new_err(()))?;
            let text = draft.unwrap_or(disk);
            let normalized;
            let text = if text.contains('\r') {
                normalized = text.replace("\r\n", "\n").replace('\r', "\n");
                normalized.as_str()
            } else {
                text
            };
            if self.sensitive && !text.contains(&self.needle) {
                return Ok(Matches::default());
            }
            let mut hits = Vec::new();
            let mut fold = Fold::default();
            for (i, line) in crate::code::lines(text, self.panel).enumerate() {
                if self.stopped.load(Ordering::Relaxed) {
                    return Ok(Matches::default());
                }
                let candidate = if self.sensitive {
                    line
                } else {
                    fold.apply(line)?
                };
                if candidate.contains(&self.needle) {
                    hits.push((i + 1, line.to_owned()));
                    if hits.len() == self.line_limit {
                        break;
                    }
                }
            }
            let revision = if self.panel && !hits.is_empty() {
                format!("{:x}", Sha256::digest(&raw))
            } else {
                String::new()
            };
            Ok((revision, hits))
        })
    }
}

#[derive(Default)]
struct Fold {
    buffer: String,
    other: HashMap<char, String>,
}

impl Fold {
    // Full casefold is per code point and may expand a letter. Ask the running
    // Python once per uncommon character per file so Unicode versions agree.
    fn apply(&mut self, line: &str) -> PyResult<&str> {
        self.buffer.clear();
        for c in line.chars() {
            match c {
                'А'..='Я' => self.buffer.push(char::from_u32(c as u32 + 32).unwrap()),
                'Ё' => self.buffer.push('ё'),
                'а'..='я' | 'ё' => self.buffer.push(c),
                _ if c.is_ascii() => self.buffer.push(c.to_ascii_lowercase()),
                _ => {
                    let value = match self.other.entry(c) {
                        Entry::Occupied(entry) => entry.into_mut(),
                        Entry::Vacant(entry) => entry.insert(Python::attach(|py| {
                            PyString::new(py, &c.to_string())
                                .call_method0("casefold")?
                                .extract::<String>()
                        })?),
                    };
                    self.buffer.push_str(value);
                }
            }
        }
        Ok(&self.buffer)
    }
}
