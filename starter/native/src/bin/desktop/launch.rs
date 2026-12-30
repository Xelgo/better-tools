//! The files and folders macOS asks to open at launch.
//!
//! LaunchServices sends the open-documents Apple event at the end of the launch,
//! and on a current macOS it arrives after `finishLaunching()` has returned:
//! AppKit answers it only while the queue of the application is pumped. The launch
//! is therefore completed before the window is built and the queue is pumped until
//! the answer has come. tao turns that answer into `Event::Opened` for a running
//! loop only, and `run_return` cannot be called twice in one process: the control
//! flow stays `ExitWithCode` in a static, so a loop that only waits for the launch
//! would stop the real one at once. `application:openURLs:` is therefore wrapped to
//! keep the paths it receives.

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
    // An ordinary launch is announced by a notification, a launch with documents by the
    // paths: both come during the launch or while the queue is pumped, so the observer
    // is installed first.
    let watching = unsafe { platform::watch(&app) };
    unsafe {
        platform::wrap(&app);
        app.finishLaunching();
        platform::wait(&app);
    }
    // The delegate keeps no listener of the launch after this point, whatever it received.
    drop(watching);
    platform::take()
}

#[cfg(target_os = "macos")]
mod platform {
    use objc2::{
        ffi,
        rc::Retained,
        runtime::{AnyClass, AnyObject, Imp, ProtocolObject, Sel},
        sel,
    };
    use objc2_app_kit::{
        NSApplication, NSApplicationDelegate, NSApplicationDidFinishLaunchingNotification,
        NSApplicationLaunchIsDefaultLaunchKey, NSEventMask,
    };
    use objc2_foundation::{
        NSArray, NSDate, NSDefaultRunLoopMode, NSNotification, NSNotificationCenter, NSNumber,
        NSString, NSURL,
    };
    use std::{
        mem,
        path::PathBuf,
        sync::{
            atomic::{AtomicBool, AtomicUsize, Ordering},
            Mutex,
        },
        time::{Duration, Instant},
    };

    /// How long a launch that gets no answer of LaunchServices waits for one.
    const LIMIT: Duration = Duration::from_secs(3);
    /// One turn of the queue. The date ends it, so the wait is not a busy loop.
    const SLICE: f64 = 0.05;

    /// The delegate method tao installed before we wrapped it.
    static ORIGINAL: AtomicUsize = AtomicUsize::new(0);
    /// AppKit keeps sending open documents here. Only the launch is recorded.
    static RECORD: AtomicBool = AtomicBool::new(true);
    static OPENED: Mutex<Vec<PathBuf>> = Mutex::new(Vec::new());
    /// AppKit said that this launch opens no document.
    static ORDINARY: AtomicBool = AtomicBool::new(false);

    type OpenUrls = unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSApplication, &NSArray<NSURL>);

    /// The delegate as the observer of the end of the launch. Removes the observer when dropped.
    pub(super) struct Watching {
        center: Retained<NSNotificationCenter>,
        delegate: Retained<ProtocolObject<dyn NSApplicationDelegate>>,
    }

    impl Drop for Watching {
        fn drop(&mut self) {
            let observer = AsRef::<AnyObject>::as_ref(&*self.delegate);
            // SAFETY: the pair is exactly what `watch` registered.
            unsafe {
                self.center.removeObserver_name_object(
                    observer,
                    Some(NSApplicationDidFinishLaunchingNotification),
                    None,
                );
            }
        }
    }

    /// Adds `btIdeLaunchFinished:` to the class of the delegate and listens there.
    pub(super) unsafe fn watch(app: &NSApplication) -> Option<Watching> {
        let delegate = app.delegate()?;
        let class: &AnyClass = AsRef::<AnyObject>::as_ref(&*delegate).class();
        let selector = sel!(btIdeLaunchFinished:);
        if class.instance_method(selector).is_none() {
            let method: unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSNotification) = launched;
            ffi::class_addMethod(
                class as *const AnyClass as *mut AnyClass,
                selector,
                mem::transmute::<_, Imp>(method),
                b"v@:@\0".as_ptr().cast(),
            );
        }
        let center = NSNotificationCenter::defaultCenter();
        center.addObserver_selector_name_object(
            AsRef::<AnyObject>::as_ref(&*delegate),
            selector,
            Some(NSApplicationDidFinishLaunchingNotification),
            None,
        );
        Some(Watching { center, delegate })
    }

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

    pub(super) fn take() -> Vec<PathBuf> {
        RECORD.store(false, Ordering::Release);
        OPENED.lock().map(|mut paths| mem::take(&mut *paths)).unwrap_or_default()
    }

    /// Whether the wrapped delegate has received a path of this launch.
    fn received() -> bool {
        OPENED.lock().is_ok_and(|paths| !paths.is_empty())
    }

    /// `- (void)btIdeLaunchFinished:(NSNotification *)note`
    unsafe extern "C-unwind" fn launched(_this: &AnyObject, _cmd: Sel, note: &NSNotification) {
        let info = note.userInfo();
        let ordinary = info.as_deref().and_then(|info| {
            // SAFETY: AppKit puts an NSNumber under this key of this notification.
            let info = info.cast_unchecked::<NSString, NSNumber>();
            info.objectForKey(NSApplicationLaunchIsDefaultLaunchKey).map(|value| value.boolValue())
        });
        // A launch that opens a document says NO here, and its paths come as the event.
        if ordinary == Some(true) {
            ORDINARY.store(true, Ordering::Release);
        }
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
