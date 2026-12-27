// AppKit can only install the real application menu on the main thread.
#[cfg(target_os = "macos")]
#[macro_use]
#[path = "../src/words.rs"]
mod words;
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

    let app = NSApplication::sharedApplication(MainThreadMarker::new().unwrap());
    let menu = menu::install();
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
            (&application, "Завершить Better Tools Starter", "Quit Better Tools Starter", "q", cmd, sel!(performClose:)),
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
}
