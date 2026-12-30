//! A long download in the window: how much has come and whether the user has cancelled it.
use crate::curl;
use anyhow::{bail, Context, Error, Result};
use serde_json::{json, Value};
use std::{
    fmt,
    io::{self, Read, Write},
    sync::{
        atomic::{AtomicBool, Ordering::SeqCst},
        mpsc::{sync_channel, Receiver, RecvTimeoutError},
    },
    thread,
    time::{Duration, Instant},
};

/// The window sets it at any moment, while the thread of commands is busy with the download.
pub static CANCELLED: AtomicBool = AtomicBool::new(false);

#[cfg(test)]
pub fn with_isolated_cancellation(test: &str, run: impl FnOnce()) {
    const CHILD: &str = "BT_TEST_DOWNLOAD_CANCELLATION";
    if std::env::var(CHILD).as_deref() == Ok(test) {
        run();
        return;
    }

    // Cancellation also stops curl. Run tests that change it in their own process so other
    // tests can keep using the normal download code in parallel.
    let output = std::process::Command::new(std::env::current_exe().unwrap())
        .args(["--exact", test])
        .env(CHILD, test)
        .output()
        .unwrap();
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(
        output.status.success() && stdout.contains("running 1 test"),
        "{test}:\n{stdout}\n{}",
        String::from_utf8_lossy(&output.stderr),
    );
}

#[derive(Debug)]
pub struct Cancelled(pub &'static str);
impl fmt::Display for Cancelled {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str(self.0)
    }
}
impl std::error::Error for Cancelled {}

pub fn check() -> Result<()> {
    if CANCELLED.load(SeqCst) {
        return Err(Cancelled(tr!("Установка отменена.")).into());
    }
    Ok(())
}

/// `total` is 0 when the length of this stage is unknown.
pub fn progress(step: &str, done: u64, total: u64) -> Value {
    json!({"progress":{"step":step,"done":done,"total":total}})
}

/// The last stage: from here on the installation only finishes.
pub fn last_stage(step: &str) -> Value {
    json!({"progress":{"step":step,"cancel":false}})
}

/// The window needs only some events per second.
pub struct Pace(Instant);
impl Pace {
    pub fn new() -> Self {
        Self(Instant::now())
    }
    pub fn due(&mut self) -> bool {
        let due = self.0.elapsed() >= Duration::from_millis(250);
        if due {
            self.0 = Instant::now();
        }
        due
    }
}

fn next<T>(source: &Receiver<T>) -> Result<T> {
    loop {
        check().inspect_err(|_| curl::stop())?;
        match source.recv_timeout(Duration::from_millis(50)) {
            Ok(value) => return Ok(value),
            Err(RecvTimeoutError::Timeout) => (),
            Err(_) => bail!(tr!("Скачивание прервалось. Повторите попытку.")),
        }
    }
}

/// A silent server can block `work` for a minute, but a cancel must not wait for it.
pub fn aside<T: Send + 'static>(work: impl FnOnce() -> T + Send + 'static) -> Result<T> {
    let (send, receive) = sync_channel(1);
    thread::spawn(move || send.send(work()));
    let result = next(&receive)?;
    // `work` could notice the cancel first, and its error would look like a failure.
    check()?;
    Ok(result)
}

/// Copies the data and reports `done` and `total`. `failed` explains an error of the source.
pub fn receive(
    mut source: impl Read + Send + 'static,
    failed: impl Fn(io::Error) -> Error,
    mut target: impl Write,
    (step, total): (&str, u64),
    report: &dyn Fn(Value),
) -> Result<()> {
    // After a cancel the thread cannot send and closes the source.
    let (send, parts) = sync_channel(16);
    thread::spawn(move || loop {
        let mut part = vec![0; 1 << 16];
        let read = source.read(&mut part).map(|size| {
            part.truncate(size);
            part
        });
        let more = read.as_ref().is_ok_and(|part| !part.is_empty());
        if send.send(read).is_err() || !more {
            break;
        }
    });
    let mut done = 0;
    let mut pace = Pace::new();
    report(progress(step, 0, total));
    loop {
        let part = next(&parts)?.map_err(&failed)?;
        if part.is_empty() {
            break;
        }
        let write = target.write_all(&part);
        write.context(tr!("Не удалось записать скачанный файл"))?;
        done += part.len() as u64;
        if pace.due() {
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
    fn progress_and_failure() {
        let seen = RefCell::new(vec![]);
        let report = |v: Value| seen.borrow_mut().push(v["progress"].clone());
        let mut target = vec![];
        let source = io::Cursor::new([7; 100_000]);
        let stage = ("Шаг", 100_000);
        receive(source, Error::from, &mut target, stage, &report).unwrap();
        assert_eq!(target, [7; 100_000]);
        let first = json!({"step":"Шаг","done":0,"total":100_000});
        let last = json!({"step":"Шаг","done":100_000,"total":100_000});
        assert_eq!(seen.borrow().first(), Some(&first));
        assert_eq!(seen.borrow().last(), Some(&last));

        struct Broken;
        impl Read for Broken {
            fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
                Err(io::Error::other("обрыв"))
            }
        }
        let failed = |e: io::Error| Error::from(e).context("Сеть");
        let error = receive(Broken, failed, vec![], ("Шаг", 1), &|_| ()).unwrap_err();
        assert_eq!(format!("{error:#}"), "Сеть: обрыв");
    }

    #[test]
    fn rare_events() {
        struct Slow(u32);
        impl Read for Slow {
            fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
                thread::sleep(Duration::from_millis(5));
                self.0 -= 1;
                Ok(if self.0 == 0 { 0 } else { buffer.len() })
            }
        }
        let count = RefCell::new(0);
        let begin = Instant::now();
        let report = |_| *count.borrow_mut() += 1;
        receive(Slow(100), Error::from, io::sink(), ("Шаг", 0), &report).unwrap();
        let most = begin.elapsed().as_millis() / 250 + 2;
        assert!((3..=most).contains(&count.take()));
    }

    #[test]
    fn cancel_does_not_wait_for_the_server() {
        with_isolated_cancellation(
            "download::tests::cancel_does_not_wait_for_the_server",
            assert_cancel_does_not_wait_for_the_server,
        );
    }

    fn assert_cancel_does_not_wait_for_the_server() {
        struct Silent;
        impl Read for Silent {
            fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
                thread::sleep(Duration::from_secs(60));
                Ok(0)
            }
        }
        let cancel = || {
            CANCELLED.store(false, SeqCst);
            thread::spawn(|| {
                thread::sleep(Duration::from_millis(200));
                CANCELLED.store(true, SeqCst);
            });
            Instant::now()
        };
        let begin = cancel();
        let opened = aside(|| thread::sleep(Duration::from_secs(60)));
        assert!(opened.unwrap_err().is::<Cancelled>());
        assert!(begin.elapsed() < Duration::from_secs(5));
        CANCELLED.store(false, SeqCst);
        let noticed = aside(|| {
            thread::sleep(Duration::from_millis(10));
            CANCELLED.store(true, SeqCst);
        });
        assert!(noticed.unwrap_err().is::<Cancelled>());
        let begin = cancel();
        let read = receive(Silent, Error::from, vec![], ("Шаг", 1), &|_| ());
        CANCELLED.store(false, SeqCst);
        assert!(read.unwrap_err().is::<Cancelled>());
        assert!(begin.elapsed() < Duration::from_secs(5));
    }
}
