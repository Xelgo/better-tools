// NSAlert and its modal event loop need the main thread.
#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/close_alert.rs"]
#[allow(dead_code)]
mod close_alert;

#[cfg(target_os = "macos")]
use {
    objc2::{MainThreadMarker, rc::Retained},
    objc2_app_kit::{NSApplication, NSButton, NSModalPanelRunLoopMode},
    objc2_foundation::{NSRunLoop, NSTimer},
    tao::{platform::macos::WindowExtMacOS, window::Window},
};

#[cfg(target_os = "macos")]
fn main() {
    use std::time::{Duration, Instant};
    use tao::{
        event::Event,
        event_loop::{ControlFlow, EventLoopBuilder},
        platform::{
            macos::{ActivationPolicy, EventLoopExtMacOS},
            run_return::EventLoopExtRunReturn,
        },
        window::WindowBuilder,
    };

    let mut events = EventLoopBuilder::<()>::with_user_event().build();
    events.set_activation_policy(ActivationPolicy::Regular);
    events.set_activate_ignoring_other_apps(true);
    let mtm = MainThreadMarker::new().unwrap();
    let parent = WindowBuilder::new()
        .with_title("IDE")
        .build(&events)
        .unwrap();
    let panel = WindowBuilder::new()
        .with_title("Panel")
        .build(&events)
        .unwrap();
    let app = NSApplication::sharedApplication(mtm);
    let mut deadline = None;
    let mut done = false;
    events.run_return(|event, _, flow| {
        if matches!(event, Event::MainEventsCleared) && !done {
            // Tao requests activation at launch. Let AppKit deliver the focus change.
            let window = unsafe { &*panel.ns_window().cast::<objc2_app_kit::NSWindow>() };
            let until = *deadline.get_or_insert_with(|| {
                window.makeKeyAndOrderFront(None);
                eprintln!(
                    "mac_close: initially active={}, panel key={}",
                    app.isActive(),
                    window.isKeyWindow()
                );
                Instant::now() + Duration::from_secs(5)
            });
            if (!app.isActive() || !window.isKeyWindow()) && Instant::now() < until {
                *flow = ControlFlow::WaitUntil(until);
                return;
            }
            if app.isActive() {
                assert!(window.isKeyWindow(), "Active app did not focus the panel");
            }
            check(mtm, &parent);
            eprintln!("mac_close: all 16 IDE sheet cases passed");
            done = true;
            *flow = ControlFlow::Exit;
        }
    });
    assert!(done);
}

#[cfg(target_os = "macos")]
fn check(mtm: MainThreadMarker, parent: &Window) {
    for (cancel, discard) in [
        ("Отмена", "Закрыть без сохранения"),
        ("Cancel", "Close without saving"),
        ("Отмена", "Перезагрузить без сохранения"),
        ("Cancel", "Reload without saving"),
    ] {
        let prompt = close_alert::new(mtm, "Better Tools IDE", cancel, discard);
        prompt.alert.layout();
        let stay = &prompt.cancel;
        let lose = &prompt.discard;
        assert_eq!(stay.title().to_string(), cancel);
        assert_eq!(lose.title().to_string(), discard);
        assert_eq!(stay.keyEquivalent().to_string(), "\r");
        assert!(stay.keyEquivalentModifierMask().is_empty());
        assert!(lose.keyEquivalent().to_string().is_empty());
        if objc2::available!(macos = 11.0) {
            assert!(!stay.hasDestructiveAction());
            assert!(lose.hasDestructiveAction());
        }
        let window = prompt.alert.window().windowNumber();
        assert_eq!(prompt.escape(window, "\x1b"), Some(&**stay));
        assert!(prompt.escape(window + 1, "\x1b").is_none());
        assert!(prompt.escape(window, "x").is_none());
        assert!(!prompt.discards(stay.tag()));
        assert!(!prompt.discards(0));
        assert!(prompt.discards(lose.tag()));
        lose.setTag(42);
        assert!(prompt.discards(42));
        assert!(!prompt.discards(1001));

        for answer in [
            Answer::Key("\x1b", 53),
            Answer::Key("\r", 36),
            Answer::Cancel,
            Answer::Discard,
        ] {
            let prompt = close_alert::new(mtm, "Better Tools IDE", cancel, discard);
            exercise(mtm, parent, prompt, answer);
        }
    }
}

