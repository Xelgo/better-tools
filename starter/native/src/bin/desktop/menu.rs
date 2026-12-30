//! The menu of the IDE window. WebKit runs Cmd+C, Cmd+V and Cmd+X only for menu items.
//!
//! The page draws its own menu bar and keeps the keys of the editor: Cmd+S, Cmd+W, Cmd+P
//! and Cmd+Z with Shift+Cmd+Z stay with Monaco, so the menu has no key equivalent for them.
#[path = "../../mac_menu.rs"]
mod mac_menu;

pub use mac_menu::Menu;
use mac_menu::{Labels, Shortcuts, Spec};
use objc2::{sel, MainThreadMarker};
use objc2_app_kit::{NSApplication, NSEventModifierFlags};
use std::sync::atomic::{AtomicU8, Ordering::Relaxed};

const NAME: &str = "Better Tools IDE";
// The language of the page arrives after the menu is installed.
const UNKNOWN: u8 = 0;
const RUSSIAN: u8 = 1;
const ENGLISH: u8 = 2;
static LANGUAGE: AtomicU8 = AtomicU8::new(UNKNOWN);

fn english() -> bool {
    match LANGUAGE.load(Relaxed) {
        ENGLISH => true,
        RUSSIAN => false,
        // Until the page answers the menu follows the system, as the starter does.
        _ => !system_russian(),
    }
}

fn system_russian() -> bool {
    use objc2_foundation::NSLocale;
    NSLocale::preferredLanguages().firstObject().is_some_and(|name| {
        let lang = name.to_string().to_lowercase();
        lang.split(['-', '_', '.']).next() == Some("ru")
    })
}

fn text(ru: &'static str, en: &'static str) -> mac_menu::Label {
    Box::new(move || String::from(if english() { en } else { ru }))
}

/// `document.documentElement.lang` of the page: "ru" or "en".
pub fn language(lang: &str) {
    LANGUAGE.store(if lang.starts_with("en") { ENGLISH } else { RUSSIAN }, Relaxed);
}

pub fn install(quit: impl Fn() + 'static) -> Menu {
    mac_menu::install(Spec {
        labels: Labels {
            application: text(NAME, NAME),
            about: text("О программе Better Tools IDE", "About Better Tools IDE"),
            services: text("Службы", "Services"),
            hide: text("Скрыть Better Tools IDE", "Hide Better Tools IDE"),
            hide_others: text("Скрыть остальные", "Hide Others"),
            show_all: text("Показать все", "Show All"),
            quit: text("Завершить Better Tools IDE", "Quit Better Tools IDE"),
            edit: text("Правка", "Edit"),
            undo: text("Отменить", "Undo"),
            redo: text("Повторить", "Redo"),
            cut: text("Вырезать", "Cut"),
            copy: text("Копировать", "Copy"),
            paste: text("Вставить", "Paste"),
            select_all: text("Выделить всё", "Select All"),
            window: text("Окно", "Window"),
            minimize: text("Свернуть", "Minimize"),
            zoom: text("Развернуть", "Zoom"),
            close: text("Закрыть окно", "Close Window"),
            front: text("Все окна на передний план", "Bring All to Front"),
        },
        shortcuts: Shortcuts::Page,
        quit: Box::new(quit),
    })
}

/// WebKit shows its own "Paste" bubble for a clipboard read in the page. The native command
/// goes to the first responder, the web view, exactly as the menu item of "Правка" does.
pub fn paste() {
    let Some(mtm) = MainThreadMarker::new() else { return };
    let app = NSApplication::sharedApplication(mtm);
    // SAFETY: paste: is the standard AppKit editing action of the first responder.
    unsafe { app.sendAction_to_from(sel!(paste:), None, None) };
}

/// The letters of the menu that the page of a detached panel hands to the shell: the keys that
/// AppKit would give to the menu of the application, which the window of a panel has not.
pub const PANEL_KEYS: [&str; 7] = ["a", "c", "x", "v", "h", "m", "q"];

/// Runs the item of the main menu that has this letter with Command alone, as the menu itself
/// does when the user presses the key. The action goes to the first responder of the key window,
/// and Quit asks the page through its own item. Returns whether the item was found and run.
pub fn key(letter: &str) -> bool {
    let Some(mtm) = MainThreadMarker::new() else { return false };
    if !PANEL_KEYS.contains(&letter) { return false; }
    let app = NSApplication::sharedApplication(mtm);
    let Some(bar) = app.mainMenu() else { return false };
    for index in 0..bar.numberOfItems() {
        let Some(item) = bar.itemAtIndex(index) else { continue };
        let Some(menu) = item.submenu() else { continue };
        // AppKit validates the items of a menu before it looks for a key equivalent.
        menu.update();
        for at in 0..menu.numberOfItems() {
            let Some(command) = menu.itemAtIndex(at) else { continue };
            if command.keyEquivalent().to_string() != letter { continue; }
            if command.keyEquivalentModifierMask() != NSEventModifierFlags::Command { continue; }
            // performActionForItemAtIndex: sends the action without asking whether the item is
            // enabled, unlike a key equivalent of the menu bar: a disabled item does nothing.
            if !command.isEnabled() { return false; }
            menu.performActionForItemAtIndex(at);
            return true;
        }
    }
    false
}

/// The page cannot show window.alert in this web view: the standard panel names the program.
pub fn about() {
    let Some(mtm) = MainThreadMarker::new() else { return };
    NSApplication::sharedApplication(mtm).orderFrontStandardAboutPanel(None);
}
