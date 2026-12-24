//! Keep the behaviour in step with one-c/windows_source_watch.py, the fallback without this program.
use serde_json::{json, value::RawValue, Value};
use std::collections::{BTreeSet, HashMap};
use std::error::Error;
use std::ffi::OsString;
use std::fs::{symlink_metadata, OpenOptions};
use std::io::{self, Write};
use std::os::windows::ffi::OsStringExt;
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::os::windows::io::AsRawHandle;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{channel, Receiver};
use std::time::{Duration, Instant};
use std::{mem, process, ptr, thread};
use windows_sys::Win32::Foundation::{ERROR_NOTIFY_ENUM_DIR, WAIT_TIMEOUT};
use windows_sys::Win32::Storage::FileSystem::*;
use windows_sys::Win32::System::IO::*;

// Without LAST_ACCESS: reading many modules would fill the buffer and cause full scans.
const NOTIFY: u32 = FILE_NOTIFY_CHANGE_FILE_NAME
    | FILE_NOTIFY_CHANGE_DIR_NAME
    | FILE_NOTIFY_CHANGE_ATTRIBUTES
    | FILE_NOTIFY_CHANGE_SIZE
    | FILE_NOTIFY_CHANGE_LAST_WRITE
    | FILE_NOTIFY_CHANGE_CREATION
    | FILE_NOTIFY_CHANGE_SECURITY;
// The limit for network folders.
const BUFFER: usize = 64 * 1024;

#[derive(Default)]
struct Batch {
    paths: BTreeSet<String>,
    overflow: bool,
    deadline: Option<Instant>,
}

impl Batch {
    fn flush(&mut self, id: &str) {
        let batch = mem::take(self);
        if batch.overflow {
            send(json!({"id": id, "paths": null}));
        } else if !batch.paths.is_empty() {
            send(json!({"id": id, "paths": batch.paths}));
        }
    }
}

fn send(message: Value) {
    let mut output = io::stdout().lock();
    let line = format!("{message}\n");
    if output
        .write_all(line.as_bytes())
        .and_then(|()| output.flush())
        .is_err()
    {
        process::exit(0); // The reader is gone.
    }
}

fn changes(mut data: &[u8]) -> Result<Vec<(u32, OsString)>, Box<dyn Error>> {
    let mut result = Vec::new();
    while !data.is_empty() {
        let field = |at: usize| {
            let bytes = data.get(at..at + 4).ok_or("Incomplete notification")?;
            Ok::<_, Box<dyn Error>>(u32::from_le_bytes(bytes.try_into()?))
        };
        let (next, action, size) = (field(0)? as usize, field(4)?, field(8)? as usize);
        let name = data
            .get(12..12 + size)
            .filter(|name| !name.is_empty())
            .ok_or("Incomplete notification")?;
        let name: Vec<_> = name
            .chunks_exact(2)
            .map(|unit| u16::from_le_bytes([unit[0], unit[1]]))
            .collect();
        result.push((action, OsString::from_wide(&name)));
        if next == 0 {
            break;
        }
        data = data.get(next..).ok_or("Incomplete notification")?;
    }
    Ok(result)
}

fn plain_directory(path: &Path) -> bool {
    symlink_metadata(path).is_ok_and(|info| {
        info.file_attributes() & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)
            == FILE_ATTRIBUTE_DIRECTORY
    })
}

