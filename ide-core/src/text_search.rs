// Search UTF-8 without allocating Python strings for files or nonmatching lines.
// Worker threads never call Python, including after cancellation.
use crate::hashes::search_stamp;
use crate::module_index::{linked, Misses, ModuleIndex, STAMP_MARGIN};
use memchr::memmem::Finder;
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet, VecDeque};
use std::fs;
use std::io;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc, Mutex, OnceLock};
use std::time::{Duration, Instant, SystemTime};

const TICK: Duration = Duration::from_millis(25);
type Lines = Vec<(usize, String, bool)>;
type Scope = (String, String, Option<HashSet<String>>);
type Job = Box<dyn FnOnce() + Send>;

// A stalled filesystem must not accumulate threads on repeated start/stop.
// Detached Rust threads own only Rust data. The queue also bounds abandoned jobs.
struct Pool {
    send: mpsc::SyncSender<Job>,
    width: usize,
}

fn pool() -> &'static Pool {
    static POOL: OnceLock<Pool> = OnceLock::new();
    POOL.get_or_init(|| {
        let cpus = std::thread::available_parallelism().map_or(1, usize::from);
        let width = cpus.saturating_sub(2).max(1);
        let (send, receive) = mpsc::sync_channel::<Job>(width * 4);
        let receive = Arc::new(Mutex::new(receive));
        for _ in 0..width {
            let queue = receive.clone();
            std::thread::spawn(move || loop {
                let job = queue.lock().unwrap().recv();
                match job {
                    Ok(run) => run(),
                    Err(_) => return,
                }
            });
        }
        Pool { send, width }
    })
}

struct Query {
    index: ModuleIndex,
    misses: Misses,
    cutoff: SystemTime,
    root: PathBuf,
    canonical: PathBuf,
    excluded: HashSet<String>,
    skip: HashSet<PathBuf>,
    needle: Finder<'static>,
    sensitive: bool,
    panel: bool,
    limit: usize,
    drafts: HashMap<String, Option<String>>,
    scope: Scope,
    stopped: AtomicBool,
}

// Transform ASCII and the Russian alphabet without changing byte offsets.
// The rest can expand (e.g. sharp s). Only those lines need Python casefold.
fn fold(bytes: &mut [u8]) -> bool {
    let mut rare = false;
    let mut i = 0;
    while i < bytes.len() {
        let b = bytes[i];
        if b.is_ascii() {
            bytes[i] = b.to_ascii_lowercase();
        } else if b == 0xd0 || b == 0xd1 {
            // The caller has validated UTF-8.
            match (b, bytes[i + 1]) {
                (0xd0, 0x90..=0x9f) => bytes[i + 1] += 32,
                (0xd0, 0xa0..=0xaf) => {
                    bytes[i] = 0xd1;
                    bytes[i + 1] -= 32;
                }
                (0xd0, 0x81) => {
                    bytes[i] = 0xd1;
                    bytes[i + 1] = 0x91;
                }
                (0xd0, 0xb0..=0xbf) | (0xd1, 0x80..=0x8f | 0x91) => {}
                _ => rare = true,
            }
            i += 1;
        } else {
            rare = true;
        }
        i += 1;
    }
    rare
}

enum Work {
    Folder(String),
    Module(String),
    Binary(String),
    Skipped,
}

enum Answer {
    Children(Vec<Work>),
    Read(String, String, Lines),
    Unread(String),
    Draft(String),
    Binary(String),
    Skipped,
    Ignore,
}

// Same temporary publication directories as storage.is_service_path.
fn removal_folder(name: &str) -> bool {
    if !name.starts_with('.') {
        return false;
    }
    let lower = name.to_ascii_lowercase();
    let Some((id, number)) = lower
        .strip_prefix(".bt-removing-")
        .and_then(|s| s.split_once('-'))
    else {
        return false;
    };
    id.len() == 32
        && id.bytes().all(|c| c.is_ascii_hexdigit())
        && !number.is_empty()
        && number.bytes().all(|c| c.is_ascii_digit())
}

