use std::io;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, Builder, ScopedJoinHandle};

#[derive(Debug)]
pub(crate) enum Failure<E> {
    Start(io::Error),
    Panic,
    Read(E),
}

pub(crate) fn run<T: Send, E: Send>(
    count: usize,
    failed: &AtomicBool,
    read: impl Fn() -> Result<T, E> + Sync,
) -> Result<Vec<T>, Failure<E>> {
    thread::scope(|scope| {
        gather(count, failed, || {
            Builder::new().spawn_scoped(scope, || {
                let result = read();
                if result.is_err() {
                    failed.store(true, Ordering::Relaxed);
                }
                result
            })
        })
    })
}

// Always join even after a failed spawn or read. Dropping a panicking handle
// would let thread::scope unwind across the Python boundary.
fn gather<'a, T: 'a, E: 'a>(
    count: usize,
    failed: &AtomicBool,
    mut start: impl FnMut() -> io::Result<ScopedJoinHandle<'a, Result<T, E>>>,
) -> Result<Vec<T>, Failure<E>> {
    let mut handles = Vec::new();
    let mut batches = Vec::new();
    let mut error = None;
    for _ in 0..count {
        if failed.load(Ordering::Relaxed) {
            break;
        }
        match start() {
            Ok(handle) => handles.push(handle),
            Err(e) => {
                failed.store(true, Ordering::Relaxed);
                error = Some(Failure::Start(e));
                break;
            }
        }
    }
    for handle in handles {
        let failure = match handle.join() {
            Ok(Ok(batch)) => {
                batches.push(batch);
                continue;
            }
            Ok(Err(e)) => Failure::Read(e),
            Err(_) => Failure::Panic,
        };
        failed.store(true, Ordering::Relaxed);
        error.get_or_insert(failure);
    }
    error.map_or(Ok(batches), Err)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Barrier;

    #[test]
    fn failed_spawn_joins_started_worker() {
        let failed = AtomicBool::new(false);
        let mut first = true;
        let result = thread::scope(|s| {
            gather(2, &failed, || {
                if !first {
                    return Err(io::Error::other("thread limit"));
                }
                first = false;
                Builder::new().spawn_scoped(s, || {
                    while !failed.load(Ordering::Relaxed) {
                        thread::yield_now();
                    }
                    Ok::<_, ()>(())
                })
            })
        });
        assert!(matches!(result, Err(Failure::Start(e)) if e.to_string() == "thread limit"));
    }

    #[test]
    fn worker_panic_is_an_error() {
        let failed = AtomicBool::new(false);
        let result = run(2, &failed, || -> Result<(), ()> { panic!("worker") });
        assert!(matches!(result, Err(Failure::Panic)));
        assert!(failed.load(Ordering::Relaxed));
    }

    #[test]
    fn read_error_interrupts_sibling_before_join() {
        let failed = AtomicBool::new(false);
        let both = Barrier::new(2);
        let result = run(2, &failed, || {
            if both.wait().is_leader() {
                return Err("file");
            }
            while !failed.load(Ordering::Relaxed) {
                thread::yield_now();
            }
            Ok(())
        });
        assert!(matches!(result, Err(Failure::Read("file"))));
    }
}
