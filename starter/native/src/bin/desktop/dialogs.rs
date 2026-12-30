//! Dialogs are only reached through a verified main-frame request.
use super::reader::{hidden, port};
use anyhow::{ensure, Context, Result};
use serde_json::{json, Value};
use std::{
    fs::{self, OpenOptions},
    io::{Read, Write},
    net::{Ipv4Addr, TcpStream},
    path::{Path, PathBuf},
    time::Duration,
};
use tao::window::Window;

#[derive(Clone, Copy, Debug, PartialEq)]
enum Mode { Folder, Open, Save }

#[cfg(not(target_os = "linux"))]
fn choose(win: &Window, mode: Mode, suggested: &Path, extensions: &[&str]) -> Option<PathBuf> {
    let mut dialog = rfd::FileDialog::new().set_parent(win);
    if let Some(folder) = directory(mode, suggested) {
        dialog = dialog.set_directory(folder);
    }
    if !extensions.is_empty() {
        dialog = dialog.add_filter(extensions.join(", "), extensions);
    }
    match mode {
        Mode::Folder => dialog.pick_folder(),
        Mode::Open => dialog.pick_file(),
        Mode::Save => {
            if let Some(name) = suggested.file_name() {
                dialog = dialog.set_file_name(name.to_string_lossy());
            }
            dialog.save_file()
        }
    }
}

#[cfg(target_os = "linux")]
fn choose(win: &Window, mode: Mode, suggested: &Path, extensions: &[&str]) -> Option<PathBuf> {
    use gtk::prelude::*;
    use tao::platform::unix::WindowExtUnix;
    let action = match mode {
        Mode::Folder => gtk::FileChooserAction::SelectFolder,
        Mode::Open => gtk::FileChooserAction::Open,
        Mode::Save => gtk::FileChooserAction::Save,
    };
    let dialog = gtk::FileChooserNative::new(
        Some("Better Tools"), Some(win.gtk_window()), action, None, None,
    );
    if let Some(folder) = directory(mode, suggested).or_else(dirs::home_dir) {
        dialog.set_current_folder(folder);
    }
    if mode == Mode::Save {
        dialog.set_do_overwrite_confirmation(true);
        if let Some(name) = suggested.file_name() {
            dialog.set_current_name(&name.to_string_lossy());
        }
    }
    if !extensions.is_empty() {
        let filter = gtk::FileFilter::new();
        for ext in extensions {
            filter.add_pattern(&format!("*.{ext}"));
            filter.add_pattern(&format!("*.{}", ext.to_uppercase()));
        }
        dialog.add_filter(filter);
    }
    if dialog.run() == gtk::ResponseType::Accept { dialog.filename() } else { None }
}

fn directory(mode: Mode, name: &Path) -> Option<PathBuf> {
    let text = name.to_string_lossy();
    if !name.is_absolute() || text.starts_with("//") || text.starts_with(r"\\") {
        return None;
    }
    if mode == Mode::Folder { Some(name.to_owned()) } else { name.parent().map(Path::to_owned) }
}

fn filter(mode: &Value) -> Result<(Mode, &'static [&'static str])> {
    Ok(match mode.as_str() {
        Some("processor") => (Mode::Open, &["xml", "epf", "erf"]),
        Some("restore") => (Mode::Open, &["dt"]),
        Some("backup") => (Mode::Save, &["dt"]),
        Some("cf") => (Mode::Save, &["cf"]),
        Some("cfe") => (Mode::Save, &["cfe"]),
        _ => anyhow::bail!("Неизвестный режим выбора пути"),
    })
}

pub fn folder(win: &Window, initial: &Path) -> Option<PathBuf> {
    choose(win, Mode::Folder, initial, &[])
}

struct ClosePrompt {
    warning: &'static str,
    cancel: &'static str,
    discard: &'static str,
}

impl ClosePrompt {
    fn new(language: &str, timeout: bool, reload: bool) -> Self {
        if language == "en" {
            Self {
                warning: if timeout {
                    "The IDE is not responding. Unsaved changes may be lost."
                } else {
                    "You have unsaved changes. They will be lost."
                },
                cancel: "Cancel",
                discard: if reload { "Reload without saving" } else { "Close without saving" },
            }
        } else {
            Self {
                warning: if timeout {
                    "IDE не отвечает. Несохранённые изменения могут быть потеряны."
                } else {
                    "Несохранённые изменения будут потеряны."
                },
                cancel: "Отмена",
                discard: if reload { "Перезагрузить без сохранения" } else { "Закрыть без сохранения" },
            }
        }
    }