impl Query {
    fn selected(&self, rel: &str, folder: bool) -> bool {
        let (scope, prefix, opened) = &self.scope;
        if prefix.is_empty() && opened.is_none() {
            return true;
        }
        let path = format!("{scope}{rel}");
        if folder {
            if let Some(paths) = opened {
                return paths.iter().any(|p| p.starts_with(&path));
            }
            return prefix.starts_with(&path) || path.starts_with(prefix);
        }
        path.starts_with(prefix) && opened.as_ref().is_none_or(|paths| paths.contains(&path))
    }

    fn lines(&self, source: &str) -> Lines {
        let mut buffer = Vec::new();
        let mut rare = false;
        let bytes = if self.sensitive {
            source.as_bytes()
        } else {
            buffer.extend_from_slice(source.as_bytes());
            rare = fold(&mut buffer);
            &buffer
        };
        if !rare && self.needle.find(bytes).is_none() {
            return Vec::new();
        }
        let mut hits = Vec::new();
        let mut exact = 0;
        // CRLF is one separator. A draft can also contain isolated CR.
        let normalized;
        let cr = source.contains('\r');
        let text = if cr {
            normalized = source.replace("\r\n", "\n").replace('\r', "\n");
            normalized.as_str()
        } else {
            source
        };
        let mut scratch = Vec::new();
        for (i, line) in crate::code::lines(text, self.panel).enumerate() {
            if self.stopped.load(Ordering::Relaxed) {
                break;
            }
            let mut unusual = false;
            let candidate = if self.sensitive {
                line.as_bytes()
            } else if !rare && !cr {
                let start = line.as_ptr() as usize - text.as_ptr() as usize;
                &bytes[start..start + line.len()]
            } else {
                scratch.clear();
                scratch.extend_from_slice(line.as_bytes());
                unusual = fold(&mut scratch);
                &scratch
            };
            if unusual || self.needle.find(candidate).is_some() {
                hits.push((i + 1, line.to_owned(), unusual));
                if !unusual {
                    exact += 1;
                    if exact == self.limit {
                        break;
                    }
                }
            }
        }
        hits
    }

    fn read(&self, rel: &str) -> io::Result<Answer> {
        if rel.contains(':')
            || rel
                .rsplit('/')
                .next()
                .is_some_and(|s| s.eq_ignore_ascii_case(".bsl"))
            || rel.split('/').any(removal_folder)
        {
            return Ok(Answer::Unread(rel.to_owned()));
        }
        let path = self.root.join(rel);
        let before = if self.drafts.contains_key(rel) {
            None
        } else {
            search_stamp(&path, self.cutoff)
        };
        if let Some(key) = &before {
            if self.misses.lock().unwrap().get(&path) == Some(key) {
                return Ok(Answer::Read(rel.to_owned(), String::new(), Vec::new()));
            }
        } else {
            let info = fs::symlink_metadata(&path)?;
            if !info.is_file() || linked(&info) {
                return Ok(Answer::Ignore);
            }
        }
        if matches!(self.drafts.get(rel), Some(None)) {
            return Ok(Answer::Draft(rel.to_owned()));
        }
        // A directory from the inventory could have been replaced while
        // this task was waiting. Check the entire path again before opening.
        if fs::canonicalize(&path)? != self.canonical.join(rel) {
            return Ok(Answer::Ignore);
        }
        let raw = fs::read(&path)?;
        // No replacement characters, even when a draft overrides the source.
        let bytes = raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&raw);
        let disk = std::str::from_utf8(bytes).map_err(io::Error::other)?;
        let source = self
            .drafts
            .get(rel)
            .and_then(Option::as_deref)
            .unwrap_or(disk);
        let hits = self.lines(source);
        // A stopped search has not read the file to the end: its empty answer is not a miss.
        if hits.is_empty() && !self.stopped.load(Ordering::Relaxed) {
            if let Some(key) = before {
                if search_stamp(&path, self.cutoff).as_ref() == Some(&key) {
                    self.misses.lock().unwrap().insert(path, key);
                }
            }
        }
        let revision = if self.panel && !hits.is_empty() {
            format!("{:x}", Sha256::digest(&raw))
        } else {
            String::new()
        };
        Ok(Answer::Read(rel.to_owned(), revision, hits))
    }

    // Expand small subtrees together. Leave wide levels to the other workers.
    fn expand(&self, prefix: &str, out: &mut Vec<Work>, budget: &mut usize) -> io::Result<()> {
        if self.stopped.load(Ordering::Relaxed) {
            return Ok(());
        }
        let path = self.root.join(prefix.trim_end_matches('/'));
        let Some(listing) = self.index.get(&path)? else {
            return Ok(());
        };
        *budget -= 1;
        for name in &listing.files {
            let rel = format!("{prefix}{name}");
            if name.to_ascii_lowercase().ends_with(".bsl") {
                if self.selected(&rel, false) {
                    out.push(Work::Module(rel));
                }
            } else if self.panel && prefix.split('/').any(|part| part == "Ext") {
                out.push(Work::Binary(rel));
            }
        }
        // _candidates uses a stack: files in directory order, subfolders in reverse.
        for name in listing.folders.iter().rev() {
            if self.excluded.contains(&name.to_lowercase())
                || (!self.skip.is_empty() && self.skip.contains(&path.join(name)))
            {
                continue;
            }
            let child = format!("{prefix}{name}/");
            if !self.selected(&child, true) {
                continue;
            }
            if *budget == 0 || listing.folders.len() > 8 {
                out.push(Work::Folder(child));
            } else if self.expand(&child, out, budget).is_err() {
                out.push(Work::Skipped);
            }
        }
        Ok(())
    }

    fn execute(&self, task: Work) -> io::Result<Answer> {
        match task {
            Work::Folder(prefix) => {
                let mut children = Vec::new();
                match self.expand(&prefix, &mut children, &mut 16) {
                    Err(_) if self.panel && !prefix.is_empty() => return Ok(Answer::Skipped),
                    result => result?,
                }
                Ok(Answer::Children(children))
            }
            Work::Module(rel) => Ok(self.read(&rel).unwrap_or(Answer::Unread(rel))),
            Work::Binary(rel) => {
                let module = format!("{}.bsl", &rel[..rel.len() - 4]);
                Ok(
                    if !self.selected(&module, false) || self.root.join(&module).is_file() {
                        Answer::Ignore
                    } else {
                        Answer::Binary(module)
                    },
                )
            }
            Work::Skipped if self.panel => Ok(Answer::Skipped),
            Work::Skipped => Err(io::ErrorKind::PermissionDenied.into()),
        }
    }
}

