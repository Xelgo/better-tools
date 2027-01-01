//! The files and folders macOS asks to open at launch or during a native dialog.
//!
//! LaunchServices sends the open-documents Apple event, and AppKit answers it only while
//! the queue of the application is read: on a current macOS the event may come after
//! `finishLaunching()` has returned. The launch is therefore completed before the window
//! is built and the queue is pumped until the answer has come; a path that arrives later
//! is taken before the event loop starts. tao turns that answer into `Event::Opened` for a
//! running loop only, and `run_return` cannot be called twice in one process: the control
//! flow stays `ExitWithCode` in a static, so a loop that only waits for the launch would
//! stop the real one at once. `application:openURLs:` is therefore wrapped to keep the
//! paths it receives, and the delegate itself keeps its own methods.

use std::path::PathBuf;

/// Paths macOS asked to open with this launch. Empty on other systems.
#[cfg(not(target_os = "macos"))]
pub fn opened() -> Vec<PathBuf> {
    Vec::new()
}

/// Paths macOS delivered after `opened()` had returned. Recording goes on. Empty on other systems.
#[cfg(not(target_os = "macos"))]
pub fn pending() -> Vec<PathBuf> {
    Vec::new()
}

#[cfg(target_os = "macos")]
pub fn pending() -> Vec<PathBuf> {
    platform::drain()
}

/// The rest of the launch paths. Empty on other systems.
#[cfg(not(target_os = "macos"))]
pub fn late() -> Vec<PathBuf> {
    Vec::new()
}

#[cfg(target_os = "macos")]
pub fn opened() -> Vec<PathBuf> {
    use objc2::MainThreadMarker;
    use objc2_app_kit::NSApplication;
    let Some(mtm) = MainThreadMarker::new() else { return Vec::new() };
    let app = NSApplication::sharedApplication(mtm);
    // The answer may come during the launch or while the queue is read: the observer and the
    // wrapped method come before both.
    let watching = platform::watch(mtm);
    unsafe {
        platform::wrap(&app);
        app.finishLaunching();
        platform::wait(&app);
    }
    // The launch is known by now, whatever it was. Paths that come later go to `late`.
    drop(watching);
    platform::drain()
}

#[cfg(target_os = "macos")]
pub fn late() -> Vec<PathBuf> {
    // A command-line target skips opened(), but its window runs the same dialogs.
    if let Some(mtm) = objc2::MainThreadMarker::new() {
        let app = objc2_app_kit::NSApplication::sharedApplication(mtm);
        unsafe { platform::wrap(&app) };
    }
    platform::take()
}

#[cfg(target_os = "macos")]
pub use platform::{callback, forward, remaining};

#[cfg(target_os = "macos")]
mod platform {
    use objc2::{
        define_class, msg_send,
        rc::Retained,
        runtime::{AnyClass, AnyObject, Bool, Imp, Sel},
        sel, MainThreadMarker, MainThreadOnly,
    };
    use objc2_app_kit::{
        NSApplication, NSApplicationDidFinishLaunchingNotification,
        NSApplicationLaunchIsDefaultLaunchKey, NSEventMask,
    };
    use objc2_foundation::{
        NSArray, NSDate, NSDefaultRunLoopMode, NSNotification, NSNotificationCenter, NSNumber,
        NSObject, NSString, NSURL,
    };
    use std::{
        ffi::OsString,
        mem,
        path::PathBuf,
        sync::{
            atomic::{AtomicBool, Ordering},
            Mutex, OnceLock,
        },
        time::{Duration, Instant},
    };

    /// How long a launch that gets no answer of LaunchServices waits for one.
    const LIMIT: Duration = Duration::from_secs(3);
    /// The longest wait for one event of the queue.
    const SLICE: f64 = 0.05;

    // Only our own child launchers pass a queue after the first path.
    const NEXT: &str = "--bt-next";

