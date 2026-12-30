//! The macOS menu of both native windows.
//!
//! AppKit routes untargeted edit commands to the first responder in the web view, so the
//! page receives Cmd+C, Cmd+V and Cmd+X only through the items of this menu. The starter
//! and the IDE share the items and pass their own titles, shortcuts and quit action.
use objc2::{
    define_class, msg_send, rc::Retained, runtime::{AnyObject, Sel}, sel, DefinedClass,
    MainThreadMarker, MainThreadOnly,
};
use objc2_app_kit::{NSApplication, NSEventModifierFlags as Keys, NSMenu, NSMenuItem};
use objc2_foundation::{NSObject, NSString};

/// The title of one item. Asked again on every language change.
pub type Label = Box<dyn Fn() -> String>;

define_class!(
    // SAFETY: NSObject has no subclassing requirements. AppKit sends actions on the main thread.
    #[unsafe(super = NSObject)]
    #[thread_kind = MainThreadOnly]
    #[ivars = Box<dyn Fn()>]
    struct QuitTarget;

    impl QuitTarget {
        #[unsafe(method(quitApplication:))]
        fn quit(&self, _sender: &AnyObject) {
            (self.ivars())();
        }
    }
);

/// The shortcuts that the page may need for itself: Cmd+Z, Shift+Cmd+Z and Cmd+W.
#[derive(Clone, Copy)]
pub enum Shortcuts {
    /// The menu takes them, as any Mac application does.
    Menu,
    /// The menu has no key equivalent for them: Monaco keeps its own undo stack, Cmd+W closes a tab.
    Page,
}

/// Titles of the items.
pub struct Labels {
    pub application: Label,
    pub about: Label,
    pub services: Label,
    pub hide: Label,
    pub hide_others: Label,
    pub show_all: Label,
    pub quit: Label,
    pub edit: Label,
    pub undo: Label,
    pub redo: Label,
    pub cut: Label,
    pub copy: Label,
    pub paste: Label,
    pub select_all: Label,
    pub window: Label,
    pub minimize: Label,
    pub zoom: Label,
    pub close: Label,
    pub front: Label,
}

pub struct Spec {
    pub labels: Labels,
    pub shortcuts: Shortcuts,
    /// Runs on the main thread when the user chooses Quit. It must not end the process by itself.
    pub quit: Box<dyn Fn()>,
}

pub struct Menu {
    // NSMenuItem holds a weak reference to its target.
    quit_target: Retained<QuitTarget>,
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

    fn command(&mut self, menu: &NSMenu, label: Label, action: Sel, key: &str, keys: Keys) -> Retained<NSMenuItem> {
        // All selectors below take a single sender and return void.
        let item = unsafe {
            menu.addItemWithTitle_action_keyEquivalent(
                &NSString::from_str(&label()),
                Some(action),
                &NSString::from_str(key),
            )
        };
        if !key.is_empty() {
            item.setKeyEquivalentModifierMask(keys);
        }
        self.labels.push((item.clone(), label));
        item
    }
}

pub fn install(spec: Spec) -> Menu {
    let mtm = MainThreadMarker::new().expect("AppKit requires the main thread");
    let app = NSApplication::sharedApplication(mtm);
    let bar = NSMenu::new(mtm);
    let target = QuitTarget::alloc(mtm).set_ivars(spec.quit);
    // SAFETY: Initialize the NSObject superclass after setting the Rust ivars.
    let quit_target = unsafe { msg_send![super(target), init] };
    let mut menu = Menu { quit_target, labels: Vec::new() };
    let labels = spec.labels;
    let command = Keys::Command;
    let application = menu.submenu(mtm, &bar, labels.application);
    menu.command(&application, labels.about, sel!(orderFrontStandardAboutPanel:), "", command);
    application.addItem(&NSMenuItem::separatorItem(mtm));
    let services = menu.submenu(mtm, &application, labels.services);
    application.addItem(&NSMenuItem::separatorItem(mtm));
    menu.command(&application, labels.hide, sel!(hide:), "h", command);
    menu.command(&application, labels.hide_others, sel!(hideOtherApplications:), "h", command | Keys::Option);
    menu.command(&application, labels.show_all, sel!(unhideAllApplications:), "", command);
    application.addItem(&NSMenuItem::separatorItem(mtm));
    // Quit must work even without a key window or when About is in front.
    let quit = menu.command(&application, labels.quit, sel!(quitApplication:), "q", command);
    // SAFETY: The retained target implements quitApplication: with the AppKit action signature.
    unsafe { quit.setTarget(Some(&menu.quit_target)) };

    let (undo, redo, close) = match spec.shortcuts {
        Shortcuts::Menu => (("z", command), ("z", command | Keys::Shift), "w"),
        Shortcuts::Page => (("", command), ("", command), ""),
    };
    let edit = menu.submenu(mtm, &bar, labels.edit);
    menu.command(&edit, labels.undo, sel!(undo:), undo.0, undo.1);
    menu.command(&edit, labels.redo, sel!(redo:), redo.0, redo.1);
    edit.addItem(&NSMenuItem::separatorItem(mtm));
    menu.command(&edit, labels.cut, sel!(cut:), "x", command);
    menu.command(&edit, labels.copy, sel!(copy:), "c", command);
    menu.command(&edit, labels.paste, sel!(paste:), "v", command);
    menu.command(&edit, labels.select_all, sel!(selectAll:), "a", command);

    let window = menu.submenu(mtm, &bar, labels.window);
    menu.command(&window, labels.minimize, sel!(performMiniaturize:), "m", command);
    menu.command(&window, labels.zoom, sel!(performZoom:), "", command);
    menu.command(&window, labels.close, sel!(performClose:), close, command);
    window.addItem(&NSMenuItem::separatorItem(mtm));
    menu.command(&window, labels.front, sel!(arrangeInFront:), "", command);
    menu.translate();
    app.setMainMenu(Some(&bar));
    app.setServicesMenu(Some(&services));
    app.setWindowsMenu(Some(&window));
    menu
}
