//! The files and folders macOS asks to open at launch.
//!
//! LaunchServices sends the open-documents Apple event between
//! `applicationWillFinishLaunching:` and `applicationDidFinishLaunching:`, and
//! AppKit calls `application:openURLs:` there. tao turns it into `Event::Opened`,
//! but only for a running loop, and its `run_return` cannot be called twice in
//! one process: the control flow stays `ExitWithCode` in a static, so a loop
//! that only waits for the launch would stop the real one at once. The launch
//! sequence is therefore completed before the window is built, and
//! `application:openURLs:` is wrapped to keep the paths it receives.

use std::path::PathBuf;

/// Paths macOS asked to open with this launch. Empty on other systems.
#[cfg(not(target_os = "macos"))]
pub fn opened() -> Vec<PathBuf> {
    Vec::new()
}

#[cfg(target_os = "macos")]
pub fn opened() -> Vec<PathBuf> {
    use objc2::MainThreadMarker;
    use objc2_app_kit::NSApplication;
    let Some(mtm) = MainThreadMarker::new() else { return Vec::new() };
    let app = NSApplication::sharedApplication(mtm);
    // AppKit answers the open documents inside this call: the order of the
    // launch sequence is willFinishLaunching, open documents, didFinishLaunching.
    unsafe {
        platform::wrap(&app);
        app.finishLaunching();
    }
    platform::take()
}

#[cfg(target_os = "macos")]
mod platform {
    use objc2::{
        runtime::{AnyClass, AnyObject, Imp, Sel},
        sel,
    };
    use objc2_app_kit::NSApplication;
    use objc2_foundation::{NSArray, NSURL};
    use std::{
        mem,
        path::PathBuf,
        sync::{
            atomic::{AtomicBool, AtomicUsize, Ordering},
            Mutex,
        },
    };

    /// The delegate method tao installed before we wrapped it.
    static ORIGINAL: AtomicUsize = AtomicUsize::new(0);
    /// AppKit keeps sending open documents here. Only the launch is recorded.
    static RECORD: AtomicBool = AtomicBool::new(true);
    static OPENED: Mutex<Vec<PathBuf>> = Mutex::new(Vec::new());

    type OpenUrls = unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSApplication, &NSArray<NSURL>);

    /// Replaces `application:openURLs:` of the delegate class and keeps the old method.
    pub(super) unsafe fn wrap(app: &NSApplication) {
        if ORIGINAL.load(Ordering::Acquire) != 0 { return; }
        let Some(delegate) = app.delegate() else { return };
        let class: &AnyClass = AsRef::<AnyObject>::as_ref(&*delegate).class();
        let selector = sel!(application:openURLs:);
        // A delegate without this method has nothing to forward to.
        let Some(method) = class.instance_method(selector) else { return };
        let current: OpenUrls = open_urls;
        let previous = method.set_implementation(mem::transmute::<_, Imp>(current));
        ORIGINAL.store(previous as usize, Ordering::Release);
    }

    pub(super) fn take() -> Vec<PathBuf> {
        RECORD.store(false, Ordering::Release);
        OPENED.lock().map(|mut paths| mem::take(&mut *paths)).unwrap_or_default()
    }

    unsafe extern "C-unwind" fn open_urls(
        this: &AnyObject, cmd: Sel, app: &NSApplication, urls: &NSArray<NSURL>,
    ) {
        if RECORD.load(Ordering::Acquire) {
            if let Ok(mut paths) = OPENED.lock() {
                for index in 0..urls.count() {
                    let url = urls.objectAtIndex(index);
                    if url.isFileURL() {
                        if let Some(path) = url.path() {
                            paths.push(PathBuf::from(path.to_string()));
                        }
                    }
                }
            }
        }
        let original = ORIGINAL.load(Ordering::Acquire);
        if original != 0 {
            let original: OpenUrls = mem::transmute::<usize, OpenUrls>(original);
            original(this, cmd, app, urls);
        }
    }
}
