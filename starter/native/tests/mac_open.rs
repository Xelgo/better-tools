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

// Compare AppKit's handling of the same reopen Apple event with and without a sheet.
#[cfg(target_os = "macos")]
fn probe_reopen(app: &objc2_app_kit::NSApplication) {
    use objc2::{
        ClassType, msg_send,
        rc::Retained,
        runtime::{AnyObject, Bool, Imp, Sel},
        sel,
    };
    use objc2_app_kit::NSApplication;
    use objc2_foundation::{NSAppleEventDescriptor as Descriptor, NSAppleEventSendOptions};
    use std::sync::atomic::{AtomicBool, Ordering::Relaxed};

    static CALLED: AtomicBool = AtomicBool::new(false);
    unsafe extern "C-unwind" fn observe(
        _: &AnyObject,
        _: Sel,
        _: &NSApplication,
        visible: Bool,
    ) -> Bool {
        CALLED.store(true, Relaxed);
        visible
    }
    let delegate = app.delegate().unwrap();
    let class = AsRef::<AnyObject>::as_ref(&*delegate).class();
    let method = class
        .instance_method(sel!(applicationShouldHandleReopen:hasVisibleWindows:))
        .unwrap();
    let target = Descriptor::currentProcessDescriptor();
    // kCoreEventClass, kAEReopenApplication, kAutoGenerateReturnID, kAnyTransactionID.
    let event: Retained<Descriptor> = unsafe {
        msg_send![Descriptor::class(), appleEventWithEventClass: u32::from_be_bytes(*b"aevt"),
            eventID: u32::from_be_bytes(*b"rapp"), targetDescriptor: &*target,
            returnID: -1i16, transactionID: 0i32]
    };
    CALLED.store(false, Relaxed);
    let hook: unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSApplication, Bool) -> Bool = observe;
    // Observe only this synchronous send to ourselves, preserving tao's return value.
    let original = unsafe { method.set_implementation(std::mem::transmute::<_, Imp>(hook)) };
    let reply =
        event.sendEventWithOptions_timeout_error(NSAppleEventSendOptions::WaitForReply, 2.0);
    unsafe { method.set_implementation(original) };
    eprintln!(
        "mac_open: rapp modal={} reply={} delegate={}",
        app.modalWindow().is_some(),
        reply.is_ok(),
        CALLED.load(Relaxed)
    );
}

#[cfg(target_os = "macos")]
fn main() {
    use objc2::MainThreadMarker;
    use objc2_app_kit::{NSApplication, NSApplicationDelegate, NSModalPanelRunLoopMode};
    use objc2_foundation::{NSArray, NSRunLoop, NSString, NSTimer, NSURL};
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
    events.run_return(|event, _, flow| {
        if matches!(event, Event::MainEventsCleared) && !done {
            probe_reopen(&NSApplication::sharedApplication(mtm));
            for discard in [false, true] {
                let prompt =
                    close_alert::new(mtm, "Unsaved changes", "Cancel", "Close without saving");
                let sheet = prompt.clone();
                let drive = block2::RcBlock::new(move |_: NonNull<NSTimer>| {
                    let app = NSApplication::sharedApplication(mtm);
                    assert_eq!(app.modalWindow().as_deref(), Some(&*sheet.alert.window()));
                    probe_reopen(&app);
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
                assert_eq!(
                    launch::pending(),
                    [PathBuf::from("/a b.bsl"), PathBuf::from("/second.bsl")]
                );
                assert!(launch::pending().is_empty());
            }
            done = true;
            *flow = ControlFlow::Exit;
        }
    });
    assert!(done);
    finished.send(()).unwrap();
    watchdog.join().unwrap();
    eprintln!("mac_open: openURLs and reopen passed for cancel and discard");
}
