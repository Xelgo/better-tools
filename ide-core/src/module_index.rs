// Preserve enumeration order alongside the reader's existing file inventory.
// A directory time change (including a rename) invalidates just that listing.
// File contents are never cached.
use pyo3::prelude::*;
use std::collections::{HashMap, VecDeque};
use std::fs::{self, Metadata};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, SystemTime};

// Cover even a filesystem with a two-second modification-time resolution.
pub const STAMP_MARGIN: Duration = Duration::from_secs(2);

pub fn linked(info: &Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        info.file_attributes() & 0x400 != 0
    }
    #[cfg(not(windows))]
    info.is_symlink()
}

#[derive(PartialEq)]
struct Stamp {
    modified: SystemTime,
    #[cfg(unix)]
    identity: (u64, u64, i64, i64),
    #[cfg(windows)]
    created: SystemTime,
}

impl Stamp {
    fn new(info: &Metadata) -> Option<Self> {
        #[cfg(unix)]
        use std::os::unix::fs::MetadataExt;
        let modified = info.modified().ok()?;
        if modified.elapsed().ok()? < STAMP_MARGIN {
            return None;
        }
        Some(Self {
            modified,
            #[cfg(unix)]
            identity: (info.dev(), info.ino(), info.ctime(), info.ctime_nsec()),
            #[cfg(windows)]
            created: info.created().ok()?,
        })
    }
}

pub struct Listing {
    stamp: Option<Stamp>,
    pub folders: Vec<String>,
    pub files: Vec<String>,
}

impl Listing {
    fn new(info: &Metadata) -> Self {
        Self {
            stamp: Stamp::new(info),
            folders: Vec::new(),
            files: Vec::new(),
        }
    }

    pub fn record(&mut self, name: &str, info: &Metadata) {
        self.record_type(name, info.file_type());
    }

    fn record_type(&mut self, name: &str, info: fs::FileType) {
        if info.is_dir() {
            self.folders.push(name.to_owned());
        } else if info.is_file() {
            let lower = name.to_ascii_lowercase();
            if lower.ends_with(".bsl") || lower.ends_with("module.bin") {
                self.files.push(name.to_owned());
            }
        }
    }
}

pub type Misses = HashMap<PathBuf, Vec<u64>>;

struct Previous {
    needle: String,
    sensitive: bool,
    panel: bool,
    misses: Arc<Misses>,
}

#[pyclass(frozen)]
#[derive(Clone, Default)]
pub struct ModuleIndex {
    dirs: Arc<RwLock<HashMap<PathBuf, Arc<Listing>>>>,
    previous: Arc<Mutex<VecDeque<Previous>>>,
}

impl ModuleIndex {
    // Absence of a literal rules out any longer literal containing it.
    // Keep immutable snapshots so concurrent searches never share a write lock.
    pub fn misses(&self, needle: &str, sensitive: bool, panel: bool) -> Vec<Arc<Misses>> {
        self.previous
            .lock()
            .unwrap()
            .iter()
            .filter(|old| {
                old.sensitive == sensitive && old.panel == panel && needle.contains(&old.needle)
            })
            .map(|old| old.misses.clone())
            .collect()
    }

    pub fn remember(&self, needle: String, sensitive: bool, panel: bool, misses: Misses) {
        if misses.is_empty() {
            return;
        }
        let mut previous = self.previous.lock().unwrap();
        previous
            .retain(|old| old.sensitive != sensitive || old.panel != panel || old.needle != needle);
        previous.push_front(Previous {
            needle,
            sensitive,
            panel,
            misses: Arc::new(misses),
        });
        previous.truncate(4);
    }

    pub fn begin(&self, path: &Path) -> Option<Listing> {
        let info = fs::symlink_metadata(path).ok()?;
        (info.is_dir() && !linked(&info)).then(|| Listing::new(&info))
    }

    pub fn save(&self, path: PathBuf, listing: Listing) -> Arc<Listing> {
        let entry = Arc::new(listing);
        self.dirs.write().unwrap().insert(path, entry.clone());
        entry
    }

    pub fn get(&self, path: &Path) -> io::Result<Option<Arc<Listing>>> {
        let info = fs::symlink_metadata(path)?;
        if !info.is_dir() || linked(&info) {
            return Ok(None);
        }
        let mut listing = Listing::new(&info);
        if let Some(saved) = self.dirs.read().unwrap().get(path) {
            if listing.stamp.is_some() && saved.stamp == listing.stamp {
                return Ok(Some(saved.clone()));
            }
        }
        // Inventory may still be running or omit directories outside metadata.
        for entry in fs::read_dir(path)? {
            let entry = entry?;
            let name = entry.file_name();
            let name = name.to_string_lossy();
            if crate::is_removal_name(&name) {
                continue;
            }
            // Unix directory entries usually already have the type. On Windows
            // junctions and other reparse points need the attributes as well.
            #[cfg(windows)]
            if linked(&entry.metadata()?) {
                continue;
            }
            listing.record_type(&name, entry.file_type()?);
        }
        Ok(Some(self.save(path.to_owned(), listing)))
    }
}