    #[cfg(not(target_os = "linux"))]
    fn buttons(&self) -> rfd::MessageButtons {
        // The first button is the default. On Windows common-controls-v6
        // keeps the second custom button distinct from Escape and Alt+F4.
        rfd::MessageButtons::OkCancelCustom(self.cancel.into(), self.discard.into())
    }

    #[cfg(not(target_os = "linux"))]
    fn show(&self, win: &Window) -> bool {
        use rfd::{MessageDialog, MessageLevel};
        let answer = MessageDialog::new().set_title("Better Tools IDE").set_parent(win)
            .set_level(MessageLevel::Warning).set_description(self.warning)
            .set_buttons(self.buttons()).show();
        self.discards(answer)
    }

    #[cfg(not(target_os = "linux"))]
    fn discards(&self, answer: rfd::MessageDialogResult) -> bool {
        matches!(answer, rfd::MessageDialogResult::Custom(label) if label == self.discard)
    }

    #[cfg(target_os = "linux")]
    fn show(&self, win: &Window) -> bool {
        use gtk::prelude::*;
        use gtk::ResponseType;
        use tao::platform::unix::WindowExtUnix;
        let dialog = gtk::MessageDialog::new(
            Some(win.gtk_window()), gtk::DialogFlags::MODAL,
            gtk::MessageType::Warning, gtk::ButtonsType::None, self.warning,
        );
        let cancel = dialog.add_button(self.cancel, ResponseType::Cancel);
        dialog.add_button(self.discard, ResponseType::Accept);
        dialog.set_default_response(ResponseType::Cancel);
        cancel.grab_focus();
        let answer = dialog.run();
        dialog.hide();
        answer == ResponseType::Accept
    }
}

pub fn confirm_close(win: &Window, language: &str, timeout: bool, reload: bool) -> bool {
    ClosePrompt::new(language, timeout, reload).show(win)
}

#[cfg(not(target_os = "linux"))]
pub fn confirm(win: &Window, text: &str) -> bool {
    use rfd::{MessageButtons, MessageDialog, MessageDialogResult, MessageLevel};
    MessageDialog::new().set_title("Better Tools").set_parent(win)
        .set_level(MessageLevel::Warning).set_buttons(MessageButtons::YesNo)
        .set_description(text).show() == MessageDialogResult::Yes
}

#[cfg(target_os = "linux")]
pub fn confirm(win: &Window, text: &str) -> bool {
    use gtk::prelude::*;
    use tao::platform::unix::WindowExtUnix;
    let dialog = gtk::MessageDialog::new(
        Some(win.gtk_window()), gtk::DialogFlags::MODAL,
        gtk::MessageType::Warning, gtk::ButtonsType::YesNo, text,
    );
    dialog.set_default_response(gtk::ResponseType::No);
    let answer = dialog.run();
    dialog.hide();
    answer == gtk::ResponseType::Yes
}

pub fn error(text: &str) {
    #[cfg(not(target_os = "linux"))]
    rfd::MessageDialog::new().set_title("Better Tools IDE")
        .set_level(rfd::MessageLevel::Error).set_description(text).show();
    #[cfg(target_os = "linux")]
    {
        use gtk::prelude::*;
        if gtk::init().is_ok() {
            let dialog = gtk::MessageDialog::new(
                None::<&gtk::Window>, gtk::DialogFlags::MODAL,
                gtk::MessageType::Error, gtk::ButtonsType::Close, text,
            );
            dialog.run();
            dialog.hide();
        }
    }
}

// The page writes its own copies into these targets of the clipboard: the mime names the target
// of the page, macOS names the same copy by a type of its own.
const CLIPBOARD_TYPES: [(&str, &str); 3] = [
    ("web application/x-bettertools-form-items", "com.bettertools.form-items"),
    ("web application/x-bettertools-members", "com.bettertools.members"),
    ("web application/x-bettertools-objects", "com.bettertools.objects"),
];
// The same limit as in clipboardData.js.
#[cfg(any(target_os = "linux", target_os = "macos", test))]
const CLIPBOARD_LIMIT: usize = 32 * 1024 * 1024;

