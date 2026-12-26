//! The starter and workspace never share a language setting.
use crate::apps::{read, write};
use anyhow::{ensure, Result};
use serde_json::{json, Value};
use std::{
    fs,
    path::Path,
    sync::{atomic::{AtomicBool, Ordering::Relaxed}, LazyLock},
};

const FILE: &str = "starter-language.json";
static ENGLISH: AtomicBool = AtomicBool::new(false);
static WORDS: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../locale/en.json")).unwrap());

macro_rules! tr {
    ($text:literal) => { crate::language::lookup($text, $text) };
    ($text:literal, {}, $meaning:literal) => {
        crate::language::lookup($text, concat!($text, "\x04", $meaning))
    };
    ($text:literal, { $($key:ident: $value:expr),+ } $(, $meaning:literal)?) => {
        crate::language::fill(crate::language::lookup($text, concat!($text $(, "\x04", $meaning)?)),
                              &[$((stringify!($key), ($value).to_string())),+])
    };
}

pub fn lookup<'a>(text: &'a str, key: &str) -> &'a str {
    if ENGLISH.load(Relaxed) {
        WORDS[key].as_str().unwrap_or(text)
    } else {
        text
    }
}

// Insert values once. A path, for example, can contain braces of its own.
pub fn fill(text: &str, values: &[(&str, String)]) -> String {
    let mut parts = text.split('{');
    let mut output = parts.next().unwrap().to_owned();
    for part in parts {
        let (key, rest) = part.split_once('}').unwrap();
        output.push_str(&values.iter().find(|(name, _)| *name == key).unwrap().1);
        output.push_str(rest);
    }
    output
}

// The IDE also creates this directory. Check for the starter before it opens its lock.
pub fn prepare(home: &Path) -> Result<()> {
    let file = home.join(FILE);
    if !file.try_exists()? {
        let existing = [crate::WINDOW, "launcher.json", "starter-theme.json", "applications.json"]
            .iter().any(|name| home.join(name).is_file());
        let choice = if existing { "ru" } else { "system" };
        write(&file, &json!({"language": choice}))?;
    }
    Ok(())
}

pub fn load(home: &Path) -> &'static str {
    let data = fs::read(home.join(FILE)).ok().and_then(|bytes| read(&bytes));
    match data.as_ref().and_then(|v| v["language"].as_str()) {
        Some("ru") => "ru",
        Some("en") => "en",
        _ => "system",
    }
}

fn russian(locale: &str) -> bool {
    locale.split(['-', '_', '.']).next().unwrap_or("").eq_ignore_ascii_case("ru")
}

#[cfg(any(windows, target_os = "linux", test))]
fn prefers_russian(languages: impl IntoIterator<Item = impl AsRef<str>>) -> bool {
    languages.into_iter().next().is_some_and(|name| russian(name.as_ref()))
}

#[cfg(target_os = "linux")]
fn system_russian() -> bool {
    prefers_russian(gtk::glib::language_names())
}

#[cfg(windows)]
fn system_russian() -> bool {
    use windows::System::UserProfile::GlobalizationPreferences;
    // Same list as Electron's app.getPreferredSystemLanguages(), even on an English desktop.
    GlobalizationPreferences::Languages().is_ok_and(|names| {
        prefers_russian(names.into_iter().map(|name| name.to_string_lossy()))
    })
}

#[cfg(target_os = "macos")]
fn system_russian() -> bool {
    use std::ffi::c_void;
    type Ref = *const c_void;
    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        fn CFLocaleCopyPreferredLanguages() -> Ref;
        fn CFArrayGetCount(array: Ref) -> isize;
        fn CFArrayGetValueAtIndex(array: Ref, index: isize) -> Ref;
        fn CFStringGetCString(text: Ref, buffer: *mut u8, size: isize, encoding: u32) -> u8;
        fn CFRelease(value: Ref);
    }
    // Copy returns an owned array. Its first string stays borrowed until release.
    unsafe {
        let list = CFLocaleCopyPreferredLanguages();
        if list.is_null() {
            return false;
        }
        let mut bytes = [0; 128];
        let ok = CFArrayGetCount(list) > 0 && CFStringGetCString(
            CFArrayGetValueAtIndex(list, 0), bytes.as_mut_ptr(), 128, 0x08000100,
        ) != 0;
        CFRelease(list);
        ok && russian(String::from_utf8_lossy(&bytes).trim_end_matches('\0'))
    }
}

