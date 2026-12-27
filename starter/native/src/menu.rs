//! AppKit routes untargeted edit commands to the first responder in the web view.
use objc2::{rc::Retained, runtime::Sel, sel, MainThreadMarker};
use objc2_app_kit::{NSApplication, NSEventModifierFlags as Keys, NSMenu, NSMenuItem};
use objc2_foundation::NSString;

fn submenu(mtm: MainThreadMarker, parent: &NSMenu, title: &str) -> Retained<NSMenu> {
    let menu = NSMenu::new(mtm);
    let item = NSMenuItem::new(mtm);
    let title = NSString::from_str(title);
    menu.setTitle(&title);
    item.setTitle(&title);
    item.setSubmenu(Some(&menu));
    parent.addItem(&item);
    menu
}

fn command(menu: &NSMenu, title: &str, action: Sel, key: &str) -> Retained<NSMenuItem> {
    // All selectors below are standard AppKit actions taking a single sender.
    unsafe {
        menu.addItemWithTitle_action_keyEquivalent(
            &NSString::from_str(title),
            Some(action),
            &NSString::from_str(key),
        )
    }
}

pub fn install() {
    let mtm = MainThreadMarker::new().expect("AppKit requires the main thread");
    let app = NSApplication::sharedApplication(mtm);
    let bar = NSMenu::new(mtm);
    let name = "Better Tools Starter";
    let application = submenu(mtm, &bar, name);
    command(&application, &tr!("О программе {name}", { name: name }), sel!(orderFrontStandardAboutPanel:), "");
    application.addItem(&NSMenuItem::separatorItem(mtm));
    let services = submenu(mtm, &application, tr!("Службы"));
    application.addItem(&NSMenuItem::separatorItem(mtm));
    command(&application, &tr!("Скрыть {name}", { name: name }), sel!(hide:), "h");
    command(&application, tr!("Скрыть остальные"), sel!(hideOtherApplications:), "h")
        .setKeyEquivalentModifierMask(Keys::Command | Keys::Option);
    command(&application, tr!("Показать все"), sel!(unhideAllApplications:), "");
    application.addItem(&NSMenuItem::separatorItem(mtm));
    // The starter has one window. Both shortcuts go through tao's CloseRequested
    // and its busy check. Calling terminate: directly would interrupt an update.
    command(&application, &tr!("Завершить {name}", { name: name }), sel!(performClose:), "q");

    let edit = submenu(mtm, &bar, tr!("Правка"));
    command(&edit, tr!("Отменить", {}, "undo"), sel!(undo:), "z");
    command(&edit, tr!("Повторить", {}, "redo"), sel!(redo:), "z")
        .setKeyEquivalentModifierMask(Keys::Command | Keys::Shift);
    edit.addItem(&NSMenuItem::separatorItem(mtm));
    command(&edit, tr!("Вырезать"), sel!(cut:), "x");
    command(&edit, tr!("Копировать"), sel!(copy:), "c");
    command(&edit, tr!("Вставить"), sel!(paste:), "v");
    command(&edit, tr!("Выделить всё"), sel!(selectAll:), "a");

    let window = submenu(mtm, &bar, tr!("Окно"));
    command(&window, tr!("Свернуть"), sel!(performMiniaturize:), "m");
    command(&window, tr!("Развернуть"), sel!(performZoom:), "");
    command(&window, tr!("Закрыть окно"), sel!(performClose:), "w");
    window.addItem(&NSMenuItem::separatorItem(mtm));
    command(&window, tr!("Все окна на передний план"), sel!(arrangeInFront:), "");
    // Detach the old dynamic menus before replacing the bar on a language change.
    app.setServicesMenu(None);
    app.setWindowsMenu(None);
    app.setMainMenu(Some(&bar));
    app.setServicesMenu(Some(&services));
    app.setWindowsMenu(Some(&window));
}
