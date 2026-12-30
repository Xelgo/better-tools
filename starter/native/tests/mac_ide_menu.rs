// AppKit can only install the real application menu on the main thread.
#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/menu.rs"]
mod menu;

#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/panel_view.rs"]
mod panel_view;

/// A key that the page of a detached panel left goes up the responder chain into the menu.
#[cfg(target_os = "macos")]
mod panel_keys {
    use std::cell::Cell;

    use objc2::{
        define_class, msg_send, rc::Retained, runtime::AnyObject, sel, DefinedClass,
        MainThreadMarker, MainThreadOnly,
    };
    use objc2_app_kit::{
        NSApplication, NSEvent, NSEventModifierFlags as Keys, NSEventType, NSMenu, NSView, NSWindow,
    };
    use objc2_foundation::{NSObject, NSPoint, NSString};
    use tao::{platform::macos::WindowExtMacOS, window::Window};

    define_class!(
        // SAFETY: NSObject has no subclassing requirements. AppKit sends actions on the main thread.
        #[unsafe(super = NSObject)]
        #[thread_kind = MainThreadOnly]
        #[ivars = Cell<u32>]
        struct Recorder;

        impl Recorder {
            #[unsafe(method(record:))]
            fn record(&self, _sender: &AnyObject) {
                self.ivars().set(self.ivars().get() + 1);
            }
        }
    );

    define_class!(
        // SAFETY: NSView has no subclassing requirements. AppKit sends keys on the main thread.
        #[unsafe(super = NSView)]
        #[thread_kind = MainThreadOnly]
        #[ivars = ()]
        struct KeyView;

        impl KeyView {
            /// The first responder of a panel is its WebView, which takes the keys the page used
            /// and leaves the rest. A plain view stands for it here.
            #[unsafe(method(acceptsFirstResponder))]
            fn accepts_first_responder(&self) -> bool {
                true
            }
        }
    );

    fn key(flags: Keys, chars: &str, code: u16, window: &NSWindow) -> Retained<NSEvent> {
        NSEvent::keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode(
            NSEventType::KeyDown,
            NSPoint::new(0.0, 0.0),
            flags,
            0.0,
            window.windowNumber(),
            None,
            &NSString::from_str(chars),
            &NSString::from_str(chars),
            false,
            code,
        )
        .expect("AppKit did not create a key event")
    }

