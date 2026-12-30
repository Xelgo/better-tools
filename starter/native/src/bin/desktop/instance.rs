//! One reader per workspace. A second launch stays alive until the window
//! accepts the request or releases its lock after the reader has stopped.
use anyhow::{bail, ensure, Result};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io,
    path::{Path, PathBuf},
    thread,
    time::{Duration, Instant},
};
use tao::window::Window;
use wry::WebView;

const MAX_REQUEST: u64 = 128 * 1024;
// Allow the first instance to finish starting its reader and loading the UI.
const TIMEOUT: Duration = Duration::from_secs(120);

fn key(root: &Path) -> String {
    let root = root.to_string_lossy();
    if cfg!(windows) { root.replace('/', "\\").to_lowercase() } else { root.into_owned() }
}

pub fn window_folder(profile: &Path, root: &Path) -> Result<PathBuf> {
    let id = format!("{:x}", Sha256::digest(key(root).as_bytes()));
    let folder = profile.join("one-c/windows").join(&id[..24]);
    fs::create_dir_all(&folder)?;
    ensure!(dunce::canonicalize(&folder)? == folder, "Недопустимый путь окна рабочей области");
    Ok(folder)
}

fn acquire(file: &File) -> Result<bool> {
    match file.try_lock() {
        Ok(()) => Ok(true),
        Err(fs::TryLockError::WouldBlock) => Ok(false),
        Err(fs::TryLockError::Error(err)) => Err(err.into()),
    }
}

fn publish(folder: &Path, target: &Value) -> Result<PathBuf> {
    let mut message = tempfile::Builder::new().prefix("bt-open-").rand_bytes(16).tempfile_in(folder)?;
    serde_json::to_writer(&mut message, target)?;
    ensure!(message.as_file().metadata()?.len() < MAX_REQUEST, "Слишком длинный запрос открытия файла.");
    let path = message.path().with_extension("request");
    message.persist_noclobber(&path)?;
    Ok(path)
}

fn wait_for_window(lock: File, request: &Path, timeout: Duration) -> Result<Option<File>> {
    let started = Instant::now();
    let receiving = request.with_extension("receiving");
    let failed = request.with_extension("failed");
    loop {
        if acquire(&lock)? {
            // The previous owner can accept and close between any two checks.
            // Only removing our still-pending request *under the lock* permits
            // us to open the same file as the new primary.
            match fs::remove_file(request) {
                Ok(()) => return Ok(Some(lock)),
                Err(e) if e.kind() == io::ErrorKind::NotFound => {
                    ensure!(!receiving.try_exists()?, "Окно закрылось во время передачи файла.");
                }
                Err(e) => return Err(e.into()),
            }
        } else if request.try_exists()? || receiving.try_exists()? {
            if started.elapsed() >= timeout {
                // Only a still-pending request can safely be withdrawn.
                // A claimed request is never replayed by a later instance.
                match fs::remove_file(request) {
                    Ok(()) => bail!("Окно IDE не подтвердило открытие файла."),
                    Err(e) if e.kind() == io::ErrorKind::NotFound => {
                        ensure!(!receiving.try_exists()?, "Окно IDE не завершило передачу файла.");
                        continue;
                    }
                    Err(e) => return Err(e.into()),
                }
            }
            thread::sleep(Duration::from_millis(40));
            continue;
        }
        if failed.try_exists()? {
            let _ = fs::remove_file(failed);
            bail!("Не удалось передать файл открытому окну IDE.");
        }
        return Ok(None);
    }
}

pub fn single_instance(folder: &Path, target: &Value) -> Result<Option<File>> {
    let lock = fs::OpenOptions::new().read(true).write(true).create(true)
        .truncate(false).open(folder.join("window.lock"))?;
    if acquire(&lock)? {
        return Ok(Some(lock));
    }
    let request = publish(folder, target)?;
    let result = wait_for_window(lock, &request, TIMEOUT);
    if result.is_err() {
        // A timeout must not reopen this document on a later launch.
        let _ = fs::remove_file(request);
    }
    result
}

fn receive(folder: &Path, root: &Path, mut dispatch: impl FnMut(&Value) -> bool) {
    let Ok(list) = fs::read_dir(folder) else { return };
    for entry in list.flatten() {
        let file = entry.path();
        if !entry.file_name().to_string_lossy().starts_with("bt-open-")
            || file.extension().is_none_or(|ext| ext != "request")
            || !entry.file_type().is_ok_and(|t| t.is_file())
            || !entry.metadata().is_ok_and(|m| m.len() < MAX_REQUEST)
        {
            continue;
        }
        let Ok(data) = fs::read(&file) else { continue };
        let Ok(target) = serde_json::from_slice::<Value>(&data) else { continue };
        let Some(requested) = target["root"].as_str() else { continue };
        if key(Path::new(requested)) != key(root) {
            continue;
        }
        // The sender can withdraw a timed-out request. Claim it before
        // dispatch, so even a failed cleanup cannot cause a second dispatch.
        let receiving = file.with_extension("receiving");
        if fs::rename(&file, &receiving).is_err() {
            continue;
        }
        if dispatch(&target) {
            let _ = fs::remove_file(receiving);
        } else {
            let _ = fs::rename(receiving, file.with_extension("failed"));
        }
    }
}

