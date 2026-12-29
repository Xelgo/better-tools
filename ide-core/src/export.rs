// The import owns a private tree until all projects and generations are verified.
use crate::{hashes, scan};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};
use std::fs::{self, File, Metadata};
use std::io::Read;
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::Mutex;

mod workers;
pyo3::create_exception!(bt_reader, ExportLink, PyValueError);

type Identity = (u64, u128, u32, u64, i128);
type Inventory = Vec<(String, Identity)>;
type Digests = HashMap<String, (Option<Vec<u64>>, String)>;

#[cfg(unix)]
fn identity(_: &Path, info: &Metadata) -> PyResult<Identity> {
    use std::os::unix::fs::MetadataExt;
    Ok((
        info.dev(),
        info.ino().into(),
        info.mode(),
        info.len(),
        i128::from(info.mtime()) * 1_000_000_000 + i128::from(info.mtime_nsec()),
    ))
}

#[cfg(windows)]
fn identity(path: &Path, _: &Metadata) -> PyResult<Identity> {
    // CPython 3.12 changed st_dev and st_ino to use the 128-bit file ID.
    // Use the running interpreter's lstat, exactly as rollback does.
    Python::attach(|py| {
        let info = py.import("os")?.call_method1("lstat", (path,))?;
        Ok((
            info.getattr("st_dev")?.extract()?,
            info.getattr("st_ino")?.extract()?,
            info.getattr("st_mode")?.extract()?,
            info.getattr("st_size")?.extract()?,
            info.getattr("st_mtime_ns")?.extract()?,
        ))
    })
}

const EVENT: &[u8] = b"<Event name=\"";
const WIDTH: usize = EVENT.len() + 36 + 1;

fn has_event(bytes: &[u8]) -> bool {
    bytes.windows(WIDTH).any(|s| {
        s.starts_with(EVENT)
            && s[WIDTH - 1] == b'"'
            && s[EVENT.len()..WIDTH - 1].iter().enumerate().all(|(i, b)| {
                if matches!(i, 8 | 13 | 18 | 23) {
                    *b == b'-'
                } else {
                    b.is_ascii_hexdigit()
                }
            })
    })
}

struct Contents {
    source: bool,
    form: bool,
    descriptor: bool,
    before: Option<Vec<u64>>,
}

struct Entry {
    rel: String,
    source: bool,
    descriptor: bool,
}

#[derive(Default)]
struct Batch {
    children: Vec<Entry>,
    inventory: Inventory,
    digests: Digests,
    candidates: Vec<String>,
}

struct Export {
    kinds: HashSet<String>,
    forms: bool,
    mac: bool,
    stop: Py<PyAny>,
    progress: Option<Py<PyAny>>,
    done: AtomicUsize,
    failed: AtomicBool,
}

impl Export {
    fn check(&self) -> PyResult<()> {
        Python::attach(|py| self.stop.call_method0(py, "check").map(|_| ()))
    }

    fn counted(&self) -> PyResult<()> {
        if let Some(report) = &self.progress {
            let done = self.done.fetch_add(1, Ordering::Relaxed) + 1;
            if done == 1 || done % 128 == 0 {
                Python::attach(|py| report.call1(py, (done,)).map(|_| ()))?;
            }
        }
        Ok(())
    }

    fn visit(&self, root: &Path, item: Entry, batch: &mut Batch, buf: &mut [u8]) -> PyResult<()> {
        let rel = item.rel;
        let path = root.join(&rel);
        let info = path.symlink_metadata()?;
        #[cfg(windows)]
        let linked = {
            use std::os::windows::fs::MetadataExt;
            info.file_attributes() & 0x400 != 0
        };
        #[cfg(unix)]
        let linked = info.is_symlink();
        if linked && self.forms {
            return Err(ExportLink::new_err(rel));
        }
        if linked || !(info.is_dir() || info.is_file()) {
            return Err(PyValueError::new_err(format!(
                "Недопустимый файл проекта · {rel}"
            )));
        }
        let id = identity(&path, &info)?;
        if info.is_dir() {
            let prefix = if rel.is_empty() {
                String::new()
            } else {
                format!("{rel}/")
            };
            for (i, child) in fs::read_dir(&path)?.enumerate() {
                if i % 512 == 511 {
                    if self.failed.load(Ordering::Relaxed) {
                        return Ok(());
                    }
                    self.check()?;
                }
                let name = child?
                    .file_name()
                    .into_string()
                    .map_err(|_| PyValueError::new_err("Недопустимое имя файла"))?;
                let source = item.source
                    && !name.starts_with('.')
                    && (!rel.is_empty()
                        || name == "Configuration.xml"
                        || self.kinds.contains(&name.to_lowercase()));
                if source && scan::invalid(&name) {
                    return Err(PyValueError::new_err(format!(
                        "Недопустимое имя файла · {name}"
                    )));
                }
                batch.children.push(Entry {
                    rel: format!("{prefix}{name}"),
                    source: source && rel != "Configuration.xml",
                    descriptor: item.descriptor && name != "Ext",
                });
            }
        } else {
            let source = item.source && (rel.contains('/') || rel == "Configuration.xml");
            let name = rel.rsplit('/').next().unwrap();
            let form = self.forms && name == "Form.xml";
            let descriptor =
                item.descriptor && name.ends_with(".xml") && name != "ConfigDumpInfo.xml";
            if source || form || descriptor {
                #[cfg(unix)]
                let before = hashes::metadata_stamp(&info);
                #[cfg(windows)]
                let before = hashes::stamp(&path)?;
                let contents = Contents {
                    source,
                    form,
                    descriptor,
                    before,
                };
                self.read(&path, &rel, contents, batch, buf)?;
            }
        }
        batch.inventory.push((rel, id));
        Ok(())
    }