enum Pending {
    New(Work),
    Sent(mpsc::Receiver<io::Result<Answer>>),
}

struct Search {
    query: Arc<Query>,
    emit: Py<PyAny>,
    progress: usize,
    last: Instant,
}

impl Drop for Search {
    fn drop(&mut self) {
        self.query.stopped.store(true, Ordering::Relaxed);
    }
}

impl Search {
    fn publish(
        &mut self,
        rel: String,
        revision: String,
        lines: Lines,
        state: &str,
    ) -> PyResult<bool> {
        let count = std::mem::take(&mut self.progress);
        self.last = Instant::now();
        Python::attach(|py| {
            self.emit
                .call1(py, (count, rel, revision, lines, state))?
                .is_truthy(py)
        })
    }

    fn tick(&mut self) -> PyResult<()> {
        if self.query.panel && self.last.elapsed() >= TICK {
            self.publish(String::new(), String::new(), Vec::new(), "")?;
        }
        Ok(())
    }

    // Submit a bounded window and consume only its head. A slow read can
    // delay later hits, but never the progress callback or a disconnection.
    fn run(&mut self) -> PyResult<()> {
        let pool = pool();
        let mut queue = VecDeque::from([Pending::New(Work::Folder(String::new()))]);
        let mut sorted = Vec::new();
        loop {
            self.tick()?;
            if queue.is_empty() {
                if sorted.is_empty() {
                    break;
                }
                sorted.sort_unstable();
                queue.extend(sorted.drain(..).map(|s| Pending::New(Work::Module(s))));
            }
            for pending in queue.iter_mut().take(pool.width * 2) {
                let Pending::New(_) = pending else {
                    continue;
                };
                let (tx, rx) = mpsc::channel();
                let Pending::New(work) = std::mem::replace(pending, Pending::Sent(rx)) else {
                    unreachable!()
                };
                let query = self.query.clone();
                let mut job: Job = Box::new(move || {
                    if !query.stopped.load(Ordering::Relaxed) {
                        let _ = tx.send(query.execute(work));
                    }
                });
                loop {
                    match pool.send.try_send(job) {
                        Ok(()) => break,
                        Err(mpsc::TrySendError::Full(task)) => {
                            job = task;
                            std::thread::sleep(Duration::from_millis(1));
                            self.tick()?;
                        }
                        Err(_) => {
                            return Err(PyRuntimeError::new_err("Module search pool stopped"))
                        }
                    }
                }
            }
            let Some(Pending::Sent(rx)) = queue.pop_front() else {
                unreachable!()
            };
            let answer = loop {
                match rx.recv_timeout(TICK) {
                    Ok(answer) => break answer?,
                    Err(mpsc::RecvTimeoutError::Timeout) => self.tick()?,
                    Err(_) => return Err(PyRuntimeError::new_err("Module search worker stopped")),
                }
            };
            let stop = match answer {
                Answer::Children(items) => {
                    for item in items.into_iter().rev() {
                        match item {
                            Work::Module(rel) if !self.query.panel => sorted.push(rel),
                            other => queue.push_front(Pending::New(other)),
                        }
                    }
                    false
                }
                Answer::Read(rel, revision, hits) => {
                    self.progress += 1;
                    !hits.is_empty() && self.publish(rel, revision, hits, "")?
                }
                Answer::Draft(rel) => self.publish(rel, String::new(), Vec::new(), "draft")?,
                Answer::Unread(rel) => self.publish(rel, String::new(), Vec::new(), "unread")?,
                Answer::Binary(rel) => self.publish(rel, String::new(), Vec::new(), "binary")?,
                Answer::Skipped => {
                    self.publish(String::new(), String::new(), Vec::new(), "skipped")?
                }
                Answer::Ignore => false,
            };
            if stop {
                return Ok(());
            }
        }
        if self.progress > 0 && self.query.panel {
            self.publish(String::new(), String::new(), Vec::new(), "")?;
        }
        Ok(())
    }
}