pub fn init(home: Option<&Path>) {
    let choice = home.map_or("system", load);
    let english = choice == "en" || choice == "system" && !system_russian();
    ENGLISH.store(english, Relaxed);
}

pub fn save(home: &Path, choice: &str) -> Result<()> {
    ensure!(matches!(choice, "system" | "ru" | "en"), tr!("Выберите язык интерфейса"));
    write(&home.join(FILE), &json!({"language": choice}))?;
    init(Some(home));
    Ok(())
}

fn escape(value: &str) -> String {
    value.replace('&', "&amp;").replace('<', "&lt;").replace('"', "&quot;")
}

// Only the built-in template, before the webview sees it. Values and IDs stay intact.
pub fn page(home: &Path, html: String) -> String {
    let choice = load(home);
    let lang = if ENGLISH.load(Relaxed) { "en" } else { "ru" };
    let html = html.replace("lang=\"ru\"", &format!("lang=\"{lang}\" data-language=\"{choice}\""));
    if lang == "ru" {
        return html;
    }
    let mut result = String::with_capacity(html.len());
    for part in html.split_inclusive('>') {
        let Some((raw, tag)) = part.split_once('<') else {
            result.push_str(part);
            continue;
        };
        let key = raw.trim();
        if let Some(value) = WORDS[key].as_str() {
            result.push_str(&raw.replace(key, &escape(value)));
        } else {
            result.push_str(raw);
        }
        result.push('<');
        let mut fields = tag.split('"');
        let mut name = fields.next().unwrap();
        result.push_str(name);
        while let Some(value) = fields.next() {
            result.push('"');
            if ["title=", "aria-label=", "placeholder=", "alt="].iter().any(|attr| name.ends_with(attr)) {
                result.push_str(&escape(lookup(value, value)));
            } else {
                result.push_str(value);
            }
            result.push('"');
            name = fields.next().unwrap_or("");
            result.push_str(name);
        }
    }
    let words = WORDS.to_string().replace('<', "\\u003c");
    result.replace("</head>", &format!("<script id=\"translations\" type=\"application/json\">{words}</script></head>"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_first_preferred_language_counts() {
        assert!(prefers_russian(["ru-RU", "en-US"]));
        assert!(prefers_russian(["RU", "en-US"]));
        assert!(!prefers_russian(["en-US", "ru-RU"]));
        assert!(!prefers_russian(["de", "ru"]));
        assert!(!prefers_russian(std::iter::empty::<&str>()));
    }

    #[test]
    fn locale_and_values() {
        for (code, ru) in [("ru-RU", true), ("ru-KZ", true), ("ru_RU.UTF-8", true),
                           ("en-US", false), ("de-DE", false), ("rus", false)] {
            assert_eq!(russian(code), ru);
        }
        assert_eq!(tr!("Нет перевода", {}, "test"), "Нет перевода");
        assert_eq!(tr!("Текст {value}", { value: "{path}" }, "test"), "Текст {path}");
        assert_eq!(fill("{a} {b}", &[("a", "{b}".into()), ("b", "42".into())]), "{b} 42");
    }

    #[test]
    fn first_launch_and_upgrade() {
        for marker in [crate::WINDOW, "launcher.json", "starter-theme.json", "applications.json"] {
            let dir = tempfile::tempdir().unwrap();
            let home = dir.path();
            fs::write(home.join(marker), "").unwrap();
            prepare(home).unwrap();
            assert_eq!(load(home), "ru");
            write(&home.join(FILE), &json!({"language":"system"})).unwrap();
            prepare(home).unwrap();
            assert_eq!(load(home), "system");
        }
    }

    #[test]
    fn new_profile_and_broken_file() {
        let dir = tempfile::tempdir().unwrap();
        prepare(dir.path()).unwrap();
        fs::write(dir.path().join(crate::WINDOW), "").unwrap();
        prepare(dir.path()).unwrap();
        assert_eq!(load(dir.path()), "system");
        for name in ["ru", "en", "system", "other"] {
            write(&dir.path().join(FILE), &json!({"language":name})).unwrap();
            prepare(dir.path()).unwrap();
            assert_eq!(load(dir.path()), if name == "other" { "system" } else { name });
        }
        fs::write(dir.path().join(FILE), "{").unwrap();
        prepare(dir.path()).unwrap();
        assert_eq!(load(dir.path()), "system");
        assert_eq!(fs::read_to_string(dir.path().join(FILE)).unwrap(), "{");
    }
}
