//! Use the same APFS spelling and workspace identity as storage.py.
use objc2_foundation::NSString;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::ffi::{CStr, OsStr};
use std::fs;
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

pub fn disk(path: PathBuf) -> PathBuf {
    if path.as_os_str().as_bytes().is_ascii() {
        return path;
    }
    let mut options = fs::File::options();
    options
        .read(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW);
    let Ok(file) = options.open(&path) else {
        return path;
    };
    let mut buf = [0u8; libc::PATH_MAX as usize];
    // F_GETPATH writes a NUL-terminated path into a PATH_MAX buffer.
    if unsafe { libc::fcntl(file.as_raw_fd(), libc::F_GETPATH, buf.as_mut_ptr()) } == -1 {
        return path;
    }
    CStr::from_bytes_until_nul(&buf)
        .map(|s| PathBuf::from(OsStr::from_bytes(s.to_bytes())))
        .unwrap_or(path)
}

pub fn workspace(home: &Path, root: PathBuf) -> PathBuf {
    let Some(name) = root.to_str().filter(|s| !s.is_ascii()) else {
        return root;
    };
    let real = disk(root.clone());
    let local = root.join(".BetterTools");
    let marker = local.join("workspace-id.json");
    if local.is_symlink() || marker.is_symlink() {
        return real;
    }
    let identity = |p: &Path| p.metadata().map(|m| (m.dev(), m.ino())).ok();
    let same = |p: &Path| p == root || identity(p).is_some_and(|id| Some(id) == identity(&root));
    let text = NSString::from_str(real.to_str().unwrap_or(name));
    let nfd = text.decomposedStringWithCanonicalMapping();
    if marker.is_file() {
        let saved = fs::read(marker)
            .ok()
            .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
            .and_then(|data| data["workspacePath"].as_str().map(String::from));
        if let Some(p) = saved.filter(|p| {
            p == name
                || (NSString::from_str(p).decomposedStringWithCanonicalMapping() == nfd
                    && same(Path::new(p)))
        }) {
            return p.into();
        }
    } else {
        let nfc = text.precomposedStringWithCanonicalMapping();
        for p in [name.to_owned(), nfc.to_string(), nfd.to_string()] {
            let key = format!("{:x}.json", Sha256::digest(p.as_bytes()));
            if home.join("workspaces").join(key).is_file() && same(Path::new(&p)) {
                return p.into();
            }
        }
    }
    real
}
