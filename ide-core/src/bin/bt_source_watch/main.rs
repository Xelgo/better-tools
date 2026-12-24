//! Source watcher of the reader. Other systems use one-c/sourceGuard.mjs with the same protocol.
#![windows_subsystem = "windows"] // A console program would also start conhost.exe.

#[cfg(windows)]
mod windows;

#[cfg(windows)]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    windows::run()
}

#[cfg(not(windows))]
fn main() {}
