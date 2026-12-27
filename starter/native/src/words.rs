//! Shared by the starter window, its native menu and commands.
use serde_json::Value;
use std::sync::{atomic::{AtomicBool, Ordering::Relaxed}, LazyLock};

pub(crate) static ENGLISH: AtomicBool = AtomicBool::new(false);
pub(crate) static WORDS: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../locale/en.json")).unwrap());

macro_rules! tr {
    ($text:literal) => { $crate::words::lookup($text, $text) };
    ($text:literal, {}, $meaning:literal) => {
        $crate::words::lookup($text, concat!($text, "\x04", $meaning))
    };
    ($text:literal, { $($key:ident: $value:expr),+ } $(, $meaning:literal)?) => {
        $crate::words::fill($crate::words::lookup($text, concat!($text $(, "\x04", $meaning)?)),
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
