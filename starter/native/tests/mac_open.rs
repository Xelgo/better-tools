// Drive the real delegate inside a tao callback. A timer on the main run loop
// cannot enforce the deadline when that thread is waiting for its own mutex.
#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/close_alert.rs"]
mod close_alert;
#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/launch.rs"]
#[allow(dead_code)]
mod launch;

#[cfg(target_os = "macos")]
fn main() {
    use objc2::MainThreadMarker;
    use objc2_app_kit::{NSApplication, NSApplicationDelegate, NSModalPanelRunLoopMode};
    use objc2_foundation::{NSArray, NSDefaultRunLoopMode, NSRunLoop, NSString, NSTimer, NSURL};
    use std::{path::PathBuf, ptr::NonNull, sync::mpsc, time::Duration};
    use tao::{
        event::Event,
        event_loop::{ControlFlow, EventLoopBuilder},
        platform::run_return::EventLoopExtRunReturn,
        window::WindowBuilder,
    };

    let (finished, wait) = mpsc::channel();
    let watchdog = std::thread::spawn(move || {
        if wait.recv_timeout(Duration::from_secs(20)).is_err() {
            eprintln!("mac_open: deadline exceeded in the modal event loop");
            std::process::abort();
        }
    });
    let mut events = EventLoopBuilder::<()>::with_user_event().build();
    let mtm = MainThreadMarker::new().unwrap();
    let window = WindowBuilder::new().build(&events).unwrap();
    // A window with a command-line target skips launch::opened().
    assert!(launch::late().is_empty());
    let mut done = false;
    let mut opened = Vec::new();
    events.run_return(|event, _, flow| {
        let _callback = launch::callback();
        if let Event::Opened { urls } = event {
            opened.extend(urls.iter().map(|url| url.to_file_path().unwrap()));
            *flow = ControlFlow::Exit;
            return;
        }
        if matches!(event, Event::MainEventsCleared) && !done {
            // Some sheets and panels have no modalWindow. The mutex is still held.
            let app = NSApplication::sharedApplication(mtm);
            assert!(app.modalWindow().is_none());
            let file = NSURL::fileURLWithPath_isDirectory(&NSString::from_str("/panel.bsl"), false);
            app.delegate()
                .unwrap()
                .application_openURLs(&app, &NSArray::from_slice(&[&*file]));
            assert_eq!(launch::pending(), [PathBuf::from("/panel.bsl")]);
            for discard in [false, true] {
                let prompt =
                    close_alert::new(mtm, "Unsaved changes", "Cancel", "Close without saving");
                let sheet = prompt.clone();
                let drive = block2::RcBlock::new(move |_: NonNull<NSTimer>| {
                    let app = NSApplication::sharedApplication(mtm);
                    assert_eq!(app.modalWindow().as_deref(), Some(&*sheet.alert.window()));
                    let delegate = app.delegate().unwrap();
                    let file =
                        |path| NSURL::fileURLWithPath_isDirectory(&NSString::from_str(path), false);
                    let a = file("/a b.bsl");
                    let b = file("/second.bsl");
                    eprintln!("mac_open: sending openURLs inside the unsaved changes sheet");
                    delegate.application_openURLs(&app, &NSArray::from_slice(&[&*a, &*b]));
                    delegate.application_openURLs(&app, &NSArray::from_slice(&[&*a]));
                    for visible in [true, false] {
                        assert_eq!(
                            delegate.applicationShouldHandleReopen_hasVisibleWindows(&app, visible),
                            visible
                        );
                    }
                    assert_eq!(app.modalWindow().as_deref(), Some(&*sheet.alert.window()));
                    let button = if discard {
                        &sheet.discard
                    } else {
                        &sheet.cancel
                    };
                    unsafe { button.performClick(None) };
                });
                // Only the main thread schedules and fires this one-shot timer.
                unsafe {
                    let timer = NSTimer::timerWithTimeInterval_repeats_block(0.0, false, &drive);
                    NSRunLoop::mainRunLoop().addTimer_forMode(&timer, NSModalPanelRunLoopMode);
                }
                assert_eq!(prompt.run(&window), discard);
                let paths = launch::pending();
                let expected = [PathBuf::from("/a b.bsl"), PathBuf::from("/second.bsl")];
                assert_eq!(paths, expected);
                // One child per handoff. Its first argument is the usual launch target.
                let mut targets = Vec::new();
                launch::forward(paths, |args| {
                    let mut args = args.into_iter();
                    targets.push(PathBuf::from(args.next().unwrap()));
                    launch::forward(launch::remaining(args), |args| {
                        assert_eq!(args.len(), 1);
                        targets.push(PathBuf::from(&args[0]));
                    });
                });
                assert_eq!(targets, expected);
                assert!(launch::pending().is_empty());
                launch::forward(launch::pending(), |_| panic!("duplicate launch"));
            }
            done = true;
            // After returning to AppKit, ordinary deliveries must reach tao exactly once.
            let ordinary = block2::RcBlock::new(move |_: NonNull<NSTimer>| {
                let app = NSApplication::sharedApplication(mtm);
                app.delegate()
                    .unwrap()
                    .application_openURLs(&app, &NSArray::from_slice(&[&*file]));
            });
            unsafe {
                let timer = NSTimer::timerWithTimeInterval_repeats_block(0.0, false, &ordinary);
                NSRunLoop::mainRunLoop().addTimer_forMode(&timer, NSDefaultRunLoopMode);
            }
            *flow = ControlFlow::Wait;
        }
    });
    assert!(done);
    assert_eq!(opened, [PathBuf::from("/panel.bsl")]);
    assert!(launch::pending().is_empty());
    finished.send(()).unwrap();
    watchdog.join().unwrap();
    eprintln!("mac_open: openURLs and reopen passed for cancel and discard");
}
