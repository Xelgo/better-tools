//! Native shell for the Better Tools workspace. The reader owns every project operation.
#![cfg_attr(windows, windows_subsystem = "windows")]
#[path = "desktop/dialogs.rs"]
mod dialogs;
#[cfg(target_os = "macos")]
#[path = "desktop/menu.rs"]
mod menu;
#[path = "desktop/reader.rs"]
mod reader;

use anyhow::{ensure, Context, Result};
use reader::Reader;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env, fs,
    io::Write,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};
use tao::{
    dpi::LogicalSize,
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoopBuilder},
    platform::run_return::EventLoopExtRunReturn,
    window::{Fullscreen, Theme, Window, WindowBuilder},
};
use wry::{WebContext, WebView, WebViewBuilder};

enum Ui {
    Message(Value),
    Title(String),
    Debug(bool),
    #[cfg(target_os = "macos")]
    Quit,
}

fn main() {
    let smoke = env::var("BT_IDE_SMOKE").as_deref() == Ok("1");
    let playwright = cfg!(all(windows, debug_assertions))
        && env::var("BT_IDE_PLAYWRIGHT").as_deref() == Ok("1");
    if let Err(error) = run(smoke, playwright) {
        eprintln!("{error:#}");
        if !smoke && !playwright {
            dialogs::error(&format!("{error:#}"));
        }
        std::process::exit(1);
    }
}

fn settings(playwright: bool) -> Result<PathBuf> {
    #[cfg(target_os = "macos")]
    {
        let path = env::var_os("PATH").unwrap_or_default();
        let mut folders: Vec<_> = env::split_paths(&path).collect();
        folders.extend([
            "/opt/homebrew/bin".into(), "/usr/local/bin".into(),
            "/Library/Frameworks/Python.framework/Versions/Current/bin".into(),
        ]);
        env::set_var("PATH", env::join_paths(folders)?);
    }
    let normal = dirs::config_dir().context("Нет каталога профиля")?.join("BetterTools");
    let override_dir = env::var_os("ZCODE_DATA_BASE_DIR").map(PathBuf::from);
    if playwright {
        ensure!(override_dir.as_deref().is_some_and(Path::is_absolute),
            "Для Playwright укажите абсолютный путь к отдельному профилю ZCODE_DATA_BASE_DIR.");
    }
    let profile = override_dir.unwrap_or_else(|| normal.clone());
    fs::create_dir_all(&profile)?;
    let profile = dunce::canonicalize(&profile)?;
    if playwright {
        let normal = dunce::canonicalize(&normal).unwrap_or(normal);
        ensure!(!profile.starts_with(normal) && !profile.join("one-c").is_symlink(),
            "Для Playwright нужен отдельный профиль за пределами основного каталога BetterTools.");
    }
    fs::create_dir_all(profile.join("one-c"))?;
    env::set_var("ZCODE_DATA_BASE_DIR", &profile);
    Ok(profile)
}

fn window_folder(profile: &Path, root: &Path) -> Result<PathBuf> {
    let root = root.to_string_lossy();
    let name = if cfg!(windows) { root.replace('/', "\\").to_lowercase() } else { root.into_owned() };
    let id = format!("{:x}", Sha256::digest(name.as_bytes()));
    let folder = profile.join("one-c/windows").join(&id[..24]);
    fs::create_dir_all(&folder)?;
    ensure!(dunce::canonicalize(&folder)? == folder, "Недопустимый путь окна рабочей области");
    Ok(folder)
}

// A second launch delivers its file to the first window. No network listener or remote command API.
fn single_instance(folder: &Path, target: &Value) -> Result<Option<fs::File>> {
    let lock = fs::OpenOptions::new().read(true).write(true).create(true)
        .truncate(false).open(folder.join("window.lock"))?;
    match lock.try_lock() {
        Ok(()) => Ok(Some(lock)),
        Err(fs::TryLockError::WouldBlock) => {
            let mut message = tempfile::Builder::new().prefix("bt-open-").tempfile_in(folder)?;
            message.write_all(&serde_json::to_vec(target)?)?;
            let name = message.path().with_extension("request");
            message.persist_noclobber(name)?;
            Ok(None)
        }
        Err(fs::TryLockError::Error(err)) => Err(err.into()),
    }
}

fn focus(window: &Window) {
    window.set_minimized(false);
    window.set_visible(true);
    window.set_focus();
}

