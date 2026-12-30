//! The menu of the IDE window. WebKit runs Cmd+C, Cmd+V and Cmd+X only for menu items.
//!
//! The page draws its own menu bar and keeps the keys of the editor: Cmd+S, Cmd+W, Cmd+P
//! and Cmd+Z with Shift+Cmd+Z stay with Monaco, so the menu has no key equivalent for them.
#[path = "../../mac_menu.rs"]
mod mac_menu;

pub use mac_menu::Menu;
use mac_menu::{Labels, Shortcuts, Spec};
use objc2::{sel, MainThreadMarker};
use objc2_app_kit::NSApplication;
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

/// The page cannot show window.alert in this web view: the standard panel names the program.
pub fn about() {
    let Some(mtm) = MainThreadMarker::new() else { return };
    NSApplication::sharedApplication(mtm).orderFrontStandardAboutPanel(None);
}