#[pymethods]
impl ModuleIndex {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    #[allow(clippy::too_many_arguments)]
    fn search(
        &self,
        py: Python<'_>,
        root: PathBuf,
        excluded: HashSet<String>,
        skip: HashSet<PathBuf>,
        needle: String,
        sensitive: bool,
        panel: bool,
        limit: usize,
        drafts: HashMap<String, Option<String>>,
        scope: Scope,
        emit: Py<PyAny>,
    ) -> PyResult<()> {
        let query = Arc::new(Query {
            index: self.clone(),
            misses: self.misses(&needle, sensitive, panel),
            cutoff: SystemTime::now() - STAMP_MARGIN,
            canonical: py.detach(|| fs::canonicalize(&root))?,
            root,
            excluded,
            skip,
            needle: Finder::new(&needle).into_owned(),
            sensitive,
            panel,
            limit,
            drafts,
            scope,
            stopped: AtomicBool::new(false),
        });
        py.detach(move || {
            Search {
                query,
                emit,
                progress: 0,
                last: Instant::now(),
            }
            .run()
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stopped_read_does_not_cache_a_miss() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let index = ModuleIndex::default();
        let needle = "[package]";
        let query = Query {
            misses: index.misses(needle, true, true),
            index,
            cutoff: SystemTime::now() + STAMP_MARGIN,
            canonical: fs::canonicalize(&root).unwrap(),
            root,
            excluded: HashSet::new(),
            skip: HashSet::new(),
            needle: Finder::new(needle),
            sensitive: true,
            panel: true,
            limit: 1000,
            drafts: HashMap::new(),
            scope: Scope::default(),
            stopped: AtomicBool::new(true),
        };
        let file = "Cargo.toml";
        assert!(search_stamp(&query.root.join(file), query.cutoff).is_some());
        assert!(matches!(query.read(file).unwrap(), Answer::Read(_, _, hits) if hits.is_empty()));
        assert!(query.misses.lock().unwrap().is_empty());

        let retry = Query {
            stopped: AtomicBool::new(false),
            ..query
        };
        assert!(matches!(retry.read(file).unwrap(), Answer::Read(_, _, hits) if hits.len() == 1));
        let absent = Query {
            needle: Finder::new("no such package header"),
            misses: retry.index.misses("no such package header", true, true),
            ..retry
        };
        absent.read(file).unwrap();
        assert!(absent.misses.lock().unwrap().contains_key(&absent.root.join(file)));
    }
}
