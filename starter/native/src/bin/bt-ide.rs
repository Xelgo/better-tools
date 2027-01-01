//! Native shell for the Better Tools workspace. The reader owns every project operation.
#![cfg_attr(windows, windows_subsystem = "windows")]
#[path = "desktop/dialogs.rs"]
mod dialogs;
#[cfg(target_os = "macos")]
#[path = "desktop/menu.rs"]
mod menu;
#[path = "desktop/panels.rs"]
mod panels;
#[path = "desktop/reader.rs"]
mod reader;
#[path = "desktop/instance.rs"]
mod instance;
#[path = "desktop/launch.rs"]
mod launch;
#[path = "desktop/quit.rs"]
mod quit;
#[cfg(any(windows, target_os = "linux"))]
#[path = "../icon.rs"]
mod icon;

use instance::{incoming, single_instance, window_folder};

use anyhow::{ensure, Context, Result};
use reader::Reader;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env, fs,
    sync::{Arc, atomic::{AtomicBool, Ordering}},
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
    Reload,
    Quit,
    /// A panel window waits for the event loop that owns the native windows.
    PanelOpen,
    /// The window of a panel was not created: the page must return the panel into the IDE.
    PanelReturn(String),
}

struct ChangeRequest {
    id: u64,
    reload: bool,
    deadline: Instant,
}

impl ChangeRequest {
    // True when the page is really being reloaded.
    fn accept(self, win: &Window, web: &WebView, permit: &AtomicBool, flow: &mut ControlFlow,
              reader: &mut Option<Reader>, panels: &panels::Panels) -> bool {
        if self.reload {
            permit.store(true, Ordering::Release);
            let started = web.reload().is_ok();
            if started {
                // The detached panels hold nodes of the document that goes away.
                panels.close_all();
            } else {
                permit.store(false, Ordering::Release);
            }
            quit::answer(false);
            started
        } else {
            finish_close(win, flow, reader);
            false
        }
    }
}

// A confirmed close hides the window and stops the server before the loop ends.
fn finish_close(win: &Window, flow: &mut ControlFlow, reader: &mut Option<Reader>) {
    win.set_visible(false);
    drop(reader.take());
    *flow = ControlFlow::Exit;
}

#[derive(Default)]
struct ChangeGuard {
    sequence: u64,
    pending: Option<ChangeRequest>,
}

impl ChangeGuard {
    // A late answer from a hung page must not override a cancellation or
    // grant permission to a later request, including a different action.
    fn start(&mut self, web: &WebView, reload: bool) {
        if self.pending.is_some() { return; }
        self.sequence += 1;
        let id = self.sequence;
        let sent = web.evaluate_script(&format!("window.btDesktop.checkChanges({id},{reload})")).is_ok();
        let wait = if sent { Duration::from_secs(5) } else { Duration::ZERO };
        self.pending = Some(ChangeRequest { id, reload, deadline: Instant::now() + wait });
    }

    fn finish(&mut self, id: Option<u64>) -> Option<ChangeRequest> {
        if self.pending.as_ref()?.id != id? { return None; }
        self.pending.take()
    }