// The page shows its own text for a refused read, so a reason is a short name and not a text.
#[cfg(any(target_os = "linux", target_os = "macos", test))]
const CLIPBOARD_TOO_LARGE: &str = "too-large";

// Only the targets of the web files are readable: the page cannot name anything else.
fn clipboard_type(arg: &Value) -> Result<&'static str> {
    let name = arg.as_str().unwrap_or_default();
    CLIPBOARD_TYPES.iter().map(|(mime, _)| *mime).find(|mime| *mime == name)
        .context("unknown-type")
}

// A pasteboard type of macOS is a UTI: the mime of the page has a space and a slash and is not
// one, so every copy has a name of reverse-DNS form that macOS accepts everywhere.
#[cfg(any(target_os = "macos", test))]
fn clipboard_mac_type(mime: &str) -> Result<&'static str> {
    CLIPBOARD_TYPES.iter().find(|(name, _)| *name == mime).map(|(_, mac)| *mac)
        .context("unknown-type")
}

// The page parses the text as JSON: a broken encoding or a huge text is refused here, before the
// text goes into the page.
#[cfg(any(target_os = "linux", target_os = "macos", test))]
fn clipboard_text(data: &[u8]) -> Result<Value> {
    ensure!(data.len() <= CLIPBOARD_LIMIT, CLIPBOARD_TOO_LARGE);
    let text = std::str::from_utf8(data).context("not-text")?;
    Ok(json!(text))
}

// The selection that the page and the shell share on Linux.
#[cfg(target_os = "linux")]
fn selection() -> gtk::Clipboard {
    gtk::Clipboard::get(&gtk::gdk::Atom::intern("CLIPBOARD"))
}

// WebKitGTK shows the page only text/plain, so the shell reads the selection itself. The wait is
// a nested main loop, as in the dialogs above; the owner may be this process or another window.
#[cfg(target_os = "linux")]
fn read_clipboard(mime: &'static str) -> Result<Value> {
    let clipboard = selection();
    let Some(data) = clipboard.wait_for_contents(&gtk::gdk::Atom::intern(mime)) else {
        return Ok(Value::Null);
    };
    // The size is known before the whole answer is copied.
    ensure!(data.length() <= CLIPBOARD_LIMIT as i32, CLIPBOARD_TOO_LARGE);
    let data = data.data();
    // An owner may answer with no bytes: that is the same as having no such target.
    if data.is_empty() { return Ok(Value::Null); }
    clipboard_text(&data)
}

// The page of WebKit shows only text/plain here too: the shell reads the general pasteboard, so a
// copy made in another window of the IDE is visible as well.
#[cfg(target_os = "macos")]
fn read_clipboard(mime: &'static str) -> Result<Value> {
    let mac = clipboard_mac_type(mime)?;
    read_pasteboard(&objc2_app_kit::NSPasteboard::generalPasteboard(), mac)
}

