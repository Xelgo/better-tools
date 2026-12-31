// NSAlert needs the main thread. Lay out the real buttons without showing a modal window.
#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/close_alert.rs"]
mod close_alert;

#[cfg(target_os = "macos")]
fn main() {
    use objc2::MainThreadMarker;
    use objc2_app_kit::{NSApplication, NSButton};

    let mtm = MainThreadMarker::new().unwrap();
    let _app = NSApplication::sharedApplication(mtm);
    let position = |button: &NSButton| button.convertRect_toView(button.bounds(), None).origin;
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
        // Window coordinates grow upwards. The default is above or to the right.
        let (a, b) = (position(stay), position(lose));
        assert!(a.y > b.y || (a.y == b.y && a.x > b.x));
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
    }
}