    /// The view of a panel must pass the keys of its page to the menu of the application, as the
    /// view of the main window does. A key that the menu does not take goes nowhere else.
    pub fn check(app: &NSApplication, win: &Window) {
        let mtm = MainThreadMarker::new().expect("AppKit requires the main thread");
        let target = Recorder::alloc(mtm).set_ivars(Cell::new(0));
        // SAFETY: Initialize the NSObject superclass after setting the Rust ivars.
        let target: Retained<Recorder> = unsafe { msg_send![super(target), init] };
        let bar = NSMenu::new(mtm);
        // The item is enabled by hand: the test menu has no validation of its own.
        bar.setAutoenablesItems(false);
        // SAFETY: record: takes a single sender and returns void.
        let item = unsafe {
            bar.addItemWithTitle_action_keyEquivalent(
                &NSString::from_str("Key"),
                Some(sel!(record:)),
                &NSString::from_str("k"),
            )
        };
        item.setKeyEquivalentModifierMask(Keys::Command);
        item.setEnabled(true);
        // SAFETY: The retained target implements record: with the AppKit action signature.
        unsafe { item.setTarget(Some(&target)) };
        // The view of the panel asks the menu of the application, so the test menu must be it.
        let previous = app.mainMenu();
        app.setMainMenu(Some(&bar));

        let parent = unsafe { &*(win.ns_view() as *const NSView) };
        let holder = crate::panel_view::holder(parent);
        let child = KeyView::alloc(mtm).set_ivars(());
        // SAFETY: NSView's initializer only reads the frame; the ivars are set before it.
        let child: Retained<KeyView> =
            unsafe { msg_send![super(child), initWithFrame: parent.bounds()] };
        holder.addSubview(&child);
        let window = parent.window().expect("A window without NSWindow");
        let focused = window.makeFirstResponder(Some(&child));
        assert!(focused, "The view of the panel took no focus");
        let first = window.firstResponder().expect("No first responder");
        // The page of the panel left Cmd+K: the key goes up the responder chain into the menu.
        first.keyDown(&key(Keys::Command, "k", 40, &window));
        assert_eq!(target.ivars().get(), 1, "The key must reach the menu once");
        // A key that the menu does not take goes nowhere, exactly as in the main window.
        target.ivars().set(0);
        first.keyDown(&key(Keys::Command, "j", 38, &window));
        assert_eq!(target.ivars().get(), 0, "An unknown key reached the menu");
        // A letter without Cmd is not a key equivalent of the menu either.
        first.keyDown(&key(Keys::empty(), "k", 40, &window));
        assert_eq!(target.ivars().get(), 0, "A plain letter reached the menu");
        // A plain view in place of the one of a panel does not pass the key: exactly how the
        // window of a panel held its WebView before.
        target.ivars().set(0);
        let plain = NSView::initWithFrame(NSView::alloc(mtm), parent.bounds());
        parent.addSubview(&plain);
        plain.addSubview(&child);
        first.keyDown(&key(Keys::Command, "k", 40, &window));
        assert_eq!(target.ivars().get(), 0, "A plain view passed the key");

        plain.removeFromSuperview();
        holder.removeFromSuperview();
        window.makeFirstResponder(None);
        app.setMainMenu(previous.as_deref());
    }
}