    fn expired(&mut self, now: Instant) -> Option<ChangeRequest> {
        if now < self.pending.as_ref()?.deadline { return None; }
        self.pending.take()
    }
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
    let override_dir = env::var_os("ZCODE_DATA_BASE_DIR").filter(|path| !path.is_empty()).map(PathBuf::from);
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

fn focus(window: &Window) {
    window.set_minimized(false);
    window.set_visible(true);
    window.set_focus();
}

fn deliver(web: &WebView, target: &Value) {
    let _ = web.evaluate_script(&format!("window.btDesktop.document({target})"));
}

fn launch_file(file: &Path) {
    launch_args([file]);
}

fn launch_args(args: impl IntoIterator<Item = impl AsRef<std::ffi::OsStr>>) {
    if let Ok(exe) = env::current_exe() {
        let child = Command::new(exe).env_remove("ZCODE_1C_ROOT")
            .env_remove("ZCODE_DESKTOP_USER_DATA_DIR").args(args).spawn();
        // An ended child stays a zombie until someone waits for it, and the event loop must not
        // wait: a thread of its own does it.
        if let Ok(mut child) = child {
            std::thread::spawn(move || { let _ = child.wait(); });
        }
    }
}

// A request of the page is short: a name, a path or a settings file.
const IPC_LIMIT: usize = 512 * 1024;
// A clipboard copy carries the copied items themselves: both of its texts are under 32 MB before
// the escaping of the outer JSON, and dialogs checks their size before the clipboard is touched.
const CLIPBOARD_IPC_LIMIT: usize = 80 * 1024 * 1024;
// The shell writes the copy where the web view cannot: WebKit forgets the gesture of the user
// after the answer of the server, WebKitGTK refuses a write that comes after it as well.
const SHELL_CLIPBOARD: bool = cfg!(any(target_os = "linux", target_os = "macos"));

fn bridge(url: &str, secret: &str, smoke: bool) -> String {
    let script = include_str!("desktop/bridge.js");
    let form = smoke.then(|| env::var("BT_IDE_SMOKE_FORM").ok()).flatten();
    let menu = include_str!("desktop/menu.js");
    let version = option_env!("BT_VERSION").unwrap_or("dev");
    let args = json!([url, secret, smoke, form, cfg!(debug_assertions), version, panels::NATIVE,
        cfg!(target_os = "linux"), cfg!(target_os = "macos")]);
    format!("(() => {{\n{script}\n{menu}\ninstallBridge(...{args}, createApplicationMenu);\n}})();")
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
    let wake = events.create_proxy();
    quit::install(move || wake.send_event(Ui::Quit).is_ok());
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
    // macOS hands a file opened from Finder to the launch sequence, and the answer may come
    // only while the AppKit queue is read. The window must not appear before it, and tao
    // cannot run its loop twice: the control flow of a first run stays "exit" in a static.
    // The launch and the wait happen here instead, and the paths come from the delegate.
    let mut spread = Vec::new();
    if target.is_none() && !smoke {
        let mut opened = launch::opened().into_iter();
        if let Some(first) = opened.next() {
            // The first file opens in this window, the others arrive as a second launch.
            spread.extend(opened);
            target = Some(first);
        }
    }
    let win = WindowBuilder::new().with_title("Better Tools IDE")
        .with_visible(!smoke && target.is_none())
        .with_inner_size(LogicalSize::new(1260.0, 850.0))
        .with_min_inner_size(LogicalSize::new(680.0, 430.0))
        .build(&events)?;
    #[cfg(any(windows, target_os = "linux"))]
    let _ = icon::set_icon(&win);
    if target.is_none() && !smoke {
        target = dialogs::folder(&win, Path::new(""));
        // A file that came while the question was open answers it, or opens beside the folder.
        let mut late = launch::pending().into_iter();
        if target.is_none() { target = late.next(); }
        spread.extend(late);
        if target.is_none() { return Ok(()); }
        win.set_visible(false);
    }
    let file = target.context("Укажите рабочую область")?;
    let reader = Reader::new(&profile)?;
    // The other files of one launch reach this window as a second launch does. A file that cannot
    // be opened must not take them with it.
    let others = || {
        for rest in &spread { launch_file(rest); }
        // Independent launchers may race. Start the next file only after this one
        // has been accepted, acquired its window lock or failed to open.
        #[cfg(target_os = "macos")]
        launch::forward(launch::remaining(env::args_os().skip(2)), launch_args);
    };
    let initial = if file.is_dir() {
        json!({"root":dunce::canonicalize(&file)?})
    } else {
        reader.locate(&file).inspect_err(|_| others())?
    };
    let root = Path::new(initial["root"].as_str().context("Нет папки проекта")?);
    let folder = window_folder(&profile, root).inspect_err(|_| others())?;
    let lock = single_instance(&folder, &initial);
    others();
    let lock = lock?;
    let Some(_lock) = lock else {
        ensure!(!smoke, "Для проверки требуется отдельная рабочая область.");
        return Ok(());
    };
    // The server must stop before another launcher acquires the lock, including error paths.
    let mut reader = reader;
    let debug = events.create_proxy();
    let url = reader.start(root, move |error_view| {
        let _ = debug.send_event(Ui::Debug(error_view));
    })?;
    let mut random = [0_u8; 32];
    getrandom::fill(&mut random).map_err(|_| anyhow::anyhow!("Не удалось создать ключ окна"))?;
    let secret = format!("{:x}", Sha256::digest(random));
    let proxy = events.create_proxy();
    let titles = events.create_proxy();
    let panels = panels::Panels::new(events.create_proxy(), smoke);
    let windows = panels.clone();
    let mut ctx = WebContext::new(Some(folder.join("webview")));
    let nav = url.clone();
    // One navigation per approved reload. Native menu reloads, F5 and location.reload()
    // must use the same unsaved-work check, even when WebKit skips beforeunload.
    let permit = Arc::new(AtomicBool::new(true));
    let allow = permit.clone();
    let reload = events.create_proxy();
    let origin = url.clone();
    let copy_head = format!(r#"{{"key":"{secret}","action":"clipboardWrite","#);
    let builder = WebViewBuilder::new_with_web_context(&mut ctx)
        .with_url(&url)
        .with_devtools(cfg!(debug_assertions))
        // WebKit also asks about the srcdoc frames used for form previews.
        // They do not receive the main window's IPC credentials.
        .with_clipboard(cfg!(target_os = "linux"))
        .with_navigation_handler(move |u| {
            if u == "about:srcdoc" { return true; }
            if u != nav { return false; }
            if allow.swap(false, Ordering::AcqRel) { return true; }
            let _ = reload.send_event(Ui::Reload);
            false
        })
        .with_new_window_req_handler(move |uri, features| windows.request(&uri, features))
        .with_initialization_script(bridge(&url, &secret, smoke))
        .with_document_title_changed_handler(move |title| {
            let _ = titles.send_event(Ui::Title(title));
        })
        .with_ipc_handler(move |req| {
            if req.uri().to_string() != origin { return; }
            // Only a clipboard copy of our own page may be long, and only where the shell writes it.
            // This is checked before the body is parsed; bridge.js keeps this order of the fields.
            let copy = SHELL_CLIPBOARD && req.body().starts_with(&copy_head);
            if req.body().len() > if copy { CLIPBOARD_IPC_LIMIT } else { IPC_LIMIT } { return; }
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
    // WebKit and WebKitGTK refuse a window opened by a script without a click: the smoke test
    // has no user, so it is allowed there only.
    #[cfg(any(target_os = "linux", target_os = "macos"))]
    if smoke { panels::allow_script_windows(&web); }
    // WebKit suspends animation frames and iframe rendering in unmapped windows.
    // Exercise the mapped window on Xvfb and macOS as it would be opened by the user.
    if !smoke || !cfg!(windows) { win.set_visible(true); }
    let deadline = Instant::now() + Duration::from_secs(45);
    let mut ready = false;
    let mut loaded = false;
    let mut pending = Some(initial.clone());
    let mut next = Instant::now();
    // A reloaded page has not restored the drafts yet: its answer about them would be wrong.
    let mut reloading = false;
    let mut deferred: Option<Instant> = None;
    // The close of the window and of the program stops the server inside the loop.
    let mut reader = Some(reader);
    let mut guard = ChangeGuard::default();
    let mut language = String::from("ru");
    let mut zoom = 10_i32;
    let mut steps = Vec::new();
    let mut result = Ok(());
    quit::started();
    // tao waits for GTK events without a limit on Linux and ignores WaitUntil: a minimized window
    // gets none, so requests of a second launch and the time limits below would stand still.
    #[cfg(target_os = "linux")]
    gtk::glib::timeout_add_local(Duration::from_millis(350), || gtk::glib::ControlFlow::Continue);
    // A file that came while the window was built reaches nobody else: tao would drop it before
    // its loop has a callback. It goes the way of the other files of one launch.
    for rest in launch::late() { launch_file(&rest); }
    events.run_return(|event, event_loop, flow| {
        #[cfg(target_os = "macos")]
        let _callback = launch::callback();
        *flow = ControlFlow::WaitUntil(next);
        match event {
            Event::UserEvent(Ui::Reload) => if !reloading { guard.start(&web, true); },
            Event::UserEvent(Ui::PanelOpen) => panels.finish(event_loop),
            // The window of the panel was not created: the page brings the panel back itself.
            Event::UserEvent(Ui::PanelReturn(id)) => {
                let _ = web.evaluate_script(&format!(
                    "window.btDesktop?.panelWindowClose?.(\"{id}\")"
                ));
            }
            Event::UserEvent(Ui::Title(title)) => win.set_title(&title),
            Event::UserEvent(Ui::Debug(true)) => {
                let _ = web.evaluate_script("window.btDesktop.debug()");
            }
            Event::UserEvent(Ui::Debug(false)) => focus(&win),
            Event::UserEvent(Ui::Message(message)) => {
                let data = &message["data"];
                match message["action"].as_str().unwrap_or("") {
                    "ready" => {
                        loaded = true;
                        reloading = false;
                        permit.store(false, Ordering::Release);
                        language = data.as_str().unwrap_or("ru").to_owned();
                        if !ready {
                            ready = true;
                            eprintln!("Better Tools IDE: started");
                        }
                        if let Some(target) = pending.take() {
                            deliver(&web, &target);
                        }
                        if deferred.take().is_some() { guard.start(&web, false); }
                    }
                    "probe" if smoke => eprintln!("WebView test: {data}"),
                    "smoke" if smoke => {
                        let mut report = data.clone();
                        report["panelWindows"] = json!(panels.windows());
                        report["panelOpened"] = json!(panels.opened());
                        report["panelSteps"] = Value::Array(steps.clone());
                        println!("{report}");
                        if report["ready"] != true || report["bsl"] != true
                            || report["preview"] == 0
                        {
                            result = Err(anyhow::anyhow!("Не прошла проверка IDE."));
                        }
                        *flow = ControlFlow::Exit;
                    }
                    // The page names a step of the panel test; the shell reports what is on screen.
                    "panelProbe" if smoke => {
                        let shown = panels.shown().into_iter().map(|panel| json!({
                            "title": panel.title,
                            "width": panel.width.round() as i64,
                            "height": panel.height.round() as i64,
                        })).collect::<Vec<_>>();
                        steps.push(json!({
                            "step": data.as_str().unwrap_or(""),
                            "windows": shown.len(),
                            "panels": shown,
                        }));
                    }
                    "requestClose" if reloading => {
                        deferred.get_or_insert(Instant::now() + Duration::from_secs(5));
                    }
                    "requestClose" => guard.start(&web, false),
                    // One reload at a time: a second check would end the protection of the first.
                    "requestReload" => if !reloading { guard.start(&web, true); },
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
                    #[cfg(target_os = "linux")]
                    "linuxEditorClipboard" => {
                        use webkit2gtk::WebViewExt;
                        use wry::WebViewExtUnix;
                        if loaded && win.is_focused() {
                            let command = match data.as_str() {
                                Some("c") => Some("Copy"),
                                Some("x") => Some("Cut"),
                                Some("v") => Some("Paste"),
                                _ => None,
                            };
                            if let Some(command) = command {
                                web.webview().execute_editing_command(command);
                            }
                        }
                    }
                    // The keys of a panel do not reach the menu: the page hands them to the shell,
                    // which runs the item of the menu of the application.
                    #[cfg(target_os = "macos")]
                    "menuKey" => {
                        // The page answers after the key: another window may be in front by now.
                        if panels.is_key(data["id"].as_str().unwrap_or("")) {
                            menu::key(data["letter"].as_str().unwrap_or(""));
                        }
                    }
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
                    "checked" => {
                        if let Some(request) = guard.finish(data["id"].as_u64()) {
                            if data["allowed"] == true || dialogs::confirm_close(&win, &language, false, request.reload) {
                                reloading = request.accept(&win, &web, &permit, flow, &mut reader, &panels);
                                loaded = loaded && !reloading;
                            } else {
                                // A refusal of a quit keeps the window and cancels a logout.
                                quit::answer(false);
                            }
                        }
                    }
                    "focus" => focus(&win),
                    "fullscreen" => win.set_fullscreen(win.fullscreen().is_none().then_some(Fullscreen::Borderless(None))),
                    "theme" => win.set_theme(match data.as_str() {
                        Some("light") => Some(Theme::Light),
                        Some("dark") => Some(Theme::Dark),
                        _ => None,
                    }),
                    "panelClosed" => panels.close(data.as_str().unwrap_or("")),
                    "panelTitle" => panels.title(
                        data["id"].as_str().unwrap_or(""),
                        data["title"].as_str().unwrap_or(""),
                    ),
                    action => reply(&win, &web, &url, action, &message),
                }
            }
            // The Dock, a quit Apple event, `osascript -e quit` and logout ask AppKit first.
            Event::UserEvent(Ui::Quit) => {
                if reloading {
                    deferred.get_or_insert(Instant::now() + Duration::from_secs(5));
                } else {
                    // The first page takes edits before it reports "ready", so it is asked at once.
                    // With a question already open its answer ends this request as well.
                    guard.start(&web, false);
                }
            }
            Event::WindowEvent { window_id, event: WindowEvent::CloseRequested, .. } => {
                if window_id == win.id() {
                    // Only the window of the IDE starts the unsaved-work check. A close event of a
                    // panel that is already gone must not close the IDE.
                    if reloading {
                        deferred.get_or_insert(Instant::now() + Duration::from_secs(5));
                    } else {
                        guard.start(&web, false);
                    }
                } else if let Some(id) = panels.close_requested(window_id) {
                    // The panel keeps its nodes while its window is on screen: the page returns
                    // them first and only then is the window closed. The shell never destroys
                    // the window here.
                    let _ = web.evaluate_script(&format!(
                        "window.btDesktop?.panelWindowClose?.(\"{id}\")"
                    ));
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
                if reader.as_mut().is_some_and(|reader| reader.stopped()) {
                    result = Err(anyhow::anyhow!("Сервер IDE завершился."));
                    *flow = ControlFlow::Exit;
                } else if smoke && Instant::now() >= deadline {
                    result = Err(anyhow::anyhow!("Не удалось загрузить интерфейс IDE за 45 секунд."));
                    *flow = ControlFlow::Exit;
                } else if deferred.is_some_and(|limit| Instant::now() >= limit) {
                    // The page hangs while it loads and cannot tell about the drafts: ask the user.
                    deferred = None;
                    if dialogs::confirm_close(&win, &language, true, false) {
                        finish_close(&win, flow, &mut reader);
                    } else {
                        quit::answer(false);
                    }
                } else if let Some(request) = guard.expired(Instant::now()) {
                    if dialogs::confirm_close(&win, &language, true, request.reload) {
                        reloading = request.accept(&win, &web, &permit, flow, &mut reader, &panels);
                        loaded = loaded && !reloading;
                    } else {
                        quit::answer(false);
                    }
                } else if loaded && guard.pending.is_none() {
                    incoming(&folder, root, &win, &web);
                }
            }
            _ => {}
        }
        // Hand off even on discard, before AppKit can terminate this process.
        #[cfg(target_os = "macos")]
        launch::forward(launch::pending(), launch_args);
        // AppKit does not leave its own loop, nor lets this one end, without an answer.
        if matches!(*flow, ControlFlow::ExitWithCode(_)) { quit::closing(); }
    });
    // Reader shutdown may take several seconds. Never leave an empty native
    // window on screen after WebView has released its drawing surface.
    win.set_visible(false);
    panels.close_all();
    drop(web);
    drop(ctx);
    drop(win);
    drop(reader);
    drop(_lock);
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_late_close_reply_cannot_authorize_a_reload() {
        let deadline = Instant::now();
        let mut guard = ChangeGuard::default();
        guard.pending = Some(ChangeRequest { id: 1, reload: false, deadline });
        assert!(guard.expired(deadline - Duration::from_secs(1)).is_none());
        assert!(!guard.expired(deadline).unwrap().reload);
        assert!(guard.finish(Some(1)).is_none());
        guard.pending = Some(ChangeRequest { id: 2, reload: true, deadline });
        assert!(guard.finish(Some(1)).is_none());
        assert!(guard.finish(None).is_none());
        assert!(guard.finish(Some(2)).unwrap().reload);
        assert!(guard.finish(Some(2)).is_none());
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
