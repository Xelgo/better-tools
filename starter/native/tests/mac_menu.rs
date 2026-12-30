// AppKit can only install the real application menu on the main thread.
#[cfg(target_os = "macos")]
#[macro_use]
#[path = "../src/words.rs"]
mod words;
#[cfg(target_os = "macos")]
#[path = "../src/ui.rs"]
#[allow(dead_code)]
mod ui;
#[cfg(target_os = "macos")]
#[path = "../src/menu.rs"]
mod menu;

#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
fn main() {
    use objc2::{sel, MainThreadMarker};
    use objc2_app_kit::{NSApplication, NSEventModifierFlags as Keys};
    use std::sync::atomic::Ordering::Relaxed;

    use std::time::{Duration, Instant};
    use tao::{
        event::Event,
        event_loop::{ControlFlow, EventLoopBuilder},
        platform::run_return::EventLoopExtRunReturn,
        window::WindowBuilder,
    };

    let mut events = EventLoopBuilder::<ui::Ui>::with_user_event().build();
    let app = NSApplication::sharedApplication(MainThreadMarker::new().unwrap());
    let menu = menu::install(events.create_proxy());
    for english in [false, true, false] {
        words::ENGLISH.store(english, Relaxed);
        menu.translate();
        let bar = app.mainMenu().unwrap();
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
            (&application, "О программе Better Tools Starter", "About Better Tools Starter", "", cmd, sel!(orderFrontStandardAboutPanel:)),
            (&application, "Скрыть Better Tools Starter", "Hide Better Tools Starter", "h", cmd, sel!(hide:)),
            (&application, "Скрыть остальные", "Hide Others", "h", cmd | Keys::Option, sel!(hideOtherApplications:)),
            (&application, "Показать все", "Show All", "", cmd, sel!(unhideAllApplications:)),
            (&application, "Завершить Better Tools Starter", "Quit Better Tools Starter", "q", cmd, sel!(quitApplication:)),
            (&edit, "Отменить", "Undo", "z", cmd, sel!(undo:)),
            (&edit, "Повторить", "Redo", "z", cmd | Keys::Shift, sel!(redo:)),
            (&edit, "Вырезать", "Cut", "x", cmd, sel!(cut:)),
            (&edit, "Копировать", "Copy", "c", cmd, sel!(copy:)),
            (&edit, "Вставить", "Paste", "v", cmd, sel!(paste:)),
            (&edit, "Выделить всё", "Select All", "a", cmd, sel!(selectAll:)),
            (&window, "Свернуть", "Minimize", "m", cmd, sel!(performMiniaturize:)),
            (&window, "Развернуть", "Zoom", "", cmd, sel!(performZoom:)),
            (&window, "Закрыть окно", "Close Window", "w", cmd, sel!(performClose:)),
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
    }

    // Exercise AppKit validation and dispatch with a real tao window and its event loop.
    let win = WindowBuilder::new().with_title("Starter").build(&events).unwrap();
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

    #[derive(Debug, PartialEq)]
    enum Step { Start, Minimized, IdleQuit, BusyQuit, Restored, About, AboutQuit, Done }
    let mut step = Step::Start;
    let deadline = Instant::now() + Duration::from_secs(20);
    events.run_return(|event, _, flow| {
        *flow = ControlFlow::WaitUntil(Instant::now() + Duration::from_millis(25));
        match event {
            Event::MainEventsCleared => {
                assert!(Instant::now() < deadline, "Timed out at {step:?}");
                match step {
                    Step::Start if win.is_focused() => {
                        win.set_minimized(true);
                        step = Step::Minimized;
                    }
                    Step::Minimized if win.is_minimized() && app.keyWindow().is_none() => {
                        quit();
                        step = Step::IdleQuit;
                    }
                    Step::Restored if !win.is_minimized() && win.is_focused() => {
                        app.orderFrontStandardAboutPanel(None);
                        step = Step::About;
                    }
                    Step::About if !win.is_focused() && app.keyWindow().is_some() => {
                        quit();
                        step = Step::AboutQuit;
                    }
                    _ => {}
                }
            }
            Event::UserEvent(ui::Ui::Quit) => match step {
                Step::IdleQuit => {
                    // Observe the idle decision without exiting yet. Try again while busy.
                    assert_eq!(ui::request_close(&win, false), ControlFlow::Exit);
                    assert!(win.is_minimized());
                    quit();
                    step = Step::BusyQuit;
                }
                Step::BusyQuit => {
                    assert!(win.is_minimized());
                    assert_eq!(ui::request_close(&win, true), ControlFlow::Wait);
                    step = Step::Restored;
                }
                Step::AboutQuit => {
                    assert!(!win.is_focused() && app.keyWindow().unwrap().isVisible());
                    *flow = ui::request_close(&win, false);
                    assert_eq!(*flow, ControlFlow::Exit);
                    step = Step::Done;
                }
                _ => panic!("Unexpected Quit at {step:?}"),
            },
            _ => {}
        }
    });
    assert_eq!(step, Step::Done);
}
