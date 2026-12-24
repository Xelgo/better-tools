//! A long download in the window: how much has come and whether the user has cancelled it.
#![cfg_attr(not(windows), allow(dead_code))]
use anyhow::{ensure, Context, Error, Result};
use serde_json::{json, Value};
use std::{
    io::{self, Read, Write},
    sync::atomic::{AtomicBool, Ordering::SeqCst},
    time::{Duration, Instant},
};

/// The window sets it at any moment, while the thread of commands is busy with the download.
pub static CANCELLED: AtomicBool = AtomicBool::new(false);

/// `total` is 0 when the length of this stage is unknown.
pub fn progress(step: &str, done: u64, total: u64) -> Value {
    json!({"progress":{"step":step,"done":done,"total":total}})
}

/// Copies the data and reports `done` and `total` about ten times a second. `failed` explains an error of the source.
pub fn receive(
    mut source: impl Read,
    failed: impl Fn(io::Error) -> Error,
    mut target: impl Write,
    (step, total): (&str, u64),
    report: &dyn Fn(Value),
) -> Result<()> {
    let mut buffer = vec![0; 1 << 16];
    let mut done = 0;
    let mut last = Instant::now();
    report(progress(step, 0, total));
    loop {
        ensure!(!CANCELLED.load(SeqCst), "Скачивание отменено.");
        let size = source.read(&mut buffer).map_err(&failed)?;
        if size == 0 {
            break;
        }
        let write = target.write_all(&buffer[..size]);
        write.context("Не удалось записать скачанный файл")?;
        done += size as u64;
        if last.elapsed() > Duration::from_millis(100) {
            last = Instant::now();
            report(progress(step, done, total));
        }
    }
    report(progress(step, done, total));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    #[test]
    fn progress_and_cancel() {
        let seen = RefCell::new(vec![]);
        let report = |v: Value| seen.borrow_mut().push(v["progress"].clone());
        let mut target = vec![];
        receive(
            &[7; 100_000][..],
            Error::from,
            &mut target,
            ("Шаг", 100_000),
            &report,
        )
        .unwrap();
        assert_eq!(target, [7; 100_000]);
        let first = json!({"step":"Шаг","done":0,"total":100_000});
        let last = json!({"step":"Шаг","done":100_000,"total":100_000});
        assert_eq!(seen.borrow().first(), Some(&first));
        assert_eq!(seen.borrow().last(), Some(&last));

        struct Endless;
        impl Read for Endless {
            fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
                CANCELLED.store(true, SeqCst);
                Ok(buffer.len())
            }
        }
        let mut target = vec![];
        let result = receive(Endless, Error::from, &mut target, ("Шаг", 1), &|_| ());
        CANCELLED.store(false, SeqCst);
        assert!(result.unwrap_err().to_string().contains("отменено"));
        assert_eq!(target.len(), 1 << 16);
    }
}