    fn read(
        &self,
        path: &Path,
        rel: &str,
        contents: Contents,
        batch: &mut Batch,
        buf: &mut [u8],
    ) -> PyResult<()> {
        let Contents {
            source,
            mut form,
            mut descriptor,
            before,
        } = contents;
        let mut file = File::open(path)?;
        let mut hash = Sha256::new();
        let mut tail = 0;
        let mut first = true;
        loop {
            let mut end = tail;
            while end < buf.len() {
                let count = file.read(&mut buf[end..])?;
                if count == 0 {
                    break;
                }
                end += count;
            }
            if source {
                hash.update(&buf[tail..end]);
            }
            if first && descriptor {
                descriptor = buf[..end.min(1024)]
                    .windows(15)
                    .any(|s| s == b"<MetaDataObject");
            }
            if (form && has_event(&buf[..end]))
                || (descriptor && buf[..end].windows(10).any(|s| s == b"<Shortcut>"))
            {
                batch.candidates.push(rel.to_owned());
                form = false;
                descriptor = false;
            }
            if end < buf.len() {
                break;
            }
            if self.failed.load(Ordering::Relaxed) {
                return Ok(());
            }
            self.check()?;
            first = false;
            // The token may span two reads. Feed only new bytes into SHA-256.
            if form || descriptor {
                tail = WIDTH - 1;
                buf.copy_within(end - tail..end, 0);
            } else {
                tail = 0;
            }
        }
        if before.is_some() && hashes::stamp(path)? != before {
            return Err(PyValueError::new_err(format!(
                "Во время расчёта SHA-256 файл изменился. Повторите обновление · {}",
                path.display()
            )));
        }
        if source {
            batch
                .digests
                .insert(rel.to_owned(), (before, format!("{:x}", hash.finalize())));
            self.counted()?;
        }
        Ok(())
    }
}

#[pyfunction]
#[pyo3(signature = (root, kinds, threads, forms, mac, stop, *, progress=None))]
pub fn export_tree(
    py: Python<'_>,
    root: std::path::PathBuf,
    kinds: HashSet<String>,
    threads: usize,
    forms: bool,
    mac: bool,
    stop: Py<PyAny>,
    progress: Option<Py<PyAny>>,
) -> PyResult<(Inventory, Digests, Vec<String>)> {
    let export = Export {
        kinds,
        forms,
        mac,
        stop,
        progress,
        done: AtomicUsize::new(0),
        failed: AtomicBool::new(false),
    };
    py.detach(move || {
        let mut result = Batch::default();
        result.children.push(Entry {
            rel: String::new(),
            source: true,
            descriptor: export.forms && export.mac,
        });
        // Breadth first so every directory precedes its files in the rollback inventory.
        while !result.children.is_empty() {
            export.check()?;
            let workers = threads.max(1).min(result.children.len());
            let pending = Mutex::new(std::mem::take(&mut result.children).into_iter());
            let batches = workers::run(workers, &export.failed, || {
                let mut batch = Batch::default();
                let mut buf = vec![0; 256 * 1024];
                while !export.failed.load(Ordering::Relaxed) {
                    let Some(entry) = pending.lock().unwrap_or_else(|e| e.into_inner()).next() else {
                        break;
                    };
                    if batch.inventory.len() % 32 == 0 {
                        export.check()?;
                    }
                    export.visit(&root, entry, &mut batch, &mut buf)?;
                }
                Ok(batch)
            })
            .map_err(|failure| match failure {
                workers::Failure::Read(error) => error,
                workers::Failure::Start(error) => PyRuntimeError::new_err(error.to_string()),
                workers::Failure::Panic => PyRuntimeError::new_err("export worker panicked"),
            })?;
            for batch in batches {
                result.inventory.extend(batch.inventory);
                result.digests.extend(batch.digests);
                result.candidates.extend(batch.candidates);
                result.children.extend(batch.children);
            }
        }
        Ok((result.inventory, result.digests, result.candidates))
    })
}
