//! AppKit assigns Escape and a special layout to a button named "Cancel".
use block2::{RcBlock, StackBlock};
use objc2::{MainThreadMarker, rc::Retained};
use objc2_app_kit::{
    NSAlert, NSApplication, NSButton, NSEvent, NSEventMask, NSEventModifierFlags, NSModalResponse,
    NSWindow,
};
use objc2_foundation::NSString;
use std::ptr::{NonNull, null_mut};
use tao::{platform::macos::WindowExtMacOS, window::Window};

#[derive(Clone)]
pub struct CloseAlert {
    pub alert: Retained<NSAlert>,
    pub cancel: Retained<NSButton>,
    pub discard: Retained<NSButton>,
}

pub fn new(mtm: MainThreadMarker, warning: &str, cancel: &str, discard: &str) -> CloseAlert {
    let alert = NSAlert::new(mtm);
    alert.setMessageText(&NSString::from_str("Better Tools IDE"));
    alert.setInformativeText(&NSString::from_str(warning));
    // An empty title hides the button. Reserve its width without matching
    // AppKit's special "Cancel" title during layout.
    let stay = alert.addButtonWithTitle(&NSString::from_str(&format!("{cancel} ")));
    let discard = alert.addButtonWithTitle(&NSString::from_str(discard));
    if objc2::available!(macos = 11.0) {
        discard.setHasDestructiveAction(true);
    }
    alert.layout();
    stay.setTitle(&NSString::from_str(cancel));
    stay.setKeyEquivalent(&NSString::from_str("\r"));
    stay.setKeyEquivalentModifierMask(NSEventModifierFlags::empty());
    // NSAlert returns the button's tag, even if AppKit rearranges the buttons.
    stay.setTag(10);
    discard.setTag(11);
    // With keyboard navigation on, Space presses the focused button.
    alert.window().setInitialFirstResponder(Some(&stay));
    CloseAlert {
        alert,
        cancel: stay,
        discard,
    }
}

impl CloseAlert {
    pub fn discards(&self, response: NSModalResponse) -> bool {
        response == self.discard.tag()
    }

    pub fn escape(&self, window: isize, key: &str) -> Option<&NSButton> {
        (key == "\x1b" && window == self.alert.window().windowNumber()).then_some(&self.cancel)
    }

    pub fn run(&self, win: &Window) -> bool {
        // The caller keeps tao's window alive throughout the modal loop.
        let Some(parent) = (unsafe { win.ns_window().cast::<NSWindow>().as_ref() }) else {
            return false;
        };
        let mtm = MainThreadMarker::from(&*self.alert);
        let focus = NSApplication::sharedApplication(mtm).keyWindow();
        // A button has only one key equivalent. Keep Return on the default
        // button and send Escape to that same button only in this alert.
        let prompt = self.clone();
        let handler = RcBlock::new(move |event: NonNull<NSEvent>| {
            // AppKit supplies a live key-down event on the main thread.
            let key = unsafe { event.as_ref() };
            if let Some(button) = key
                .charactersIgnoringModifiers()
                .and_then(|s| prompt.escape(key.windowNumber(), &s.to_string()))
            {
                unsafe { button.performClick(None) };
                return null_mut();
            }
            event.as_ptr()
        });
        // The handler returns the original event or null. Remove only our own monitor.
        let monitor = unsafe {
            NSEvent::addLocalMonitorForEventsMatchingMask_handler(NSEventMask::KeyDown, &handler)
        };
        // As in rfd, attach the sheet before entering the synchronous modal loop.
        let completion = StackBlock::new(move |response| {
            NSApplication::sharedApplication(mtm).stopModalWithCode(response);
        });
        self.alert
            .beginSheetModalForWindow_completionHandler(parent, Some(&completion));
        let response = self.alert.runModal();
        if let Some(monitor) = monitor {
            unsafe { NSEvent::removeMonitor(&monitor) };
        }
        if let Some(window) = focus {
            window.makeKeyAndOrderFront(None);
        }
        self.discards(response)
    }
}
