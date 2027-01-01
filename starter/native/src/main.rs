#![cfg_attr(windows, windows_subsystem = "windows")]
#[macro_use]
mod words;
mod language;
#[cfg(target_os = "macos")]
mod mac_path;
#[cfg(target_os = "macos")]
mod menu;
mod analyzer;
mod app;
mod apps;
mod areas;
mod catalog;
mod curl;
mod download;
mod github;
mod ibcmd;
#[cfg(any(windows, target_os = "linux"))]
mod icon;
mod package;
mod proxy;
mod python;
mod setup;
mod theme;
mod ui;
#[cfg(windows)]
mod winhttp;
use anyhow::{bail, Context, Result};
use serde_json::{json, Value};
use std::{
    borrow::Cow,
    env,
    ffi::OsString,
    fs, io,
    path::{Path, PathBuf},
    process::{exit, Command},
    sync::{
        atomic::{AtomicUsize, Ordering::SeqCst},
        mpsc,
    },
    thread,
    time::{Duration, Instant},
};
use tao::{
    dpi::LogicalSize,
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoopBuilder, EventLoopProxy},
    window::{Theme, Window, WindowBuilder},
};
use ui::Ui;
use wry::{http::Response, WebContext, WebView, WebViewBuilder};

fn main() {
    #[cfg(target_os = "macos")]
    python::extend_path();
    let mut args = env::args_os().skip(1);
    if args.next().is_some_and(|a| a == "--cli") {
        match cli(args.collect()) {
            Ok(result) => println!("{result}"),
            Err(e) => {
                eprintln!("{e:#}");
                exit(1);
            }
        }
        return;
    }
    #[cfg(windows)]
    python::extend_path();
    if let Err(e) = run() {
        #[cfg(not(windows))]
        eprintln!("{e:#}");
        show_error(&format!("{e:#}"));
        exit(1);
    }
}

#[cfg(not(target_os = "linux"))]
fn show_error(text: &str) {
    rfd::MessageDialog::new()
        .set_title("Better Tools Starter")
        .set_level(rfd::MessageLevel::Error)
        .set_description(text)
        .show();
}

#[cfg(target_os = "linux")]
fn show_error(text: &str) {
    use gtk::prelude::*;
    // Without a screen the text stays in the terminal.
    if gtk::init().is_ok() {
        let dialog = gtk::MessageDialog::new(
            None::<&gtk::Window>,
            gtk::DialogFlags::empty(),
            gtk::MessageType::Error,
            gtk::ButtonsType::Close,
            text,
        );
        dialog.set_title("Better Tools Starter");
        dialog.run();
    }
}

/// `None` means that the user has cancelled the choice.
#[cfg(not(target_os = "linux"))]
fn pick_folder(win: &Window, title: &str) -> Option<PathBuf> {
    rfd::FileDialog::new()
        .set_parent(win)
        .set_title(title)
        .pick_folder()
}

#[cfg(target_os = "linux")]
fn pick_folder(win: &Window, title: &str) -> Option<PathBuf> {
    use gtk::prelude::*;
    use tao::platform::unix::WindowExtUnix;
    let dialog = gtk::FileChooserNative::new(
        Some(title),
        Some(win.gtk_window()),
        gtk::FileChooserAction::SelectFolder,
        Some(tr!("Выбрать")),
        Some(tr!("Отмена")),
    );
    // Otherwise the list of recent files comes first, usually an empty one.
    if let Some(home) = dirs::home_dir() {
        dialog.set_current_folder(home);
    }
    match dialog.run() {
        gtk::ResponseType::Accept => dialog.filename(),
        _ => None,
    }
}

const WINDOW: &str = "starter.lock";
const COMMAND: &str = "starter-cli.lock";

fn open_lock(home: &Path, name: &str) -> Result<fs::File> {
    let file = home.join(name);
    fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(&file)
        .with_context(|| tr!("Не удалось открыть \"{path}\"", { path: file.display() }))
}

fn try_lock(home: &Path, name: &str) -> Result<Option<fs::File>> {
    let file = open_lock(home, name)?;
    match file.try_lock() {
        Ok(()) => Ok(Some(file)),
        Err(fs::TryLockError::WouldBlock) => Ok(None),
        Err(fs::TryLockError::Error(e)) => Err(e.into()),
    }
}

