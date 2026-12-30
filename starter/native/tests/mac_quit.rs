// A quit request must reach the hook of the window and must not end the process
// by itself. AppKit requires the main thread, so this test has no test harness.
#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/quit.rs"]
mod quit;

#[cfg(target_os = "macos")]
fn main() {
    use objc2::{
        runtime::{AnyClass, AnyObject},
        sel, MainThreadMarker,
    };
    use objc2_app_kit::NSApplication;
    use std::sync::{
        atomic::{AtomicUsize, Ordering::Relaxed},
        Arc,
    };
    use tao::event_loop::EventLoopBuilder;

    // The delegate of tao must exist before anything asks the application.
    let _events = EventLoopBuilder::<()>::with_user_event().build();
    let app = NSApplication::sharedApplication(MainThreadMarker::new().unwrap());
    let asked = Arc::new(AtomicUsize::new(0));
    let wake = asked.clone();
    quit::install(move || {
        wake.fetch_add(1, Relaxed);
        // The window answers after its question. Here the refusal is immediate.
        quit::answer(false);
        true
    });
    quit::started();

    let delegate = app.delegate().expect("tao installs an application delegate");
    let class: &AnyClass = AsRef::<AnyObject>::as_ref(&*delegate).class();
    assert!(class.instance_method(sel!(applicationShouldTerminate:)).is_some(),
        "the delegate must answer a quit request");

    // -terminate: runs the modal loop of AppKit until the answer arrives.
    app.terminate(None);
    assert_eq!(asked.load(Relaxed), 1, "a quit request must reach the hook");

    // A refusal is not remembered: the next request asks again.
    app.terminate(None);
    assert_eq!(asked.load(Relaxed), 2);

    // An answer without a request changes nothing.
    quit::answer(true);
    assert_eq!(asked.load(Relaxed), 2);
}
