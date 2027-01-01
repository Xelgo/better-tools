//! Match the spelling on APFS without changing case or following a different link.
use objc2_foundation::NSString;
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};

fn equivalent(a: &Path, b: &Path) -> bool {
    let (Some(a), Some(b)) = (a.to_str(), b.to_str()) else {
        return false;
    };
    NSString::from_str(a).decomposedStringWithCanonicalMapping()
        == NSString::from_str(b).decomposedStringWithCanonicalMapping()
}

pub fn disk(path: PathBuf) -> PathBuf {
    if !path.as_os_str().as_encoded_bytes().is_ascii() {
        if let Ok(real) = path.canonicalize() {
            if real != path && equivalent(&path, &real) {
                return real;
            }
        }
    }
    path
}

// The reader checks the literal path in the marker. Keep its key for an existing workspace.
pub fn workspace(path: PathBuf) -> PathBuf {
    let root = disk(path);
    let local = root.join(".BetterTools");
    let marker = local.join("workspace-id.json");
    if root.as_os_str().as_encoded_bytes().is_ascii()
        || local.is_symlink()
        || marker.is_symlink()
        || !marker.is_file()
    {
        return root;
    }
    let saved = fs::read(marker)
        .ok()
        .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
        .and_then(|data| data["workspacePath"].as_str().map(PathBuf::from));
    saved
        .filter(|p| equivalent(p, &root) && p.canonicalize().is_ok_and(|real| real == root))
        .unwrap_or(root)
}