/// `None` means that another window is open.
fn lock_window(home: &Path) -> Result<Option<fs::File>> {
    let lock = try_lock(home, WINDOW)?;
    if lock.is_none() {
        free_of_commands(home)?;
    }
    Ok(lock)
}

fn free_of_commands(home: &Path) -> Result<fs::File> {
    try_lock(home, COMMAND)?.context(
        tr!("Другая команда стартера сейчас меняет список версий IDE. Дождитесь её окончания и повторите."),
    )
}

/// A command holds both locks: the second one tells a window that it waits not for another window.
fn lock_command(home: &Path) -> Result<[fs::File; 2]> {
    let command = free_of_commands(home)?;
    let window = try_lock(home, WINDOW)?
        .context(tr!("Стартер уже открыт. Закройте его окно и повторите команду."))?;
    Ok([window, command])
}

/// `--cli <action> [--stdin]` runs a command without opening a window and prints JSON for tests.
/// `--progress` prints the events of the window. Then the form is one line, and any next line cancels the command.
fn cli(mut args: Vec<OsString>) -> Result<Value> {
    let mut form = Value::Null;
    let events = args.pop_if(|a| a == "--progress").is_some();
    if args.pop_if(|a| a == "--stdin").is_some() {
        form = if events {
            let mut line = String::new();
            io::stdin().read_line(&mut line)?;
            serde_json::from_str(&line)?
        } else {
            serde_json::from_reader(io::stdin())?
        };
    }
    if events {
        thread::spawn(|| {
            if io::stdin()
                .read_line(&mut String::new())
                .is_ok_and(|n| n > 0)
            {
                download::CANCELLED.store(true, SeqCst);
            }
        });
    }
    let report = |event: Value| {
        if events {
            println!("{event}");
        }
    };
    let session = form["session"].as_str().unwrap_or("");
    let home = profile()?.join("one-c");
    language::init(Some(&home));
    let args: Vec<_> = args.iter().map(|a| a.to_str().unwrap_or("")).collect();
    let changes = matches!(
        args.first(),
        Some(&("install" | "remove" | "directory" | "pythonInstall"))
    );
    let _locks = changes.then(|| lock_command(&home)).transpose()?;
    match args[..] {
        ["page"] => Ok(json!(language::page(&home, theme::page(theme::load(&home))))),
        ["list"] => apps::list(&home),
        ["directory", folder] => apps::directory(&home, Path::new(folder)),
        ["catalog", folder] => apps::catalog(apps::Source::new(&home, folder, session)?, &report),
        ["install", folder, kind, version, digest] => {
            let source = apps::Source::new(&home, folder, session)?;
            apps::install(&home, &source, &[kind, version, digest], &report)
        }
        ["remove", version] => apps::remove(&home, version),
        ["create", folder, ref options @ ..] => {
            areas::create(&home, Path::new(folder), &areas::Options::parse(options)?)
        }
        ["settings", folder, "--forget"] => {
            areas::forget(&home, &areas::key(&home, &areas::resolve(Path::new(folder))?)?)
        }
        ["settings", folder, ref options @ ..] => {
            areas::settings(&home, Path::new(folder), &areas::Options::parse(options)?)
        }
        ["config", folder] => app::App::new(home)?.config(Path::new(folder)),
        ["ibcmd-rs"] => Ok(ibcmd::status(&home)),
        ["ibcmd-rs", folder, "--install"] => {
            ibcmd::install(&home, Some(Path::new(folder)), session, &report)
        }
        ["analyzer"] => analyzer::status(&home, None),
        ["analyzer", "--install"] => analyzer::install(&home, None, session, &report),
        ["analyzer", folder] => analyzer::status(&home, Some(Path::new(folder))),
        ["analyzer", folder, "--install"] => {
            analyzer::install(&home, Some(Path::new(folder)), session, &report)
        }
        ["proxy"] => Ok(proxy::show(&home, session)),
        ["proxySave"] => proxy::save(&home, &form, session),
        ["proxyTest"] => proxy::test(&home, &form, session),
        ["python", folder] if folder.trim().is_empty() => bail!(tr!("Укажите папку IDE для проверки Python.")),
        ["python", folder] => Ok(python::status(&home, Path::new(folder))),
        ["pythonInstall", folder] => {
            setup::run(&home, session, Path::new(folder), &report)?;
            Ok(python::status(&home, Path::new(folder)))
        }
        ["launch", folder] => app::App::new(home)?.launch(Path::new(folder)),
        ["open", folder] => app::App::new(home)?.open(Path::new(folder)),
        _ => bail!(tr!("Неизвестная команда.")),
    }
}

