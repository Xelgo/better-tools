//! Quit requests from the Dock, the quit Apple event, `osascript -e quit` and logout.
//!
//! AppKit asks the delegate `applicationShouldTerminate:` and ends the process at
//! once when no one answers. tao has no such method, so it is added to the class
//! of the current delegate at run time. The answer is `NSTerminateLater`: AppKit
//! waits in a modal run loop while our own loop runs the same check as for
//! `WindowEvent::CloseRequested`. A refusal keeps the window and the text and
//! cancels a logout, a consent ends the program and lets the logout go on.
//!
//! The answer is sent from a timer in the common run loop modes, one run loop
//! turn later. AppKit may continue termination inside
//! `replyToApplicationShouldTerminate:`, and tao's `applicationWillTerminate:`
//! would then take the callback mutex that the event loop callback already
//! holds.
//!
//! A request before the loop runs ends at once: the reader of a window that has
//! not appeared yet stops on its closed input, and the system releases the lock
//! of the window. A request during the closing ends at once as well, after the
//! reader of the window has already stopped.

#[cfg(target_os = "macos")]
pub use platform::{answer, closing, install, started};

/// Other systems close the window through `WindowEvent::CloseRequested` only.
#[cfg(not(target_os = "macos"))]
pub fn install(_wake: impl Fn() -> bool + Send + Sync + 'static) {}

#[cfg(not(target_os = "macos"))]
pub fn started() {}

#[cfg(not(target_os = "macos"))]
pub fn closing() {}

#[cfg(not(target_os = "macos"))]
pub fn answer(_now: bool) {}

#[cfg(target_os = "macos")]
mod platform {
    use objc2::{
        ffi,
        runtime::{AnyClass, AnyObject, Imp, Sel},
        sel, MainThreadMarker,
    };
    use objc2_app_kit::{NSApplication, NSApplicationTerminateReply};
    use objc2_foundation::{NSRunLoop, NSRunLoopCommonModes, NSTimer};
    use std::{
        mem,
        sync::{
            atomic::{AtomicBool, Ordering},
            OnceLock,
        },
    };

    /// Sends `Ui::Quit` into the event loop. `false` when the loop is gone.
    type Wake = Box<dyn Fn() -> bool + Send + Sync>;

    static WAKE: OnceLock<Wake> = OnceLock::new();
    /// The event loop runs and can answer a request.
    static STARTED: AtomicBool = AtomicBool::new(false);
    /// The program is leaving: a request must not wait for an answer.
    static CLOSING: AtomicBool = AtomicBool::new(false);
    /// AppKit waits for the answer of `applicationShouldTerminate:`.
    static PENDING: AtomicBool = AtomicBool::new(false);
    /// The answer is on its way: it is sent once.
    static ANSWERED: AtomicBool = AtomicBool::new(false);
    /// The answer the timer sends.
    static DECISION: AtomicBool = AtomicBool::new(false);

    /// Adds `applicationShouldTerminate:` and the method of the timer to the
    /// class of the delegate tao has just installed.
    pub fn install(wake: impl Fn() -> bool + Send + Sync + 'static) {
        let _ = WAKE.set(Box::new(wake));
        let Some(mtm) = MainThreadMarker::new() else { return };
        let app = NSApplication::sharedApplication(mtm);
        let Some(delegate) = app.delegate() else { return };
        let class: &AnyClass = AsRef::<AnyObject>::as_ref(&*delegate).class();
        let target = class as *const AnyClass as *mut AnyClass;
        unsafe {
            // A delegate that already answers the request is left alone.
            let ask = sel!(applicationShouldTerminate:);
            if class.instance_method(ask).is_none() {
                let method: unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSApplication) -> NSApplicationTerminateReply =
                    should_terminate;
                ffi::class_addMethod(target, ask, mem::transmute::<_, Imp>(method), b"Q@:@\0".as_ptr().cast());
            }
            let timer = sel!(btIdeReplyTerminate:);
            if class.instance_method(timer).is_none() {
                let method: unsafe extern "C-unwind" fn(&AnyObject, Sel, &NSTimer) = reply_terminate;
                ffi::class_addMethod(target, timer, mem::transmute::<_, Imp>(method), b"v@:@\0".as_ptr().cast());
            }
        }
    }

    pub fn started() {
        STARTED.store(true, Ordering::Release);
    }

    pub fn closing() {
        CLOSING.store(true, Ordering::Release);
        // A request that is already waiting must not hold AppKit.
        answer(true);
    }

    /// Answers the request AppKit is waiting for. Nothing happens without one.
    pub fn answer(now: bool) {
        if !PENDING.load(Ordering::Acquire) || ANSWERED.swap(true, Ordering::AcqRel) { return; }
        if now {
            CLOSING.store(true, Ordering::Release);
        }
        DECISION.store(now, Ordering::Release);
        if !defer() {
            // A lost answer would hold AppKit for ever.
            reply(now);
        }
    }

    fn reply(now: bool) {
        PENDING.store(false, Ordering::Release);
        ANSWERED.store(false, Ordering::Release);
        let Some(mtm) = MainThreadMarker::new() else { return };
        NSApplication::sharedApplication(mtm).replyToApplicationShouldTerminate(now);
    }

    /// Answers one run loop turn later, outside the event loop callback.
    fn defer() -> bool {
        let Some(mtm) = MainThreadMarker::new() else { return false };
        let app = NSApplication::sharedApplication(mtm);
        let Some(delegate) = app.delegate() else { return false };
        let target: &AnyObject = AsRef::<AnyObject>::as_ref(&*delegate);
        unsafe {
            let timer = NSTimer::timerWithTimeInterval_target_selector_userInfo_repeats(
                0.0, target, sel!(btIdeReplyTerminate:), None, false,
            );
            NSRunLoop::mainRunLoop().addTimer_forMode(&timer, NSRunLoopCommonModes);
        }
        true
    }

    /// `- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender`
    unsafe extern "C-unwind" fn should_terminate(
        _this: &AnyObject, _cmd: Sel, app: &NSApplication,
    ) -> NSApplicationTerminateReply {
        use NSApplicationTerminateReply as Reply;
        if !STARTED.load(Ordering::Acquire) {
            // Nothing to ask: the loop has not started.
            return Reply::TerminateNow;
        }
        if app.modalWindow().is_some() {
            // A native dialog runs inside a callback of the event loop, which would not see
            // this request until the dialog is closed. The user answers the dialog first.
            return Reply::TerminateCancel;
        }
        if PENDING.load(Ordering::Acquire) {
            // The question is open or its answer is on the way, and that one answer ends the
            // first request. A second promise would never be kept.
            return Reply::TerminateCancel;
        }
        if CLOSING.load(Ordering::Acquire) {
            return Reply::TerminateNow;
        }
        PENDING.store(true, Ordering::Release);
        if !WAKE.get().is_some_and(|wake| wake()) {
            // The loop is gone and cannot answer.
            PENDING.store(false, Ordering::Release);
            return Reply::TerminateNow;
        }
        Reply::TerminateLater
    }

    /// The answer of `applicationShouldTerminate:`, one run loop turn later.
    unsafe extern "C-unwind" fn reply_terminate(_this: &AnyObject, _cmd: Sel, _timer: &NSTimer) {
        reply(DECISION.load(Ordering::Acquire));
    }
}