// The text of one target of a pasteboard or null when the owner has none. The test calls this
// with a pasteboard of its own: the general one belongs to the user.
#[cfg(target_os = "macos")]
fn read_pasteboard(pasteboard: &objc2_app_kit::NSPasteboard, mac: &str) -> Result<Value> {
    use objc2_foundation::NSString;
    let Some(data) = pasteboard.dataForType(&NSString::from_str(mac)) else {
        return Ok(Value::Null);
    };
    // The size is known before the bytes are copied.
    ensure!(data.length() <= CLIPBOARD_LIMIT, CLIPBOARD_TOO_LARGE);
    let data = data.to_vec();
    // An owner may answer with no bytes: that is the same as having no such target.
    if data.is_empty() { return Ok(Value::Null); }
    clipboard_text(&data)
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn read_clipboard(_mime: &'static str) -> Result<Value> {
    anyhow::bail!("unsupported")
}

// The copy of the page: the target of the page and both texts of the copy.
#[cfg(any(target_os = "linux", target_os = "macos", test))]
#[derive(Debug)]
struct ClipboardCopy {
    mime: &'static str,
    plain: String,
    data: String,
}

// Both texts are checked before the clipboard is touched: a refused copy keeps the previous one.
#[cfg(any(target_os = "linux", target_os = "macos", test))]
fn clipboard_copy(arg: &Value) -> Result<ClipboardCopy> {
    let mime = clipboard_type(&arg["mime"])?;
    let plain = arg["text"].as_str().context("not-text")?;
    let data = arg["data"].as_str().context("not-text")?;
    ensure!(plain.len() <= CLIPBOARD_LIMIT && data.len() <= CLIPBOARD_LIMIT, CLIPBOARD_TOO_LARGE);
    Ok(ClipboardCopy { mime, plain: plain.to_owned(), data: data.to_owned() })
}

// WebKit forgets the gesture of the user after the answer of the server, so a write from the page
// is refused there. The shell clears the general pasteboard and writes the plain text and the
// target of the page as one copy, and the page hears of it only after both are written.
#[cfg(target_os = "macos")]
fn write_clipboard(arg: &Value) -> Result<Value> {
    let copy = clipboard_copy(arg)?;
    write_pasteboard(&objc2_app_kit::NSPasteboard::generalPasteboard(), &copy)?;
    Ok(json!({}))
}

#[cfg(target_os = "macos")]
fn write_pasteboard(pasteboard: &objc2_app_kit::NSPasteboard, copy: &ClipboardCopy) -> Result<()> {
    use objc2_app_kit::NSPasteboardTypeString;
    use objc2_foundation::NSString;
    let mac = clipboard_mac_type(copy.mime)?;
    pasteboard.clearContents();
    let plain = NSString::from_str(&copy.plain);
    let data = NSString::from_str(&copy.data);
    let mac = NSString::from_str(mac);
    // SAFETY: AppKit defines this constant for the whole life of the process.
    let text = unsafe { NSPasteboardTypeString };
    ensure!(pasteboard.setString_forType(&plain, text), "not-written");
    ensure!(pasteboard.setString_forType(&data, &mac), "not-written");
    Ok(())
}

// The text targets that gtk::Clipboard::set_text offers, without COMPOUND_TEXT: its text is not
// UTF-8 and the shell cannot convert the copy to it. The mime of the page goes first, as info 0.
#[cfg(any(target_os = "linux", test))]
const CLIPBOARD_TEXT_TARGETS: [&str; 3] = ["UTF8_STRING", "TEXT", "STRING"];

// The target name and the bytes of one entry of the selection: info 0 is the copy of the page,
// the others are the plain text of the copy under the usual names.
#[cfg(any(target_os = "linux", test))]
fn clipboard_target(copy: &ClipboardCopy, info: u32) -> Option<(&'static str, &[u8])> {
    if info == 0 {
        return Some((copy.mime, copy.data.as_bytes()));
    }
    CLIPBOARD_TEXT_TARGETS.get(info as usize - 1)
        .map(|name| (*name, copy.plain.as_bytes()))
}

// WebKitGTK writes a copy only while the gesture of the user is fresh, and the answer of the
// server comes later: the shell owns the selection itself, as macOS owns the pasteboard. Both
// texts are served by this process, so the copy goes away with the window that made it.
#[cfg(target_os = "linux")]
fn write_clipboard(arg: &Value) -> Result<Value> {
    write_selection(clipboard_copy(arg)?)?;
    Ok(json!({}))
}

#[cfg(target_os = "linux")]
fn write_selection(copy: ClipboardCopy) -> Result<()> {
    use gtk::gdk::{Atom, TargetEntry, TargetFlags};
    let mut targets = vec![TargetEntry::new(copy.mime, TargetFlags::empty(), 0)];
    for (index, name) in CLIPBOARD_TEXT_TARGETS.iter().enumerate() {
        targets.push(TargetEntry::new(name, TargetFlags::empty(), index as u32 + 1));
    }
    // The owner keeps both texts until another copy takes the selection: the page reads them back.
    let written = selection().set_with_data(&targets, move |_clipboard, content, info| {
        if let Some((name, text)) = clipboard_target(&copy, info) {
            content.set(&Atom::intern(name), text);
        }
    }, |_clipboard| {});
    ensure!(written, "not-written");
    Ok(())
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn write_clipboard(_arg: &Value) -> Result<Value> {
    anyhow::bail!("unsupported")
}

fn check_settings(name: &str, text: &str) -> Result<()> {
    ensure!(text.len() <= 65536, "Слишком большой файл настроек.");
    let settings: Value = serde_json::from_str(text)?;
    ensure!(settings["version"] == 1 && matches!((name, settings["format"].as_str()),
        ("better-tools-settings.json", Some("better-tools-ide-settings"))
        | ("better-tools-bsl.json", Some("better-tools-bsl"))), "Неверный формат настроек.");
    Ok(())
}

fn export_settings(win: &Window, name: &str, text: &str) -> Result<Value> {
    check_settings(name, text)?;
    let Some(target) = choose(win, Mode::Save, Path::new(name), &["json"]) else {
        return Ok(json!({"canceled":true}));
    };
    write_settings(target, text, |target| confirm(win, &format!("Заменить файл {}?", target.display())))
}

fn write_settings(mut target: PathBuf, text: &str, replace: impl FnOnce(&Path) -> bool) -> Result<Value> {
    if target.extension().is_none() { target.set_extension("json"); }
    let mut file = match fs::File::create_new(&target) {
        Ok(file) => file,
        Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => {
            if !replace(&target) {
                return Ok(json!({"canceled":true}));
            }
            OpenOptions::new().write(true).truncate(true).open(target)?
        }
        Err(err) => return Err(err.into()),
    };
    file.write_all(text.as_bytes())?;
    Ok(json!({}))
}

// The page can supply an event ID only. Ask the workspace server for its verified output path.
fn reveal(url: &str, id: u64) -> Result<()> {
    ensure!(id > 0, "Недопустимый идентификатор");
    let port = port(url).context("Адрес IDE")?;
    let timeout = Duration::from_secs(3);
    let mut socket = TcpStream::connect_timeout(&(Ipv4Addr::LOCALHOST, port).into(), timeout)?;
    socket.set_read_timeout(Some(timeout))?;
    write!(socket, "GET /api/events/output?id={id} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n")?;
    let mut response = String::new();
    socket.take(131072).read_to_string(&mut response)?;
    let (head, body) = response.split_once("\r\n\r\n").context("Ответ IDE")?;
    ensure!(head.split_whitespace().nth(1) == Some("200"), "Нет файла сборки.");
    let result: Value = serde_json::from_str(body)?;
    let path = Path::new(result["outputPath"].as_str().context("Нет файла сборки")?);
    ensure!(path.is_absolute() && path.exists(), "Нет файла сборки.");
    #[cfg(windows)]
    hidden(&PathBuf::from(std::env::var_os("WINDIR").context("Windows")?).join("explorer.exe"))
        .arg("/select,").arg(path).spawn()?;
    #[cfg(target_os = "macos")]
    hidden(Path::new("/usr/bin/open")).arg("-R").arg(path).spawn()?;
    #[cfg(target_os = "linux")]
    hidden(Path::new("xdg-open")).arg(path.parent().context("Нет папки")?).spawn()?;
    Ok(())
}

pub fn execute(win: &Window, url: &str, action: &str, arg: &Value) -> Result<Value> {
    if action == "reveal" {
        return Ok(json!(reveal(url, arg["id"].as_u64().unwrap_or_default()).is_ok()));
    }
    if action == "clipboard" {
        return read_clipboard(clipboard_type(&arg["mime"])?);
    }
    if action == "clipboardWrite" {
        return write_clipboard(arg);
    }
    let name = arg["name"].as_str().context("Нет имени файла")?;
    ensure!(name.len() <= 32767 && !name.contains(['\0', '\r', '\n']), "Неверный путь");
    if action == "settings" {
        return export_settings(win, name, arg["text"].as_str().context("Нет настроек")?);
    }
    let name = Path::new(name);
    if action == "folder" {
        return Ok(json!(folder(win, name).unwrap_or_default()));
    }
    ensure!(action == "file", "Неизвестная команда");
    let (mode, extensions) = filter(&arg["mode"])?;
    let Some(mut selected) = choose(win, mode, name, extensions) else { return Ok(json!("")) };
    if mode == Mode::Save && selected.extension().is_none() {
        selected.set_extension(extensions[0]);
        if selected.exists() && !confirm(win, &format!("Заменить файл {}?", selected.display())) {
            return Ok(json!(""));
        }
    }
    Ok(json!(selected))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn close_prompt_requires_an_explicit_discard_even_after_a_timeout() {
        for (language, cancel, close, reload) in [
            ("ru", "Отмена", "Закрыть без сохранения", "Перезагрузить без сохранения"),
            ("en", "Cancel", "Close without saving", "Reload without saving"),
        ] {
            for (is_reload, discard) in [(false, close), (true, reload)] {
                let normal = ClosePrompt::new(language, false, is_reload);
                let timeout = ClosePrompt::new(language, true, is_reload);
                assert_ne!(normal.warning, timeout.warning);
                for prompt in [normal, timeout] {
                    assert_eq!((prompt.cancel, prompt.discard), (cancel, discard));
                    #[cfg(not(target_os = "linux"))]
                    {
                        use rfd::MessageDialogResult::*;
                        assert!(matches!(prompt.buttons(),
                            rfd::MessageButtons::OkCancelCustom(first, second)
                            if first == cancel && second == discard));
                        for answer in [Cancel, Ok, Yes, No, Custom(cancel.into())] {
                            assert!(!prompt.discards(answer));
                        }
                        assert!(prompt.discards(Custom(discard.into())));
                    }
                }
            }
        }
    }

    #[test]
    fn restricted_file_types_and_suggestions() {
        let (mode, ext) = filter(&json!("processor")).unwrap();
        assert_eq!(mode, Mode::Open);
        assert_eq!(ext, ["xml", "epf", "erf"]);
        for (name, expected, suffix) in [
            ("restore", Mode::Open, "dt"),
            ("backup", Mode::Save, "dt"),
            ("cf", Mode::Save, "cf"),
            ("cfe", Mode::Save, "cfe"),
        ] {
            let (mode, ext) = filter(&json!(name)).unwrap();
            assert_eq!(mode, expected);
            assert_eq!(ext, [suffix]);
        }
        assert!(filter(&Value::Null).is_err());
        assert!(filter(&json!("other")).is_err());
        for name in ["//server/share", r"\\server\share", "relative"] {
            assert!(directory(Mode::Folder, Path::new(name)).is_none());
        }
        let root = tempfile::tempdir().unwrap();
        let plain = dunce::canonicalize(root.path()).unwrap();
        assert_eq!(directory(Mode::Save, &plain.join("Копия")), Some(plain));
    }

    #[test]
    fn only_the_targets_of_the_web_files_are_readable() {
        for (mime, mac) in CLIPBOARD_TYPES {
            assert_eq!(clipboard_type(&json!(mime)).unwrap(), mime);
            assert_eq!(clipboard_mac_type(mime).unwrap(), mac);
        }
        for name in ["text/plain", "web application/x-bettertools", "web application/x-bettertools-members ",
                     "Web application/x-bettertools-members", ""] {
            assert!(clipboard_type(&json!(name)).is_err());
            assert!(clipboard_mac_type(name).is_err());
        }
        for arg in [Value::Null, json!(1), json!(["web application/x-bettertools-members"])] {
            assert!(clipboard_type(&arg).is_err());
        }
        let items = r#"{"paste":"<items/>","kinds":["InputField"]}"#;
        assert_eq!(clipboard_text(items.as_bytes()).unwrap(), json!(items));
        assert!(clipboard_text(b"\xff\xfe").is_err());
        assert!(clipboard_text(&vec![b' '; CLIPBOARD_LIMIT + 1]).is_err());
        assert!(clipboard_text(&vec![b' '; CLIPBOARD_LIMIT]).is_ok());
    }

    #[test]
    fn a_copy_names_one_type_of_macos_and_is_checked_before_the_write() {
        // A pasteboard type of macOS is a UTI of reverse-DNS form: letters, digits, dots and
        // hyphens. The mime of the page has a space and a slash and is not a type at all.
        for (_, mac) in CLIPBOARD_TYPES {
            assert!(mac.starts_with("com.bettertools."));
            assert!(mac.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-'));
        }
        let mime = "web application/x-bettertools-members";
        let plain = "Марка — Строка (25)";
        let data = r#"[{"kind":"Attribute","paste":"<x/>"}]"#;
        let arg = json!({"mime":mime,"text":plain,"data":data});
        let copy = clipboard_copy(&arg).unwrap();
        assert_eq!((clipboard_mac_type(copy.mime).unwrap(), copy.plain.as_str(), copy.data.as_str()),
            ("com.bettertools.members", plain, data));
        // A refusal of the shell is a short name: the page shows its own text for it.
        for (arg, reason) in [
            (json!({"mime":"text/plain","text":plain,"data":data}), "unknown-type"),
            (json!({"mime":mime,"data":data}), "not-text"),
            (json!({"mime":mime,"text":plain}), "not-text"),
            (json!({"mime":mime,"text":1,"data":data}), "not-text"),
            (json!({"mime":mime,"text":" ".repeat(CLIPBOARD_LIMIT + 1),"data":data}), "too-large"),
            (json!({"mime":mime,"text":plain,"data":" ".repeat(CLIPBOARD_LIMIT + 1)}), "too-large"),
        ] {
            assert_eq!(clipboard_copy(&arg).unwrap_err().to_string(), reason);
        }
        // The plain text is limited as the data is, and both fit under the limit.
        let limit = " ".repeat(CLIPBOARD_LIMIT);
        assert!(clipboard_copy(&json!({"mime":mime,"text":limit,"data":limit})).is_ok());
    }

    #[test]
    fn a_copy_on_linux_serves_the_page_target_and_the_text_targets() {
        let mime = "web application/x-bettertools-form-items";
        let plain = "Состав\n\tТекущее";
        let data = r#"{"paste":"<x/>","kinds":["InputField"]}"#;
        let copy = clipboard_copy(&json!({"mime":mime,"text":plain,"data":data})).unwrap();
        // The page reads exactly the mime of its copy back.
        assert_eq!(clipboard_target(&copy, 0), Some((mime, data.as_bytes())));
        // The text targets of the selection carry the plain text of the same copy.
        assert_eq!(CLIPBOARD_TEXT_TARGETS, ["UTF8_STRING", "TEXT", "STRING"]);
        for (index, name) in CLIPBOARD_TEXT_TARGETS.iter().enumerate() {
            assert_eq!(clipboard_target(&copy, index as u32 + 1), Some((*name, plain.as_bytes())));
        }
        // Nothing else is served: the selection offers exactly these entries.
        assert_eq!(clipboard_target(&copy, 4), None);
        assert_eq!(clipboard_target(&copy, u32::MAX), None);
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn a_copy_round_trips_through_a_pasteboard_of_its_own() {
        use objc2_app_kit::NSPasteboard;
        // The general pasteboard belongs to the user: the test writes to a pasteboard of its own.
        let pasteboard = NSPasteboard::pasteboardWithUniqueName();
        let plain = "Справочник Склады";
        let data = r#"{"paste":"<x/>","kinds":["InputField"]}"#;
        let arg = json!({"mime":"web application/x-bettertools-objects","text":plain,"data":data});
        write_pasteboard(&pasteboard, &clipboard_copy(&arg).unwrap()).unwrap();
        assert_eq!(read_pasteboard(&pasteboard, "com.bettertools.objects").unwrap(), json!(data));
        assert_eq!(read_pasteboard(&pasteboard, "public.utf8-plain-text").unwrap(), json!(plain));
        // The target of another copy is an empty clipboard, not a refusal.
        assert_eq!(read_pasteboard(&pasteboard, "com.bettertools.members").unwrap(), Value::Null);
        // A copy over the limit keeps the previous one: nothing is written before both are checked.
        let huge = json!({"mime":"web application/x-bettertools-objects","text":plain,
                          "data":" ".repeat(CLIPBOARD_LIMIT + 1)});
        assert!(clipboard_copy(&huge).is_err());
        assert_eq!(read_pasteboard(&pasteboard, "com.bettertools.objects").unwrap(), json!(data));
    }

    #[test]
    fn settings_are_validated_before_the_dialog_and_confirmed_after_adding_the_extension() {
        let settings = r#"{"version":1,"format":"better-tools-ide-settings"}"#;
        assert!(check_settings("better-tools-settings.json", settings).is_ok());
        assert!(check_settings("better-tools-bsl.json", settings).is_err());
        assert!(check_settings("other.json", settings).is_err());
        assert!(check_settings("better-tools-settings.json", &" ".repeat(65537)).is_err());
        let root = tempfile::tempdir().unwrap();
        let file = root.path().join("Моя копия");
        let path = file.with_extension("json");
        fs::write(&path, "old").unwrap();
        let result = write_settings(file.clone(), settings, |target| {
            assert_eq!(target, path);
            false
        }).unwrap();
        assert_eq!(result["canceled"], true);
        assert_eq!(fs::read_to_string(&path).unwrap(), "old");
        write_settings(file, settings, |_| true).unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(), settings);
    }
}