fn profile_override(value: Option<OsString>) -> Option<PathBuf> {
    value.filter(|path| !path.is_empty()).map(PathBuf::from)
}

fn profile() -> Result<PathBuf> {
    language::init(None);
    let profile = profile_override(env::var_os("ZCODE_DATA_BASE_DIR"))
        .or_else(|| dirs::config_dir().map(|d| d.join("BetterTools")))
        .context(tr!("Нет каталога профиля"))?;
    let home = profile.join("one-c");
    fs::create_dir_all(&home).with_context(|| tr!("Не удалось создать папку \"{path}\"", { path: home.display() }))?;
    language::prepare(&home)?;
    Ok(dunce::canonicalize(profile)?)
}

/// The answer can take many seconds, so neither the window nor the next command waits for it.
fn show_python(home: PathBuf, folder: Result<PathBuf>, window: EventLoopProxy<Ui>) {
    static LAST: AtomicUsize = AtomicUsize::new(0);
    let number = LAST.fetch_add(1, SeqCst) + 1;
    thread::spawn(move || {
        let status = match folder {
            Ok(folder) => python::status(&home, &folder),
            Err(e) => json!({"state":"error","status":tr!("Не удалось проверить"),"note":format!("{e:#}")}),
        };
        // A slow answer must not replace the one for a window opened later.
        if LAST.load(SeqCst) == number {
            let _ = window.send_event(Ui::Reply(0, json!({"python":status})));
        }
    });
}

/// Any other request starts a new command, which nobody has cancelled yet.
fn cancels(request: &Value) -> bool {
    let cancel = request["action"] == "cancel";
    download::CANCELLED.store(cancel, SeqCst);
    cancel
}

/// What is visible before the page is drawn and at the edges while the window grows.
fn paint(win: &Window, web: Option<&WebView>, theme: Theme) {
    let color = theme::background(theme);
    #[cfg(windows)]
    win.set_background_color(Some(color));
    #[cfg(not(windows))]
    let _ = win; // There the window itself takes the colour of its theme.
    if let Some(web) = web {
        let _ = web.set_background_color(color);
    }
}

/// The tooltips and the menu of WebView2. An old WebView2 cannot change them.
#[cfg(windows)]
fn theme_controls(web: &WebView, choice: Option<Theme>) {
    use wry::WebViewExtWindows;
    let _ = web.set_theme(match choice {
        None => wry::Theme::Auto,
        Some(Theme::Dark) => wry::Theme::Dark,
        Some(_) => wry::Theme::Light,
    });
}

// Windows may deny access briefly while another program scans the file.
fn request_io<T>(mut action: impl FnMut() -> io::Result<T>) -> io::Result<T> {
    let start = Instant::now();
    loop {
        match action() {
            // 32 is ERROR_SHARING_VIOLATION: std has no kind for it.
            Err(e)
                if (e.kind() == io::ErrorKind::PermissionDenied
                    || cfg!(windows) && e.raw_os_error() == Some(32))
                    && start.elapsed() < Duration::from_secs(60) =>
            {
                thread::sleep(Duration::from_millis(100));
            }
            result => return result,
        }
    }
}

fn send_request(home: &Path, inbox: &Path, root: &Option<PathBuf>) -> Result<Option<fs::File>> {
    let mut req = tempfile::Builder::new()
        .prefix("starter-request-")
        .tempfile_in(home)?;
    serde_json::to_writer(&mut req, root)?;
    // Keep the slot until acceptance, even when two shortcuts ask for the same path.
    let sender = open_lock(home, "starter-request.lock")?;
    sender.lock()?;
    loop {
        match req.persist_noclobber(inbox) {
            Ok(_) => break,
            Err(e) if e.error.kind() == io::ErrorKind::AlreadyExists => req = e.file,
            Err(e) => return Err(e.into()),
        }
        // A request from 1.1.14 may have no sender left to reclaim it.
        if let Some(lock) = try_lock(home, WINDOW)? {
            return Ok(Some(lock));
        }
        thread::sleep(Duration::from_millis(100));
    }
    while request_io(|| inbox.try_exists())? {
        if let Some(lock) = try_lock(home, WINDOW)? {
            // The window may have taken the request just before releasing the lock.
            match request_io(|| fs::read(inbox)) {
                Ok(bytes) => {
                    if bytes == serde_json::to_vec(root)? {
                        request_io(|| fs::remove_file(inbox))?;
                    }
                    return Ok(Some(lock));
                }
                Err(e) if e.kind() == io::ErrorKind::NotFound => break,
                Err(e) => return Err(e.into()),
            }
        }
        thread::sleep(Duration::from_millis(100));
    }
    Ok(None)
}

