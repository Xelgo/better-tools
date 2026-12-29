// A cached directory name can refer to another directory by the time a worker
// opens its module. Check the open itself, before reading anything from it.
use std::fs::File;
use std::io;
use std::path::Path;

#[cfg(target_os = "macos")]
pub fn open(path: &Path) -> io::Result<File> {
    use std::os::unix::fs::OpenOptionsExt;
    File::options()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW_ANY | libc::O_NONBLOCK)
        .open(path)
}

#[cfg(all(unix, not(target_os = "macos")))]
pub fn open(path: &Path) -> io::Result<File> {
    use std::ffi::CString;
    use std::os::fd::{AsRawFd, FromRawFd};
    use std::os::unix::ffi::OsStrExt;

    let flags = libc::O_RDONLY | libc::O_CLOEXEC | libc::O_NOFOLLOW | libc::O_NONBLOCK;
    #[cfg(target_os = "linux")]
    {
        let name = CString::new(path.as_os_str().as_bytes())?;
        // SAFETY: open_how consists of integer fields, including zeroed mode.
        let mut how: libc::open_how = unsafe { std::mem::zeroed() };
        how.flags = flags as u64;
        how.resolve = libc::RESOLVE_NO_SYMLINKS;
        // SAFETY: name and how are valid for this call. A successful open
        // transfers ownership of the new descriptor to File.
        let fd = unsafe {
            libc::syscall(
                libc::SYS_openat2,
                libc::AT_FDCWD,
                name.as_ptr(),
                &how,
                std::mem::size_of_val(&how),
            )
        };
        if fd >= 0 {
            return Ok(unsafe { File::from_raw_fd(fd as i32) });
        }
        let error = io::Error::last_os_error();
        if !matches!(error.raw_os_error(), Some(libc::ENOSYS | libc::EPERM)) {
            return Err(error);
        }
    }

    // Older kernels only protect the last component with O_NOFOLLOW.
    let mut parent: Option<File> = None;
    let mut parts = path.iter().peekable();
    while let Some(part) = parts.next() {
        let name = CString::new(part.as_bytes())?;
        let dir = parent.as_ref().map_or(libc::AT_FDCWD, AsRawFd::as_raw_fd);
        let mode = if parts.peek().is_some() {
            flags | libc::O_DIRECTORY
        } else {
            flags
        };
        // SAFETY: dir stays open for the call, name is NUL-terminated and
        // O_CREAT is absent. Only a new descriptor is converted to a File.
        let fd = unsafe { libc::openat(dir, name.as_ptr(), mode) };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        parent = Some(unsafe { File::from_raw_fd(fd) });
    }
    parent.ok_or_else(|| io::ErrorKind::InvalidInput.into())
}

#[cfg(windows)]
pub fn open(path: &Path, expected: &Path) -> io::Result<File> {
    use std::ffi::OsString;
    use std::os::windows::ffi::OsStringExt;
    use std::os::windows::fs::OpenOptionsExt;
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::Storage::FileSystem::{
        GetFinalPathNameByHandleW, FILE_FLAG_OPEN_REPARSE_POINT,
    };

    let file = File::options()
        .read(true)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)?;
    let mut buffer = vec![0u16; expected.as_os_str().len() + 1];
    // SAFETY: the handle is live and the writable buffer has len UTF-16 units.
    let n = unsafe {
        GetFinalPathNameByHandleW(
            file.as_raw_handle(),
            buffer.as_mut_ptr(),
            buffer.len() as u32,
            0,
        )
    } as usize;
    if n == 0 {
        return Err(io::Error::last_os_error());
    }
    if n >= buffer.len() || Path::new(&OsString::from_wide(&buffer[..n])) != expected {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    Ok(file)
}
