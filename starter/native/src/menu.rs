//! AppKit routes untargeted edit commands to the first responder in the web view.
use objc2::{rc::Retained, runtime::Sel, sel, MainThreadMarker};
use objc2_app_kit::{NSApplication, NSEventModifierFlags as Keys, NSMenu, NSMenuItem};
use objc2_foundation::NSString;

const NAME: &str = "Better Tools Starter";
type Label = fn() -> String;

pub struct Menu {
    labels: Vec<(Retained<NSMenuItem>, Label)>,
}

impl Menu {
    // AppKit keeps the registered Services menu. Translate in place, including
    // the submenu titles, so system-managed entries survive a language change.
    pub fn translate(&self) {
        for (item, label) in &self.labels {
            let title = NSString::from_str(&label());
            item.setTitle(&title);
            if let Some(menu) = item.submenu() {
                menu.setTitle(&title);
            }
        }
    }

    fn submenu(&mut self, mtm: MainThreadMarker, parent: &NSMenu, label: Label) -> Retained<NSMenu> {
        let menu = NSMenu::new(mtm);
        let item = NSMenuItem::new(mtm);
        item.setSubmenu(Some(&menu));
        parent.addItem(&item);
        self.labels.push((item, label));
        menu
    }

    fn command(&mut self, menu: &NSMenu, label: Label, action: Sel, key: &str) -> Retained<NSMenuItem> {
        // All selectors below are standard AppKit actions taking a single sender.
        let item = unsafe {
            menu.addItemWithTitle_action_keyEquivalent(
                &NSString::from_str(&label()),
                Some(action),
                &NSString::from_str(key),
            )
        };
        self.labels.push((item.clone(), label));
        item
    }
}

pub fn install() -> Menu {
    let mtm = MainThreadMarker::new().expect("AppKit requires the main thread");
    let app = NSApplication::sharedApplication(mtm);
    let bar = NSMenu::new(mtm);
    let mut menu = Menu { labels: Vec::new() };
    let application = menu.submenu(mtm, &bar, || NAME.into());
    menu.command(&application, || tr!("О программе {name}", { name: NAME }), sel!(orderFrontStandardAboutPanel:), "");
    application.addItem(&NSMenuItem::separatorItem(mtm));
    let services = menu.submenu(mtm, &application, || tr!("Службы").into());
    application.addItem(&NSMenuItem::separatorItem(mtm));
    menu.command(&application, || tr!("Скрыть {name}", { name: NAME }), sel!(hide:), "h");
    menu.command(&application, || tr!("Скрыть остальные").into(), sel!(hideOtherApplications:), "h")
        .setKeyEquivalentModifierMask(Keys::Command | Keys::Option);
    menu.command(&application, || tr!("Показать все").into(), sel!(unhideAllApplications:), "");
    application.addItem(&NSMenuItem::separatorItem(mtm));
    // Both shortcuts go through tao's CloseRequested and its busy check.
    // Calling terminate: directly would interrupt an update.
    menu.command(&application, || tr!("Завершить {name}", { name: NAME }), sel!(performClose:), "q");

    let edit = menu.submenu(mtm, &bar, || tr!("Правка").into());
    menu.command(&edit, || tr!("Отменить", {}, "undo").into(), sel!(undo:), "z");
    menu.command(&edit, || tr!("Повторить", {}, "redo").into(), sel!(redo:), "z")
        .setKeyEquivalentModifierMask(Keys::Command | Keys::Shift);
    edit.addItem(&NSMenuItem::separatorItem(mtm));
    menu.command(&edit, || tr!("Вырезать").into(), sel!(cut:), "x");
    menu.command(&edit, || tr!("Копировать").into(), sel!(copy:), "c");
    menu.command(&edit, || tr!("Вставить").into(), sel!(paste:), "v");
    menu.command(&edit, || tr!("Выделить всё").into(), sel!(selectAll:), "a");

    let window = menu.submenu(mtm, &bar, || tr!("Окно").into());
    menu.command(&window, || tr!("Свернуть").into(), sel!(performMiniaturize:), "m");
    menu.command(&window, || tr!("Развернуть").into(), sel!(performZoom:), "");
    menu.command(&window, || tr!("Закрыть окно").into(), sel!(performClose:), "w");
    window.addItem(&NSMenuItem::separatorItem(mtm));
    menu.command(&window, || tr!("Все окна на передний план").into(), sel!(arrangeInFront:), "");
    menu.translate();
    app.setMainMenu(Some(&bar));
    app.setServicesMenu(Some(&services));
    app.setWindowsMenu(Some(&window));
    menu
}