fn take_request(inbox: &Path) -> Option<Option<PathBuf>> {
    let bytes = request_io(|| fs::read(inbox)).ok()?;
    request_io(|| fs::remove_file(inbox)).ok()?;
    serde_json::from_slice(&bytes).ok()
}

// A shortcut can still run 1.1.14, which exits as soon as it writes the request.
fn finish_launch(app: &mut app::App, inbox: &Path, mut result: Result<Value>) -> Result<Value> {
    while app.exit && app.window.is_some() {
        let Some(request) = take_request(inbox) else {
            break;
        };
        app.exit = false;
        result = match request {
            Some(path) => app.open(&path),
            None => app.run("list", &Value::Null, &|_| ()),
        };
    }
    result
}

fn run() -> Result<()> {
    let profile = profile()?;
    env::set_var("ZCODE_DATA_BASE_DIR", &profile);
    let home = profile.join("one-c");
    language::init(Some(&home));
    let arg = env::args_os().nth(1);
    let root = env::var_os("ZCODE_1C_ROOT")
        .filter(|p| !p.is_empty())
        .or_else(|| arg.filter(|p| !p.to_string_lossy().starts_with('-')))
        .map(|p| std::path::absolute(p))
        .transpose()?;
    let inbox = home.join("starter-request.json");
    let lock = if let Some(lock) = lock_window(&home)? {
        lock
    } else if let Some(lock) = send_request(&home, &inbox, &root)? {
        lock
    } else {
        return Ok(());
    };
    let mut app = app::App::new(home.clone())?;
    app.window = Some(lock);
    if let Some(exe) = app.update() {
        let mut cmd = Command::new(exe);
        if let Some(p) = root {
            cmd.env("ZCODE_1C_ROOT", p);
        }
        cmd.arg("--after-update").spawn()?;
        return Ok(());
    }
    if let Some(root) = root {
        let result = app.open(&root);
        app.first = finish_launch(&mut app, &inbox, result)?;
        if app.exit {
            return Ok(());
        }
    }
    let events = EventLoopBuilder::<Ui>::with_user_event().build();
    #[cfg(target_os = "macos")]
    let menu = menu::install(events.create_proxy());
    let mut choice = theme::load(&home);
    let win = WindowBuilder::new()
        .with_theme(choice)
        .with_title(tr!("Рабочие области · better tools"))
        .with_inner_size(LogicalSize::new(620., 600.))
        .with_min_inner_size(LogicalSize::new(510., 390.))
        .build(&events)?;
    #[cfg(any(windows, target_os = "linux"))]
    let _ = icon::set_icon(&win);
    let notify = events.create_proxy();
    let mut context = WebContext::new(Some(home.join("starter-web")));
    // Without it the dark window starts with a white flash.
    paint(&win, None, win.theme());
    let page_home = home.clone();
    let builder = WebViewBuilder::new_with_web_context(&mut context)
        .with_background_color(theme::background(win.theme()))
        .with_devtools(false)
        .with_custom_protocol("btstarter".into(), move |_, request| {
            let (mime, content): (&str, Cow<'static, [u8]>) = match request.uri().path() {
                "/" | "/index.html" => {
                    let page = language::page(&page_home, theme::page(theme::load(&page_home)));
                    ("text/html; charset=utf-8", page.into_bytes().into())
                }
                "/style.css" => ("text/css", include_bytes!("../../style.css")[..].into()),
                "/dark.css" => ("text/css", include_bytes!("../../dark.css")[..].into()),
                "/window.js" => (
                    "text/javascript; charset=utf-8",
                    include_bytes!("../../window.js")[..].into(),
                ),
                "/ide/packages/desktop/one-c/web/brand/better-tools.svg" => (
                    "image/svg+xml",
                    include_bytes!(
                        "../../../ide/packages/desktop/one-c/web/brand/better-tools.svg"
                    )[..]
                        .into(),
                ),
                _ => {
                    return Response::builder()
                        .status(404)
                        .body(Vec::new().into())
                        .unwrap()
                }
            };
            Response::builder()
                .header("Content-Type", mime)
                .body(content)
                .unwrap()
        })
        .with_url("btstarter://localhost/index.html")
        .with_navigation_handler(|s| {
            matches!(
                s.as_str(),
                "btstarter://localhost/index.html"
                    | "http://btstarter.localhost/index.html"
                    | "https://btstarter.localhost/index.html"
            )
        })
        .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny)
        .with_initialization_script(include_str!("bridge.js"))
        .with_ipc_handler(move |req| {
            if let Ok(message) = serde_json::from_str(req.body()) {
                let _ = notify.send_event(Ui::Request(message));
            }
        });
    #[cfg(target_os = "linux")]
    let web = {
        use tao::platform::unix::WindowExtUnix;
        use wry::WebViewBuilderExtUnix;
        builder.build_gtk(win.default_vbox().unwrap())?
    };
    #[cfg(not(target_os = "linux"))]
    let web = builder
        .build(&win)
        .context(tr!("Проверьте установку системного WebView"))?;
    #[cfg(windows)]
    theme_controls(&web, choice);
    let proxy = events.create_proxy();
    let (send, recv) = mpsc::channel::<Value>();
    let profile_home = home.clone();
    thread::spawn(move || {
        loop {
            let (id, result) = match recv.recv_timeout(Duration::from_millis(500)) {
                Ok(request) => {
                    let action = request["action"].as_str().unwrap_or("");
                    let result = app.run(action, &request["data"], &|progress| {
                        let _ = proxy.send_event(Ui::Reply(0, progress));
                    });
                    let result = if action == "launch" {
                        finish_launch(&mut app, &inbox, result)
                    } else {
                        result
                    };
                    (request["id"].as_u64().unwrap_or(0), result)
                }
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    let Some(request) = take_request(&inbox) else {
                        continue;
                    };
                    let _ = proxy.send_event(Ui::Focus);
                    let Some(path) = request else {
                        continue;
                    };
                    let result = app.open(&path);
                    (0, finish_launch(&mut app, &inbox, result))
                }
            };
            if app.exit {
                let _ = proxy.send_event(Ui::Exit);
                break;
            }
            let reply = result.unwrap_or_else(|e| app::refusal(&e));
            let manage = reply["manage"] == true;
            if proxy.send_event(Ui::Reply(id, reply)).is_err() {
                break;
            }
            if manage {
                show_python(profile_home.clone(), app.python_folder(), proxy.clone());
            }
        }
    });
    let mut busy = false;
    events.run(move |event, _, flow| {
        *flow = ControlFlow::Wait;
        match event {
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => *flow = ui::request_close(&win, busy),
            #[cfg(target_os = "macos")]
            Event::UserEvent(Ui::Quit) => *flow = ui::request_close(&win, busy),
            Event::WindowEvent {
                event: WindowEvent::ThemeChanged(theme),
                ..
            } => {
                // In Linux tao gives the window a new theme of the system even after a choice.
                if choice.is_some_and(|c| c != theme) {
                    win.set_theme(choice);
                } else {
                    paint(&win, Some(&web), theme);
                }
            }
            Event::UserEvent(Ui::Exit) => *flow = ControlFlow::Exit,
            Event::UserEvent(Ui::Focus) => {
                win.set_minimized(false);
                win.set_focus();
            }
            Event::UserEvent(Ui::Reply(id, result)) => {
                if id != 0 {
                    busy = false;
                }
                let _ = web.evaluate_script(&format!("window.starter.receive({id},{result})"));
            }
            Event::UserEvent(Ui::Request(req)) if req["action"] == "language" => {
                let value = req["data"]["language"].as_str().unwrap_or("");
                let result = match language::save(&home, value) {
                    Ok(()) => {
                        #[cfg(target_os = "macos")]
                        menu.translate();
                        win.set_title(tr!("Рабочие области · better tools"));
                        json!({"language":value})
                    }
                    Err(e) => json!({"error":format!("{e:#}")}),
                };
                let id = req["id"].as_u64().unwrap_or(0);
                let _ = web.evaluate_script(&format!("window.starter.receive({id},{result})"));
            }
            // Not a command: it neither waits for a running one nor changes its cancellation.
            Event::UserEvent(Ui::Request(req)) if req["action"] == "theme" => {
                let value = req["data"]["theme"].as_str().unwrap_or("");
                let result = match theme::save(&home, value) {
                    Ok(theme) => {
                        choice = theme;
                        win.set_theme(choice);
                        paint(&win, Some(&web), win.theme());
                        #[cfg(windows)]
                        theme_controls(&web, choice);
                        json!({"theme":value})
                    }
                    Err(e) => json!({"error":format!("{e:#}")}),
                };
                let id = req["id"].as_u64().unwrap_or(0);
                let _ = web.evaluate_script(&format!("window.starter.receive({id},{result})"));
            }
            Event::UserEvent(Ui::Request(req)) if cancels(&req) => {
                let _ = web.evaluate_script(&format!("window.starter.receive({},{{}})", req["id"]));
            }
            Event::UserEvent(Ui::Request(mut req)) => {
                let title = match req["action"].as_str().unwrap_or("") {
                    "choose" => Some(tr!("Где создать рабочую область?")),
                    "add" => Some(tr!("Добавить рабочую область")),
                    "directory" => Some(tr!("Куда устанавливать новые версии IDE?")),
                    "local" => Some(tr!("Папка с пакетами и контрольными суммами")),
                    _ => None,
                };
                if let Some(title) = title {
                    let Some(folder) = pick_folder(&win, title) else {
                        let id = req["id"].as_u64().unwrap_or(0);
                        let _ = web.evaluate_script(&format!("window.starter.receive({id},{{}})"));
                        return;
                    };
                    req["data"]["picked"] = json!(folder);
                }
                // A stalled IDE must not trap the user in the starter.
                let launching = req["action"] == "launch";
                busy = send.send(req).is_ok() && !launching;
            }
            _ => (),
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_profile_uses_the_default_directory() {
        assert_eq!(profile_override(None), None);
        assert_eq!(profile_override(Some(OsString::new())), None);
        assert_eq!(profile_override(Some("Custom profile".into())), Some("Custom profile".into()));
    }

    #[test]
    fn retry_a_busy_request() {
        let mut busy = true;
        request_io(|| {
            if std::mem::take(&mut busy) {
                return Err(io::ErrorKind::PermissionDenied.into());
            }
            Ok(())
        })
        .unwrap();
    }

    #[cfg(windows)]
    #[test]
    fn retry_a_request_opened_by_a_scanner() {
        let mut busy = true;
        request_io(|| {
            if std::mem::take(&mut busy) {
                return Err(io::Error::from_raw_os_error(32));
            }
            Ok(())
        })
        .unwrap();
    }

    #[test]
    fn shortcut_without_a_folder_keeps_the_picker_open() {
        let home = tempfile::tempdir().unwrap();
        let mut app = app::App::new(home.path().into()).unwrap();
        let inbox = home.path().join("starter-request.json");
        app.window = lock_window(home.path()).unwrap();
        fs::write(&inbox, "null").unwrap();
        app.exit = true;
        let reply = finish_launch(&mut app, &inbox, Ok(json!({}))).unwrap();
        assert!(!app.exit && !inbox.exists());
        assert!(reply["entries"].is_array());
    }

    #[test]
    fn cancel_belongs_to_one_command() {
        download::with_isolated_cancellation("tests::cancel_belongs_to_one_command", || {
            let cancelled = || download::CANCELLED.load(SeqCst);
            assert!(!cancels(&json!({"action":"pythonInstall"})) && !cancelled());
            assert!(cancels(&json!({"action":"cancel"})) && cancelled());
            assert!(!cancels(&json!({"action":"pythonInstall"})) && !cancelled());
        });
    }

    #[test]
    fn locks() {
        let home = tempfile::tempdir().unwrap();
        let home = home.path();
        let command = lock_command(home).unwrap();
        for error in [
            lock_window(home).unwrap_err(),
            lock_command(home).unwrap_err(),
        ] {
            assert!(error.to_string().contains("Другая команда"), "{error}");
        }
        drop(command);
        let window = lock_window(home).unwrap();
        assert!(window.is_some());
        assert!(lock_window(home).unwrap().is_none());
        let error = lock_command(home).unwrap_err();
        assert!(error.to_string().contains("Закройте его окно"), "{error}");
        drop(window);
        lock_command(home).unwrap();
    }
}