    pub fn forward(paths: Vec<PathBuf>, launch: impl FnOnce(Vec<OsString>)) {
        if paths.is_empty() { return; }
        let mut args: Vec<_> = paths.into_iter().map(PathBuf::into_os_string).collect();
        if args.len() > 1 { args.insert(1, NEXT.into()); }
        launch(args);
    }

    pub fn remaining(mut args: impl Iterator<Item = OsString>) -> Vec<PathBuf> {
        if args.next().is_some_and(|arg| arg == NEXT) {
            args.map(PathBuf::from).collect()
        } else {
            Vec::new()
        }
    }

    /// The delegate methods tao installed before we wrapped them.
    static ORIGINAL: OnceLock<OpenUrls> = OnceLock::new();
    static REOPEN: OnceLock<Reopen> = OnceLock::new();
    /// At launch there is no tao callback yet. Later, it cannot be entered recursively.
    static RECORD: AtomicBool = AtomicBool::new(true);
    static IN_CALLBACK: AtomicBool = AtomicBool::new(false);
    static OPENED: Mutex<Vec<PathBuf>> = Mutex::new(Vec::new());
    /// AppKit said that this launch opens no document.
    static ORDINARY: AtomicBool = AtomicBool::new(false);

    type OpenUrls = unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSApplication, &NSArray<NSURL>);
    type Reopen = unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSApplication, Bool) -> Bool;

    /// tao holds its callback mutex even when a sheet or panel has no modalWindow.
    pub fn callback() -> impl Drop {
        struct Callback;
        impl Drop for Callback {
            fn drop(&mut self) {
                IN_CALLBACK.store(false, Ordering::Release);
            }
        }
        IN_CALLBACK.store(true, Ordering::Release);
        Callback
    }

    define_class!(
        // SAFETY: NSObject has no subclassing requirements. AppKit posts the notification on the main thread.
        #[unsafe(super = NSObject)]
        #[thread_kind = MainThreadOnly]
        #[name = "BtLaunchObserver"]
        struct LaunchObserver;

        impl LaunchObserver {
            // - (void)launchFinished:(NSNotification *)note
            #[unsafe(method(launchFinished:))]
            fn finished(&self, note: &NSNotification) {
                let info = note.userInfo();
                let value = info.as_deref().and_then(|info| {
                    // SAFETY: the keys of the user info of a notification are strings, and
                    // AppKit puts a number under this key of this notification.
                    unsafe {
                        let info = info.cast_unchecked::<NSString, AnyObject>();
                        info.objectForKey(NSApplicationLaunchIsDefaultLaunchKey)
                    }
                });
                // A launch that opens a document says NO here: only YES ends the wait.
                let ordinary = value.and_then(|value| value.downcast::<NSNumber>().ok());
                if ordinary.is_some_and(|value| value.boolValue()) {
                    ORDINARY.store(true, Ordering::Release);
                }
            }
        }
    );

    /// Our observer of the end of the launch. Leaves the notification centre when dropped.
    pub(super) struct Watching {
        center: Retained<NSNotificationCenter>,
        observer: Retained<LaunchObserver>,
    }

    impl Drop for Watching {
        fn drop(&mut self) {
            // SAFETY: the pair is exactly what `watch` registered, and only that.
            unsafe {
                self.center.removeObserver_name_object(
                    &self.observer,
                    Some(NSApplicationDidFinishLaunchingNotification),
                    None,
                );
            }
        }
    }

    /// Registers an observer of our own: the delegate keeps every method AppKit gave it.
    pub(super) fn watch(mtm: MainThreadMarker) -> Watching {
        let observer = LaunchObserver::alloc(mtm).set_ivars(());
        // SAFETY: NSObject has no requirements, and this object is ours alone.
        let observer: Retained<LaunchObserver> = unsafe { msg_send![super(observer), init] };
        let center = NSNotificationCenter::defaultCenter();
        // SAFETY: the observer implements `launchFinished:` with the signature of a notification.
        unsafe {
            center.addObserver_selector_name_object(
                &observer,
                sel!(launchFinished:),
                Some(NSApplicationDidFinishLaunchingNotification),
                None,
            );
        }
        Watching { center, observer }
    }

    /// Wrap the two delegate methods that call tao synchronously.
    pub(super) unsafe fn wrap(app: &NSApplication) {
        if ORIGINAL.get().is_some() { return; }
        let Some(delegate) = app.delegate() else { return };
        let class: &AnyClass = AsRef::<AnyObject>::as_ref(&*delegate).class();
        let selector = sel!(application:openURLs:);
        // A delegate without this method has nothing to forward to.
        let Some(method) = class.instance_method(selector) else { return };
        let current: OpenUrls = open_urls;
        let previous = method.set_implementation(mem::transmute::<_, Imp>(current));
        let _ = ORIGINAL.set(mem::transmute::<Imp, OpenUrls>(previous));
        if let Some(method) = class.instance_method(sel!(applicationShouldHandleReopen:hasVisibleWindows:)) {
            let current: Reopen = reopen;
            let previous = method.set_implementation(mem::transmute::<_, Imp>(current));
            let _ = REOPEN.set(mem::transmute::<Imp, Reopen>(previous));
        }
    }

    unsafe extern "C-unwind" fn reopen(
        this: &AnyObject, cmd: Sel, app: &NSApplication, visible: Bool,
    ) -> Bool {
        // The IDE ignores Event::Reopen. Preserve tao's answer to AppKit.
        if IN_CALLBACK.load(Ordering::Acquire) { return visible; }
        REOPEN.get().map_or(visible, |original| original(this, cmd, app, visible))
    }

    /// Pumps the queue of the application until the launch knows what it opens.
    pub(super) unsafe fn wait(app: &NSApplication) {
        let end = Instant::now() + LIMIT;
        loop {
            // A launch that opens documents gets its paths, an ordinary one gets the
            // notification: either answer ends the wait.
            if ORDINARY.load(Ordering::Acquire) || received() { return; }
            let left = end.saturating_duration_since(Instant::now());
            if left.is_zero() { return; }
            let slice = left.min(Duration::from_secs_f64(SLICE));
            let date = NSDate::dateWithTimeIntervalSinceNow(slice.as_secs_f64());
            let event = app.nextEventMatchingMask_untilDate_inMode_dequeue(
                NSEventMask::Any,
                Some(&*date),
                NSDefaultRunLoopMode,
                true,
            );
            if let Some(event) = event {
                app.sendEvent(&event);
            }
        }
    }

    /// Paths recorded so far. Recording goes on.
    pub(super) fn drain() -> Vec<PathBuf> {
        OPENED.lock().map(|mut paths| mem::take(&mut *paths)).unwrap_or_default()
    }

    /// The paths of a late launch. Recording stops: tao delivers the next ones to its loop.
    pub(super) fn take() -> Vec<PathBuf> {
        RECORD.store(false, Ordering::Release);
        drain()
    }

    /// Whether the wrapped delegate has received a path that nobody has taken yet.
    fn received() -> bool {
        OPENED.lock().is_ok_and(|paths| !paths.is_empty())
    }

    unsafe extern "C-unwind" fn open_urls(
        this: &AnyObject, cmd: Sel, app: &NSApplication, urls: &NSArray<NSURL>,
    ) {
        let deferred = IN_CALLBACK.load(Ordering::Acquire);
        if deferred || RECORD.load(Ordering::Acquire) {
            if let Ok(mut paths) = OPENED.lock() {
                for index in 0..urls.count() {
                    let url = urls.objectAtIndex(index);
                    if url.isFileURL() {
                        if let Some(path) = url.path() {
                            let path = PathBuf::from(path.to_string());
                            if !deferred || !paths.contains(&path) {
                                paths.push(path);
                            }
                        }
                    }
                }
            }
        }
        if deferred { return; }
        if let Some(original) = ORIGINAL.get() {
            original(this, cmd, app, urls);
        }
    }
}