pub fn incoming(folder: &Path, root: &Path, window: &Window, web: &WebView) {
    receive(folder, root, |target| {
        super::focus(window);
        web.evaluate_script(&format!("window.btDesktop.document({target})")).is_ok()
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn contender(folder: &Path) -> File {
        let file = fs::OpenOptions::new().read(true).write(true).open(folder.join("window.lock")).unwrap();
        assert!(!acquire(&file).unwrap());
        file
    }

    #[test]
    fn second_launch_delivers_to_the_right_window_only() {
        let temp = tempfile::tempdir().unwrap();
        let profile = dunce::canonicalize(temp.path()).unwrap();
        let a = profile.join("Первая область");
        let b = profile.join("Вторая область");
        let first = window_folder(&profile, &a).unwrap();
        let second = window_folder(&profile, &b).unwrap();
        let target = json!({"root":a, "project":"Общий", "path":"Документ.xml"});
        let _owner = single_instance(&first, &json!({"root":a})).unwrap().unwrap();
        let _other = single_instance(&second, &json!({"root":b})).unwrap().unwrap();
        let lock = contender(&first);
        let request = publish(&first, &target).unwrap();
        receive(&second, &b, |_| panic!("wrong window"));
        receive(&first, &b, |_| panic!("wrong workspace"));
        assert!(request.exists());
        receive(&first, &a, |message| {
            assert_eq!(*message, target);
            assert!(!request.exists());
            assert!(request.with_extension("receiving").exists());
            true
        });
        assert!(wait_for_window(lock, &request, Duration::ZERO).unwrap().is_none());
        receive(&first, &a, |_| panic!("duplicate request"));
    }

    #[test]
    fn closing_window_releases_before_or_after_publication() {
        for close_first in [true, false] {
            let temp = tempfile::tempdir().unwrap();
            let folder = temp.path();
            let target = json!({"root":folder, "path":"foo.bsl"});
            let mut owner = single_instance(folder, &target).unwrap();
            let lock = contender(folder);
            if close_first {
                drop(owner.take());
            }
            let request = publish(folder, &target).unwrap();
            drop(owner);
            let _new = wait_for_window(lock, &request, Duration::ZERO).unwrap().unwrap();
            assert!(!request.exists());
            let _other = contender(folder);
            receive(folder, folder, |_| panic!("already opened as primary"));
        }
    }

    #[test]
    fn next_owner_only_withdraws_its_own_request() {
        let temp = tempfile::tempdir().unwrap();
        let folder = temp.path();
        let target = json!({"root":folder, "path":"foo.bsl"});
        let other = json!({"root":folder, "path":"bar.bsl"});
        let owner = single_instance(folder, &target).unwrap().unwrap();
        let lock = contender(folder);
        let waiting = contender(folder);
        let request = publish(folder, &target).unwrap();
        let pending = publish(folder, &other).unwrap();
        drop(owner);
        let _new = wait_for_window(lock, &request, Duration::ZERO).unwrap().unwrap();
        let mut received = vec![];
        receive(folder, folder, |message| {
            received.push(message.clone());
            true
        });
        assert_eq!(received, vec![other]);
        assert!(wait_for_window(waiting, &pending, Duration::ZERO).unwrap().is_none());
        receive(folder, folder, |_| panic!("duplicate request"));
    }

    #[test]
    fn timeout_withdraws_unclaimed_request() {
        let temp = tempfile::tempdir().unwrap();
        let folder = temp.path();
        let target = json!({"root":folder, "path":"foo.bsl"});
        let _owner = single_instance(folder, &target).unwrap().unwrap();
        let lock = contender(folder);
        let request = publish(folder, &target).unwrap();
        assert!(wait_for_window(lock, &request, Duration::ZERO).is_err());
        assert!(!request.exists());
        receive(folder, folder, |_| panic!("timed out request"));
    }

    #[test]
    fn closing_after_dispatch_never_reopens_the_file() {
        for success in [true, false] {
            let temp = tempfile::tempdir().unwrap();
            let folder = temp.path();
            let target = json!({"root":folder, "path":"foo.bsl"});
            let owner = single_instance(folder, &target).unwrap().unwrap();
            let lock = contender(folder);
            let request = publish(folder, &target).unwrap();
            receive(folder, folder, |_| success);
            drop(owner);
            let result = wait_for_window(lock, &request, Duration::ZERO);
            if success {
                assert!(result.unwrap().is_none());
            } else {
                assert!(result.is_err());
            }
            assert_eq!(fs::read_dir(folder).unwrap().count(), 1);
        }
    }
}
