//! The theme that the user has chosen for the window. `None` follows the system.
use crate::apps::{read, write};
use anyhow::{bail, Result};
use serde_json::json;
use std::{fs, path::Path};
use tao::window::Theme;

/// A separate file: older starters do not know it and never write it.
const FILE: &str = "starter-theme.json";
const SYSTEM: &str = "(prefers-color-scheme: dark)";

pub fn name(theme: Option<Theme>) -> &'static str {
    match theme {
        None => "system",
        Some(Theme::Dark) => "dark",
        Some(_) => "light",
    }
}

/// A missing or broken file and an unknown value also mean the system.
pub fn load(home: &Path) -> Option<Theme> {
    match read(&fs::read(home.join(FILE)).ok()?)?["theme"].as_str()? {
        "light" => Some(Theme::Light),
        "dark" => Some(Theme::Dark),
        _ => None,
    }
}

pub fn save(home: &Path, value: &str) -> Result<Option<Theme>> {
    let theme = match value {
        "system" => None,
        "light" => Some(Theme::Light),
        "dark" => Some(Theme::Dark),
        _ => bail!(tr!("Неизвестная тема.")),
    };
    write(&home.join(FILE), &json!({"theme":value}))?;
    Ok(theme)
}

/// The page has the right colours before its scripts run.
pub fn page(theme: Option<Theme>) -> String {
    let media = match theme {
        None => SYSTEM,
        Some(Theme::Dark) => "all",
        Some(_) => "not all",
    };
    include_str!("../../index.html").replace(SYSTEM, media)
}

/// `--bg` of style.css and dark.css.
pub fn background(theme: Theme) -> (u8, u8, u8, u8) {
    match theme {
        Theme::Dark => (0x19, 0x1c, 0x22, 255),
        _ => (255, 255, 255, 255),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn choice_is_kept() {
        let home = tempfile::tempdir().unwrap();
        let home = home.path();
        assert_eq!(load(home), None);
        for value in ["dark", "light", "system"] {
            let saved = save(home, value).unwrap();
            assert_eq!((name(saved), load(home)), (value, saved));
        }
        save(home, "dark").unwrap();
        assert!(save(home, "blue").is_err());
        assert_eq!(load(home), Some(Theme::Dark));
    }

    #[test]
    fn broken_choice_follows_the_system() {
        let home = tempfile::tempdir().unwrap();
        let file = home.path().join(FILE);
        for text in [
            "",
            "{",
            "[]",
            "null",
            r#"{"theme":1}"#,
            r#"{"theme":"blue"}"#,
        ] {
            fs::write(&file, text).unwrap();
            assert_eq!(load(home.path()), None, "{text}");
        }
        let home = tempfile::tempdir().unwrap();
        fs::create_dir(home.path().join(FILE)).unwrap();
        assert_eq!(load(home.path()), None);
    }

    #[test]
    fn page_starts_in_the_chosen_theme() {
        for (theme, media) in [
            (None, SYSTEM),
            (Some(Theme::Dark), "all"),
            (Some(Theme::Light), "not all"),
        ] {
            let link = format!(r#"href="dark.css" media="{media}">"#);
            assert_eq!(page(theme).matches(&link).count(), 1, "{media}");
        }
    }
}
