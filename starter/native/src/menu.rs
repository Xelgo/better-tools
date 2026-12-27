//! AppKit routes untargeted edit commands to the first responder in the web view.
use crate::ui::Ui;
use objc2::{
    define_class, msg_send, rc::Retained, runtime::{AnyObject, Sel}, sel, DefinedClass,
    MainThreadMarker, MainThreadOnly,
};
use objc2_app_kit::{NSApplication, NSEventModifierFlags as Keys, NSMenu, NSMenuItem};
use objc2_foundation::{NSObject, NSString};
use tao::event_loop::EventLoopProxy;

const NAME: &str = "Better Tools Starter";
type Label = fn() -> String;

define_class!(
    // SAFETY: NSObject has no subclassing requirements. AppKit sends actions on the main thread.
    #[unsafe(super = NSObject)]
    #[thread_kind = MainThreadOnly]
    #[ivars = EventLoopProxy<Ui>]
    struct StarterQuitTarget;

    impl StarterQuitTarget {
        #[unsafe(method(quitStarter:))]
        fn quit(&self, _sender: &AnyObject) {
            let _ = self.ivars().send_event(Ui::Quit);
        }
    }
);

pub struct Menu {
    // NSMenuItem holds a weak reference to its target.
    quit_target: Retained<StarterQuitTarget>,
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
        // All selectors below take a single sender and return void.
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

pub fn install(proxy: EventLoopProxy<Ui>) -> Menu {
    let mtm = MainThreadMarker::new().expect("AppKit requires the main thread");
    let app = NSApplication::sharedApplication(mtm);
    let bar = NSMenu::new(mtm);
    let target = StarterQuitTarget::alloc(mtm).set_ivars(proxy);
    // SAFETY: Initialize the NSObject superclass after setting the Rust ivars.
    let quit_target = unsafe { msg_send![super(target), init] };
    let mut menu = Menu { quit_target, labels: Vec::new() };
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
    // Quit must work even without a key window or when About is in front.
    let quit = menu.command(&application, || tr!("Завершить {name}", { name: NAME }), sel!(quitStarter:), "q");
    // SAFETY: The retained target implements quitStarter: with the AppKit action signature.
    unsafe { quit.setTarget(Some(&menu.quit_target)) };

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