fn observe(
    id: &str,
    root: &Path,
    external: bool,
    barriers: &Receiver<Value>,
) -> Result<(), Box<dyn Error>> {
    let directory = if external {
        root.parent().ok_or("No parent folder")?
    } else {
        root
    };
    let descriptor = root.file_name().unwrap_or_default().to_string_lossy();
    let nested = root.file_stem().unwrap_or_default().to_string_lossy() + "/";
    let folder = OpenOptions::new()
        .access_mode(FILE_LIST_DIRECTORY)
        .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED)
        .open(directory)?;
    let handle = folder.as_raw_handle();
    // Notifications are aligned to 4 bytes.
    let mut storage = vec![0_u32; BUFFER / 4];
    let buffer = storage.as_mut_ptr();
    let mut batch = Batch::default();
    let mut held = None;
    let mut ready = false;
    loop {
        let mut overlapped = OVERLAPPED::default();
        let request = ptr::addr_of_mut!(overlapped);
        // SAFETY: the function returns only after the request has completed or failed,
        // so the buffer and the request outlive every write of the system.
        if unsafe {
            ReadDirectoryChangesW(
                handle,
                buffer.cast(),
                BUFFER as u32,
                1,
                NOTIFY,
                ptr::null_mut(),
                request,
                None,
            )
        } == 0
        {
            return Err(io::Error::last_os_error().into());
        }
        if !ready {
            send(json!({"id": id, "ready": true}));
            ready = true;
        }
        let wait = |timeout: u32| {
            let mut count = 0;
            // SAFETY: the handle and the request are valid, see above.
            if unsafe { GetOverlappedResultEx(handle, request, &mut count, timeout, 0) } != 0 {
                return Ok(Some(count as usize));
            }
            let error = io::Error::last_os_error();
            match error.raw_os_error().map(|code| code as u32) {
                Some(WAIT_TIMEOUT) => Ok(None),
                // The changes did not fit, the same as no data.
                Some(ERROR_NOTIFY_ENUM_DIR) => Ok(Some(0)),
                _ => {
                    // SAFETY: as above. If only the wait failed, the request is still pending.
                    unsafe {
                        CancelIoEx(handle, request);
                        GetOverlappedResult(handle, request, &mut count, 1);
                    }
                    Err(error)
                }
            }
        };
        let count = 'wait: loop {
            let now = Instant::now();
            if batch.deadline.is_some_and(|deadline| deadline <= now) {
                batch.flush(id);
            }
            let timeout = batch.deadline.map_or(50, |deadline| {
                (deadline - now).as_millis().min(49) as u32 + 1
            });
            if let Some(count) = wait(timeout)? {
                break count;
            }
            // Acknowledge a snapshot only after draining pending directory notifications.
            while let Some(token) = held.take().or_else(|| barriers.try_recv().ok()) {
                if let Some(count) = wait(1)? {
                    held = Some(token);
                    break 'wait count;
                }
                batch.flush(id);
                send(json!({"id": id, "barrier": token}));
            }
        };
        // The system completes the request with no data when its own buffer was full.
        batch.overflow |= count == 0;
        // SAFETY: the request has completed and filled this many bytes.
        let data = unsafe { std::slice::from_raw_parts(buffer.cast::<u8>(), count) };
        for (action, name) in changes(data)? {
            let rel = name.to_string_lossy().replace('\\', "/");
            if rel.split('/').any(|part| part.starts_with('.'))
                || external && rel != descriptor && !rel.starts_with(&*nested)
                || batch.overflow
                || batch.paths.contains(&rel)
            {
                continue;
            }
            // Listing a new folder can change its own LAST_WRITE. Its children have their own
            // notifications, so only creation, removal, moves and reparse points matter.
            if action == FILE_ACTION_MODIFIED && plain_directory(&directory.join(&name)) {
                continue;
            }
            batch.paths.insert(rel);
            // A name with a broken surrogate pair cannot be sent, so the reader scans the project.
            batch.overflow = name.to_str().is_none() || batch.paths.len() > 1024;
        }
        if batch.deadline.is_none() && (batch.overflow || !batch.paths.is_empty()) {
            batch.deadline = Some(Instant::now() + Duration::from_millis(120));
        }
    }
}

/// Returns when stdin is closed. The process then ends together with its threads.
pub fn run() -> Result<(), Box<dyn Error>> {
    let mut lines = io::stdin().lines();
    // Raw values: a path with a broken surrogate pair fails only its own project.
    let projects: Vec<HashMap<String, Box<RawValue>>> =
        serde_json::from_str(&lines.next().ok_or("No projects")??)?;
    let mut queues = HashMap::new();
    for project in projects {
        let text = |key: &str| serde_json::from_str::<String>(project[key].get());
        let id = text("id")?;
        let Ok(root) = text("path").map(PathBuf::from) else {
            send(json!({"id": id, "failed": true}));
            continue;
        };
        let external = text("kind")? == "external";
        let (sender, barriers) = channel();
        queues.insert(id.clone(), sender);
        thread::spawn(move || {
            if observe(&id, &root, external, &barriers).is_err() {
                send(json!({"id": id, "failed": true}));
            }
        });
    }
    for line in lines {
        let request: Value = serde_json::from_str(&line?)?;
        let queue = request["id"].as_str().and_then(|id| queues.get(id));
        // A failed watcher no longer reads its queue. The reader does not wait for it.
        let _ = queue
            .ok_or("Unknown project")?
            .send(request["barrier"].clone());
    }
    Ok(())
}