fn deliver(web: &WebView, target: &Value) {
    let _ = web.evaluate_script(&format!("window.btDesktop.document({target})"));
}

/// The window button and the menu Quit both ask the page about unsaved text.
/// True means that the window must close without asking.
fn request_close(web: &WebView, ready: bool, closing: &mut bool) -> bool {
    if !ready {
        return true;
    }
    if !*closing {
        *closing = web.evaluate_script("window.btDesktop.close()").is_ok();
    }
    false
}

fn incoming(folder: &Path, root: &Path, window: &Window, web: &WebView) {
    let Ok(list) = fs::read_dir(folder) else { return };
    for entry in list.flatten() {
        let file = entry.path();
        if !entry.file_name().to_string_lossy().starts_with("bt-open-")
            || file.extension().is_none_or(|ext| ext != "request")
            || !entry.file_type().is_ok_and(|t| t.is_file())
            || !entry.metadata().is_ok_and(|m| m.len() < 128 * 1024)
        {
            continue;
        }
        let Ok(data) = fs::read(&file) else { continue };
        let Ok(target) = serde_json::from_slice::<Value>(&data) else { continue };
        if target["root"].as_str().map(Path::new) == Some(root) {
            focus(window);
            deliver(web, &target);
            let _ = fs::remove_file(file);
        }
    }
}

fn launch_file(file: &Path) {
    if let Ok(exe) = env::current_exe() {
        let _ = Command::new(exe).env_remove("ZCODE_1C_ROOT")
            .env_remove("ZCODE_DESKTOP_USER_DATA_DIR").arg(file).spawn();
    }
}

fn bridge(url: &str, secret: &str, smoke: bool) -> String {
    let script = include_str!("desktop/bridge.js");
    let form = smoke.then(|| env::var("BT_IDE_SMOKE_FORM").ok()).flatten();
    let menu = include_str!("desktop/menu.js");
    let version = option_env!("BT_VERSION").unwrap_or("dev");
    let args = json!([url, secret, smoke, form, cfg!(debug_assertions), version]);
    format!("({script})(...{args}, {menu});")
}

fn reply(win: &Window, web: &WebView, url: &str, action: &str, msg: &Value) {
    let Some(id) = msg["id"].as_u64() else { return };
    let response = match dialogs::execute(win, url, action, &msg["data"]) {
        Ok(value) => json!([id, value]),
        Err(error) if action == "settings" => json!([id, {"error":error.to_string()}]),
        Err(error) => json!([id, null, error.to_string()]),
    };
    let _ = web.evaluate_script(&format!("window.btDesktop.reply(...{response})"));
}