#[cfg(target_os = "macos")]
#[derive(Clone, Copy, Debug)]
enum Answer {
    Key(&'static str, u16),
    Cancel,
    Discard,
}

#[cfg(target_os = "macos")]
fn timer(seconds: f64, action: impl Fn() + 'static) -> Retained<NSTimer> {
    let block = block2::RcBlock::new(move |_: std::ptr::NonNull<NSTimer>| action());
    // These one-shot timers are scheduled, fired and invalidated only on the main thread.
    unsafe {
        let timer = NSTimer::timerWithTimeInterval_repeats_block(seconds, false, &block);
        NSRunLoop::mainRunLoop().addTimer_forMode(&timer, NSModalPanelRunLoopMode);
        timer
    }
}

#[cfg(target_os = "macos")]
fn exercise(
    mtm: MainThreadMarker,
    parent: &Window,
    prompt: close_alert::CloseAlert,
    answer: Answer,
) {
    use objc2_app_kit::{NSEvent, NSEventModifierFlags, NSEventType};
    use objc2_foundation::{NSPoint, NSString};
    use std::{cell::Cell, rc::Rc};

    let app = NSApplication::sharedApplication(mtm);
    let focus = app.isActive().then(|| app.keyWindow().unwrap());
    let owner = parent.ns_window().cast::<objc2_app_kit::NSWindow>();
    let positions = Rc::new(Cell::new(None));
    let seen = positions.clone();
    let safe_focus = Rc::new(Cell::new(false));
    let focused = safe_focus.clone();
    let sheet = prompt.clone();
    let drive = timer(0.0, move || {
        let app = NSApplication::sharedApplication(mtm);
        let Some(window) = app.modalWindow() else {
            return;
        };
        if window != sheet.alert.window()
            || !window
                .sheetParent()
                .is_some_and(|w| std::ptr::eq(Retained::as_ptr(&w), owner))
        {
            app.stopModalWithCode(0);
            return;
        }
        // Measure the buttons in the attached sheet, after Auto Layout has placed them.
        window.contentView().unwrap().layoutSubtreeIfNeeded();
        let position = |button: &NSButton| button.convertRect_toView(button.bounds(), None).origin;
        seen.set(Some((position(&sheet.cancel), position(&sheet.discard))));
        focused.set(window.initialFirstResponder().is_some_and(|view| {
            std::ptr::eq(
                Retained::as_ptr(&view).cast::<NSButton>(),
                Retained::as_ptr(&sheet.cancel),
            )
        }));
        match answer {
            Answer::Key(key, code) => {
                let key = NSString::from_str(key);
                let event = NSEvent::keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode(
                    NSEventType::KeyDown, NSPoint::new(0.0, 0.0), NSEventModifierFlags::empty(),
                    0.0, window.windowNumber(), None, &key, &key, false, code,
                ).unwrap();
                app.postEvent_atStart(&event, true);
            }
            Answer::Cancel => unsafe { sheet.cancel.performClick(None) },
            Answer::Discard => unsafe { sheet.discard.performClick(None) },
        }
    });
    // A lost key must fail the test, even when the expected answer is cancellation.
    let deadline = timer(5.0, move || {
        NSApplication::sharedApplication(mtm).stopModalWithCode(0)
    });
    let discarded = prompt.run(parent);
    drive.invalidate();
    assert!(deadline.isValid(), "No response to {answer:?}");
    deadline.invalidate();
    let (a, b) = positions.get().expect("Expected a sheet on the IDE window");
    assert!(safe_focus.get(), "Focus must start on the safe button");
    // Window coordinates grow upwards. The default is above or to the right.
    assert!(
        a.y > b.y || (a.y == b.y && a.x > b.x),
        "{} at {a:?}, {} at {b:?}",
        prompt.cancel.title(),
        prompt.discard.title(),
    );
    assert_eq!(discarded, matches!(answer, Answer::Discard), "{answer:?}");
    if let Some(focus) = focus {
        assert_eq!(app.keyWindow(), Some(focus));
    } else {
        eprintln!("mac_close: skipped focus restoration for {answer:?} (application inactive)");
    }
}