#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
fn main() {
    use objc2::{sel, MainThreadMarker};
    use objc2_app_kit::{NSApplication, NSEventModifierFlags as Keys};

    use std::time::{Duration, Instant};
    use tao::{
        event::Event,
        event_loop::{ControlFlow, EventLoopBuilder},
        platform::run_return::EventLoopExtRunReturn,
        window::WindowBuilder,
    };

    // The IDE sends its own event and closes the window in the event loop: the menu only asks.
    enum Quit {
        Quit,
    }

    let mut events = EventLoopBuilder::<Quit>::with_user_event().build();
    let app = NSApplication::sharedApplication(MainThreadMarker::new().unwrap());
    let proxy = events.create_proxy();
    let menu = menu::install(move || {
        let _ = proxy.send_event(Quit::Quit);
    });
    for english in [false, true, false] {
        menu::language(if english { "en" } else { "ru" });
        menu.translate();
        let bar = app.mainMenu().unwrap();
        assert_eq!(bar.itemAtIndex(0).unwrap().title().to_string(), "Better Tools IDE");
        let section = |index| bar.itemAtIndex(index).unwrap().submenu().unwrap();
        let application = section(0);
        let edit = section(1);
        let window = section(2);
        assert_eq!(edit.title().to_string(), if english { "Edit" } else { "Правка" });
        assert_eq!(window.title().to_string(), if english { "Window" } else { "Окно" });
        assert_eq!(app.windowsMenu().unwrap(), window);
        let services = application.itemAtIndex(2).unwrap();
        assert_eq!(services.title().to_string(), if english { "Services" } else { "Службы" });
        assert_eq!(services.submenu().unwrap(), app.servicesMenu().unwrap());
        let cmd = Keys::Command;
        for (group, ru, en, key, modifiers, action) in [
            (&application, "О программе Better Tools IDE", "About Better Tools IDE", "", cmd, sel!(orderFrontStandardAboutPanel:)),
            (&application, "Скрыть Better Tools IDE", "Hide Better Tools IDE", "h", cmd, sel!(hide:)),
            (&application, "Скрыть остальные", "Hide Others", "h", cmd | Keys::Option, sel!(hideOtherApplications:)),
            (&application, "Показать все", "Show All", "", cmd, sel!(unhideAllApplications:)),
            (&application, "Завершить Better Tools IDE", "Quit Better Tools IDE", "q", cmd, sel!(quitApplication:)),
            // Monaco keeps its own undo stack: the menu must not take Cmd+Z and Shift+Cmd+Z.
            (&edit, "Отменить", "Undo", "", cmd, sel!(undo:)),
            (&edit, "Повторить", "Redo", "", cmd, sel!(redo:)),
            (&edit, "Вырезать", "Cut", "x", cmd, sel!(cut:)),
            (&edit, "Копировать", "Copy", "c", cmd, sel!(copy:)),
            (&edit, "Вставить", "Paste", "v", cmd, sel!(paste:)),
            (&edit, "Выделить всё", "Select All", "a", cmd, sel!(selectAll:)),
            (&window, "Свернуть", "Minimize", "m", cmd, sel!(performMiniaturize:)),
            (&window, "Развернуть", "Zoom", "", cmd, sel!(performZoom:)),
            // Cmd+W closes a tab of the page.
            (&window, "Закрыть окно", "Close Window", "", cmd, sel!(performClose:)),
            (&window, "Все окна на передний план", "Bring All to Front", "", cmd, sel!(arrangeInFront:)),
        ] {
            let title = if english { en } else { ru };
            let item = (0..group.numberOfItems()).filter_map(|i| group.itemAtIndex(i))
                .find(|item| item.title().to_string() == title).expect(title);
            assert_eq!(item.action(), Some(action), "{title}");
            assert_eq!(item.keyEquivalent().to_string(), key, "{title}");
            if !key.is_empty() {
                assert_eq!(item.keyEquivalentModifierMask(), modifiers, "{title}");
            }
        }
        // Cmd+S, Cmd+W, Cmd+P, Cmd+Z and Shift+Cmd+Z reach the page as keys, not as menu items.
        for group in [&application, &edit, &window] {
            for index in 0..group.numberOfItems() {
                let item = group.itemAtIndex(index).unwrap();
                let key = item.keyEquivalent().to_string();
                assert!(!["s", "w", "p", "z"].contains(&key.as_str()), "{}", item.title().to_string());
            }
        }
    }

    // Exercise AppKit validation and dispatch with a real tao window and its event loop.
    let win = WindowBuilder::new().with_title("IDE").build(&events).unwrap();
    // The view of a detached panel passes the keys of its page to the same menu.
    panel_keys::check(&app, &win);
    let application = app.mainMenu().unwrap().itemAtIndex(0).unwrap().submenu().unwrap();
    let quit = || {
        application.update();
        let index = (0..application.numberOfItems())
            .find(|&i| application.itemAtIndex(i).unwrap().keyEquivalent().to_string() == "q")
            .unwrap();
        let item = application.itemAtIndex(index).unwrap();
        assert!(item.isEnabled() && item.target().is_some());
        application.performActionForItemAtIndex(index);
    };

    #[derive(Debug, PartialEq, Clone, Copy)]
    enum Step { Start, Asked, Done }
    let mut step = Step::Start;
    let deadline = Instant::now() + Duration::from_secs(20);
    events.run_return(|event, _, flow| {
        *flow = ControlFlow::WaitUntil(Instant::now() + Duration::from_millis(25));
        match event {
            Event::MainEventsCleared => {
                assert!(Instant::now() < deadline, "Timed out at {step:?}");
                if step == Step::Start && win.is_focused() {
                    quit();
                    step = Step::Asked;
                }
            }
            // The menu asks the window to close: the process goes on until the page answers.
            Event::UserEvent(Quit::Quit) => {
                assert_eq!(step, Step::Asked);
                step = Step::Done;
                *flow = ControlFlow::Exit;
            }
            _ => {}
        }
    });
    assert_eq!(step, Step::Done);
}
