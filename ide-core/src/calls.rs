//! Candidate lookup only. The analyzer resolves the receiver and produces diagnostics.
//! Store one posting per distinct key per file, never the source or the call offsets.
use pyo3::prelude::*;
use std::collections::HashMap;
use std::path::PathBuf;
use std::hash::{DefaultHasher, Hash, Hasher};

fn key(receiver: &str, name: &str) -> u32 {
    let mut h = DefaultHasher::new();
    receiver.hash(&mut h);
    name.hash(&mut h);
    // A collision only schedules one additional check. Never diagnose from this index.
    h.finish() as u32
}

fn word(c: char) -> bool {
    c == '_' || c.is_alphanumeric()
}

// (receiver, "") for a module, (receiver, member) for qualified calls/properties,
// (".", member) for arbitrary object expressions and ("", name) for global calls.
fn keys(text: &str) -> Vec<u32> {
    let mut out = Vec::new();
    let mut bare = false;
    let mut rest = text.trim_start_matches('\u{feff}');
    let mut receiver: Option<&str> = None;
    let mut last = "";
    while !rest.is_empty() {
        rest = rest.trim_start();
        if rest.starts_with("//") || rest.starts_with('#') {
            rest = rest.trim_start_matches(|c| c != '\r' && c != '\n');
            continue;
        }
        let Some(c) = rest.chars().next() else {
            break;
        };
        if word(c) {
            let end = rest.find(|ch| !word(ch)).unwrap_or(rest.len());
            let name = &rest[..end];
            rest = &rest[end..];
            bare = receiver.is_none();
            if let Some(owner) = receiver.take() {
                let lower = name.to_lowercase();
                out.push(key(".", &lower));
                if !owner.is_empty() {
                    out.push(key(&owner.to_lowercase(), &lower));
                }
            }
            last = name;
            continue;
        }
        rest = &rest[c.len_utf8()..];
        receiver = None;
        match c {
            '.' => {
                if !last.is_empty() {
                    out.push(key(&last.to_lowercase(), ""));
                }
                receiver = Some(last);
            }
            '(' if bare && !last.is_empty() => {
                out.push(key("", &last.to_lowercase()));
            }
            '"' | '|' | '\'' => {
                let quote = if c == '|' { '"' } else { c };
                loop {
                    let Some(i) = rest.find([quote, '\n', '\r']) else {
                        rest = "";
                        break;
                    };
                    rest = &rest[i..];
                    if !rest.starts_with(quote) {
                        break;
                    }
                    rest = &rest[1..];
                    if !rest.starts_with(quote) {
                        break;
                    }
                    rest = &rest[1..];
                }
            }
            _ => {}
        }
        last = "";
    }
    out.sort_unstable();
    out.dedup();
    out.shrink_to_fit();
    out
}

#[pyclass]
pub struct CallIndex {
    // Per-file sorted keys keep updates local and avoid a hash table for each symbol.
    files: HashMap<String, Vec<u32>>,
}

#[pymethods]
impl CallIndex {
    #[new]
    fn new() -> Self {
        Self {
            files: HashMap::new(),
        }
    }

    fn add(&mut self, py: Python<'_>, path: String, text: &str) {
        py.detach(|| {
            self.files.insert(path, keys(text));
        });
    }

    // Limit background IO to two readers. Small batches bound cancellation latency
    // and let the editor run without competing for the Python interpreter.
    fn extend(&mut self, py: Python<'_>, files: Vec<(String, PathBuf)>) {
        fn read(files: &[(String, PathBuf)]) -> Vec<(String, Vec<u32>)> {
            files
                .iter()
                .filter_map(|(name, path)| {
                    let text = std::fs::read_to_string(path).ok()?;
                    Some((name.clone(), keys(&text)))
                })
                .collect()
        }
        py.detach(|| {
            let (left, right) = files.split_at(files.len() / 2);
            std::thread::scope(|scope| {
                let other = scope.spawn(|| read(right));
                self.files.extend(read(left));
                self.files.extend(other.join().unwrap());
            });
        });
    }

    fn find(&self, py: Python<'_>, names: Vec<(String, String)>) -> Vec<String> {
        py.detach(|| {
            let wanted: Vec<_> = names.iter().map(|(owner, name)| key(owner, name)).collect();
            self.files
                .iter()
                .filter(|(_, keys)| wanted.iter().any(|k| keys.binary_search(k).is_ok()))
                .map(|(path, _)| path.clone())
                .collect()
        })
    }
}
