// AppKit can only install the real application menu on the main thread.
#[cfg(target_os = "macos")]
#[path = "../src/bin/desktop/menu.rs"]
mod menu;

#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
fn main() {
    use objc2::{sel, MainThreadMarker};
    use objc2_app_kit::{NSApplication, NSEventModifierFlags as Keys};

    use std::cell::Cell;
    use std::rc::Rc;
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
    let quits = Rc::new(Cell::new(0));
    let counter = Rc::clone(&quits);
    let menu = menu::install(move || {
        counter.set(counter.get() + 1);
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

    // The page of a detached panel hands a letter to the shell: the shell runs the item of the
    // main menu with this letter and Command alone. The page keeps other keys for itself.
    for letter in ["", "k", "s", "w", "z", "y", "A", "c c"] {
        assert!(!menu::key(letter), "{letter}");
    }
    assert_eq!(quits.get(), 0);

    // Exercise AppKit validation and dispatch with a real tao window and its event loop.
    let win = WindowBuilder::new().with_title("IDE").build(&events).unwrap();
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

    // Quit goes the way of its own item, which asks the page: the shell does not end the process.
    assert_eq!(quits.get(), 1);
    assert!(menu::key("q"));
    assert_eq!(quits.get(), 2);
}