fn run(smoke: bool, playwright: bool) -> Result<()> {
    let profile = settings(playwright)?;
    let mut events = EventLoopBuilder::<Ui>::with_user_event().build();
    // The menu must exist before the web view becomes the first responder: AppKit passes
    // Cmd+C, Cmd+V and Cmd+X to the page only through its items.
    #[cfg(target_os = "macos")]
    let menu = {
        let quit = events.create_proxy();
        menu::install(move || {
            let _ = quit.send_event(Ui::Quit);
        })
    };
    let mut target = env::var_os("ZCODE_1C_ROOT").filter(|s| !s.is_empty())
        .or_else(|| env::args_os().skip(1).find(|s| !s.to_string_lossy().starts_with('-')))
        .map(PathBuf::from);
    let win = WindowBuilder::new().with_title("Better Tools IDE")
        .with_visible(!smoke && target.is_none())
        .with_inner_size(LogicalSize::new(1260.0, 850.0))
        .with_min_inner_size(LogicalSize::new(680.0, 430.0))
        .build(&events)?;
    if target.is_none() && !smoke {
        target = dialogs::folder(&win, Path::new(""));
        if target.is_none() { return Ok(()); }
    }
    let file = target.context("Укажите рабочую область")?;
    let mut reader = Reader::new(&profile)?;
    let initial = if file.is_dir() {
        json!({"root":dunce::canonicalize(&file)?})
    } else {
        reader.locate(&file)?
    };
    let root = Path::new(initial["root"].as_str().context("Нет папки проекта")?);
    let folder = window_folder(&profile, root)?;
    let Some(_lock) = single_instance(&folder, &initial)? else {
        ensure!(!smoke, "Для проверки требуется отдельная рабочая область.");
        return Ok(());
    };
    let debug = events.create_proxy();
    let url = reader.start(root, move |error_view| {
        let _ = debug.send_event(Ui::Debug(error_view));
    })?;
    let mut random = [0_u8; 32];
    getrandom::fill(&mut random).map_err(|_| anyhow::anyhow!("Не удалось создать ключ окна"))?;
    let secret = format!("{:x}", Sha256::digest(random));
    let proxy = events.create_proxy();
    let titles = events.create_proxy();
    let mut ctx = WebContext::new(Some(folder.join("webview")));
    let nav = url.clone();
    let origin = url.clone();
    let builder = WebViewBuilder::new_with_web_context(&mut ctx)
        .with_url(&url)
        .with_devtools(cfg!(debug_assertions))
        // WebKit also asks about the srcdoc frames used for form previews.
        // They do not receive the main window's IPC credentials.
        .with_navigation_handler(move |u| u == nav || u == "about:srcdoc")
        .with_new_window_req_handler(|uri, _| {
            if uri == "about:blank" { wry::NewWindowResponse::Allow }
            else { wry::NewWindowResponse::Deny }
        })
        .with_initialization_script(bridge(&url, &secret, smoke))
        .with_document_title_changed_handler(move |title| {
            let _ = titles.send_event(Ui::Title(title));
        })
        .with_ipc_handler(move |req| {
            if req.uri().to_string() != origin || req.body().len() > 512 * 1024 { return; }
            if let Ok(msg) = serde_json::from_str::<Value>(req.body()) {
                if msg["key"].as_str() == Some(secret.as_str()) {
                    let _ = proxy.send_event(Ui::Message(msg));
                }
            }
        });
    #[cfg(all(windows, debug_assertions))]
    let builder = if playwright {
        use wry::WebViewBuilderExtWindows;
        builder.with_additional_browser_args(
            "--remote-debugging-port=0 --remote-debugging-address=127.0.0.1",
        )
    } else { builder };
    #[cfg(target_os = "linux")]
    let web = {
        use tao::platform::unix::WindowExtUnix;
        use wry::WebViewBuilderExtUnix;
        builder.build_gtk(win.default_vbox().context("Не создано окно GTK")?)?
    };
    #[cfg(not(target_os = "linux"))]
    let web = builder.build(&win).context("Проверьте установку системного WebView")?;
    // WebKit suspends animation frames and iframe rendering in unmapped windows.
    // Exercise the mapped window on Xvfb and macOS as it would be opened by the user.
    if !smoke || !cfg!(windows) { win.set_visible(true); }
    let deadline = Instant::now() + Duration::from_secs(45);
    let mut ready = false;
    let mut pending = Some(initial.clone());
    let mut next = Instant::now();
    let mut closing = false;
    let mut zoom = 10_i32;
    let mut result = Ok(());
    events.run_return(|event, _, flow| {
        *flow = ControlFlow::WaitUntil(next);
        match event {
            Event::UserEvent(Ui::Title(title)) => win.set_title(&title),
            Event::UserEvent(Ui::Debug(true)) => {
                let _ = web.evaluate_script("window.btDesktop.debug()");
            }
            Event::UserEvent(Ui::Debug(false)) => focus(&win),
            Event::UserEvent(Ui::Message(message)) => {
                let data = &message["data"];
                match message["action"].as_str().unwrap_or("") {
                    "ready" => {
                        if !ready {
                            ready = true;
                            eprintln!("Better Tools IDE: started");
                        }
                        if let Some(target) = pending.take() {
                            deliver(&web, &target);
                        }
                    }
                    "probe" if smoke => eprintln!("WebView test: {data}"),
                    "smoke" if smoke => {
                        println!("{data}");
                        if data["ready"] != true || data["bsl"] != true || data["preview"] == 0 {
                            result = Err(anyhow::anyhow!("Не прошла проверка IDE."));
                        }
                        *flow = ControlFlow::Exit;
                    }
                    "requestClose" if !closing => {
                        closing = web.evaluate_script("window.btDesktop.close()").is_ok();
                    }
                    // The page knows its language: the native menu follows document.documentElement.lang.
                    "language" => {
                        #[cfg(target_os = "macos")]
                        {
                            menu::language(data.as_str().unwrap_or(""));
                            menu.translate();
                        }
                        // Elsewhere the page draws the menu itself.
                        #[cfg(not(target_os = "macos"))]
                        let _ = data;
                    }
                    // WebKit shows an extra "Paste" bubble for a clipboard read in the page.
                    #[cfg(target_os = "macos")]
                    "paste" => menu::paste(),
                    // window.alert does nothing in the web view on macOS.
                    #[cfg(target_os = "macos")]
                    "about" => menu::about(),
                    "minimize" => win.set_minimized(true),
                    "maximize" => win.set_maximized(!win.is_maximized()),
                    "zoom" => {
                        let next = match data.as_i64() {
                            Some(1) => (zoom + 1).min(30),
                            Some(-1) => (zoom - 1).max(5),
                            _ => 10,
                        };
                        if web.zoom(f64::from(next) / 10.0).is_ok() { zoom = next; }
                    }
                    "close" if closing || playwright => {
                        closing = false;
                        if data["allowed"] == true || dialogs::confirm(&win, "Закрыть окно и отбросить несохранённые изменения?") {
                            win.set_visible(false);
                            *flow = ControlFlow::Exit;
                        }
                    }
                    "focus" => focus(&win),
                    "fullscreen" => win.set_fullscreen(win.fullscreen().is_none().then_some(Fullscreen::Borderless(None))),
                    "theme" => win.set_theme(match data.as_str() {
                        Some("light") => Some(Theme::Light),
                        Some("dark") => Some(Theme::Dark),
                        _ => None,
                    }),
                    action => reply(&win, &web, &url, action, &message),
                }
            }
            Event::WindowEvent { event: WindowEvent::CloseRequested, .. } => {
                if request_close(&web, ready, &mut closing) {
                    *flow = ControlFlow::Exit;
                }
            }
            // Quit asks the page about unsaved text exactly as the window button does.
            #[cfg(target_os = "macos")]
            Event::UserEvent(Ui::Quit) => {
                if request_close(&web, ready, &mut closing) {
                    *flow = ControlFlow::Exit;
                }
            }
            Event::Opened { urls } => {
                for url in urls {
                    if let Ok(path) = url.to_file_path() { launch_file(&path); }
                }
            }
            Event::MainEventsCleared if Instant::now() >= next => {
                next = Instant::now() + Duration::from_millis(350);
                *flow = ControlFlow::WaitUntil(next);
                if reader.stopped() {
                    result = Err(anyhow::anyhow!("Сервер IDE завершился."));
                    *flow = ControlFlow::Exit;
                } else if (smoke || !ready) && Instant::now() >= deadline {
                    result = Err(anyhow::anyhow!("Не удалось загрузить интерфейс IDE за 45 секунд."));
                    *flow = ControlFlow::Exit;
                } else if ready {
                    incoming(&folder, root, &win, &web);
                }
            }
            _ => {}
        }
    });
    // Reader shutdown may take several seconds. Never leave an empty native
    // window on screen after WebView has released its drawing surface.
    win.set_visible(false);
    drop(web);
    drop(ctx);
    drop(win);
    drop(reader);
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn second_launch_delivers_to_the_right_window_only() {
        let temp = tempfile::tempdir().unwrap();
        let profile = dunce::canonicalize(temp.path()).unwrap();
        let a = profile.join("Первая область");
        let b = profile.join("Вторая область");
        let first = window_folder(&profile, &a).unwrap();
        let second = window_folder(&profile, &b).unwrap();
        let initial = json!({"root":a});
        let target = json!({"root":a,"project":"Общий","path":"Документ.xml"});
        let lock = single_instance(&first, &initial).unwrap().unwrap();
        assert!(single_instance(&first, &target).unwrap().is_none());
        let _other = single_instance(&second, &json!({"root":b})).unwrap().unwrap();
        let requests = |folder| {
            fs::read_dir(folder).unwrap().flatten()
                .filter(|entry| entry.path().extension().is_some_and(|e| e == "request"))
                .map(|entry| serde_json::from_slice::<Value>(&fs::read(entry.path()).unwrap()).unwrap())
                .collect::<Vec<_>>()
        };
        assert_eq!(requests(&first), vec![target]);
        assert!(requests(&second).is_empty());
        drop(lock);
        assert!(single_instance(&first, &initial).unwrap().is_some());
    }

    #[test]
    fn only_a_local_reader_can_supply_the_document_url() {
        assert_eq!(reader::port("http://127.0.0.1:12000/"), Some(12000));
        for url in ["http://127.0.0.1:0/", "http://localhost:100/", "http://127.0.0.1:88/other/",
                    "http://127.0.0.1:80@other/", "https://example.org/"] {
            assert!(reader::port(url).is_none());
        }
    }
}
