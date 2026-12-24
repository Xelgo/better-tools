#![cfg_attr(windows, windows_subsystem = "windows")]
mod app;
mod catalog;
use anyhow::{Context, Result};
use serde_json::{json, Value};
use std::{env, fs, path::PathBuf, process::Command, sync::mpsc, thread, time::Duration};
use tao::{
    dpi::LogicalSize,
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoopBuilder},
    window::WindowBuilder,
};
use wry::{http::Response, WebContext, WebViewBuilder};

enum Ui {
    Request(Value),
    Reply(u64, Value),
    Focus,
    Exit,
}

fn main() {
    #[cfg(target_os = "macos")]
    app::extend_path();
    if let Err(e) = run() {
        #[cfg(not(windows))]
        eprintln!("{e:#}");
        rfd::MessageDialog::new()
            .set_title("Better Tools Starter")
            .set_level(rfd::MessageLevel::Error)
            .set_description(format!("{e:#}"))
            .show();
    }
}

fn run() -> Result<()> {
    let profile = env::var_os("ZCODE_DATA_BASE_DIR")
        .map(PathBuf::from)
        .or_else(|| dirs::config_dir().map(|d| d.join("BetterTools")))
        .context("Нет каталога профиля")?;
    fs::create_dir_all(profile.join("one-c"))?;
    let profile = dunce::canonicalize(profile)?;
    env::set_var("ZCODE_DATA_BASE_DIR", &profile);
    let home = profile.join("one-c");
    let arg = env::args_os().nth(1);
    let restarting = arg.as_deref() == Some("--after-update".as_ref());
    let root = env::var_os("ZCODE_1C_ROOT")
        .filter(|p| !p.is_empty())
        .or_else(|| arg.filter(|p| !p.to_string_lossy().starts_with('-')))
        .map(|p| std::path::absolute(p))
        .transpose()?;
    let lock = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(home.join("starter.lock"))?;
    let inbox = home.join("starter-request.json");
    if restarting {
        lock.lock()?;
    } else if let Err(err) = lock.try_lock() {
        if let std::fs::TryLockError::Error(e) = err {
            return Err(e.into());
        }
        let mut req = tempfile::NamedTempFile::new_in(&home)?;
        serde_json::to_writer(&mut req, &root)?;
        req.persist(&inbox)?;
        return Ok(());
    }
    let mut app = app::App::new(home.clone())?;
    if let Some(exe) = app.update() {
        let mut cmd = Command::new(exe);
        if let Some(p) = root {
            cmd.env("ZCODE_1C_ROOT", p);
        }
        cmd.arg("--after-update").spawn()?;
        return Ok(());
    }
    if let Some(root) = root {
        app.launch(&root)?;
        if app.exit {
            return Ok(());
        }
    }
    let events = EventLoopBuilder::<Ui>::with_user_event().build();
    let win = WindowBuilder::new()
        .with_title("Рабочие области · better tools")
        .with_inner_size(LogicalSize::new(620., 600.))
        .with_min_inner_size(LogicalSize::new(510., 390.))
        .build(&events)?;
    let notify = events.create_proxy();
    let mut context = WebContext::new(Some(home.join("starter-web")));
    let builder = WebViewBuilder::new_with_web_context(&mut context)
        .with_devtools(false)
        .with_custom_protocol("btstarter".into(), |_, request| {
            let (mime, content): (&str, &'static [u8]) = match request.uri().path() {
                "/" | "/index.html" => (
                    "text/html; charset=utf-8",
                    include_bytes!("../../index.html"),
                ),
                "/style.css" => ("text/css", include_bytes!("../../style.css")),
                "/window.js" => (
                    "text/javascript; charset=utf-8",
                    include_bytes!("../../window.js"),
                ),
                "/ZCode/packages/desktop/one-c/web/brand/better-tools.svg" => (
                    "image/svg+xml",
                    include_bytes!(
                        "../../../ZCode/packages/desktop/one-c/web/brand/better-tools.svg"
                    ),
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
                .body(content.into())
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
        .context("Проверьте установку системного WebView")?;
    let proxy = events.create_proxy();
    let (send, recv) = mpsc::channel::<Value>();
    thread::spawn(move || {
        let _lock = lock;
        loop {
            let (id, result) = match recv.recv_timeout(Duration::from_millis(500)) {
                Ok(request) => {
                    let action = request["action"].as_str().unwrap_or("");
                    (
                        request["id"].as_u64().unwrap_or(0),
                        app.run(action, &request["data"], &|progress| {
                            let _ = proxy.send_event(Ui::Reply(0, progress));
                        }),
                    )
                }
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    if !inbox.is_file() {
                        continue;
                    }
                    let Ok(bytes) = fs::read(&inbox) else {
                        continue;
                    };
                    if fs::remove_file(&inbox).is_err() {
                        continue;
                    }
                    let _ = proxy.send_event(Ui::Focus);
                    let Ok(path) = serde_json::from_slice::<PathBuf>(&bytes) else {
                        continue;
                    };
                    (0, app.launch(&path))
                }
            };
            if app.exit {
                let _ = proxy.send_event(Ui::Exit);
                break;
            }
            let reply = result.unwrap_or_else(|e| json!({"error":format!("{e:#}")}));
            if proxy.send_event(Ui::Reply(id, reply)).is_err() {
                break;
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
            } if !busy => *flow = ControlFlow::Exit,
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
            Event::UserEvent(Ui::Request(mut req)) => {
                let title = match req["action"].as_str().unwrap_or("") {
                    "choose" => Some("Где создать рабочую область?"),
                    "add" => Some("Добавить рабочую область"),
                    "directory" => Some("Куда устанавливать новые версии IDE?"),
                    "local" => Some("Папка с пакетами и контрольными суммами"),
                    _ => None,
                };
                if let Some(title) = title {
                    let Some(folder) = rfd::FileDialog::new()
                        .set_parent(&win)
                        .set_title(title)
                        .pick_folder()
                    else {
                        let id = req["id"].as_u64().unwrap_or(0);
                        let _ = web.evaluate_script(&format!("window.starter.receive({id},{{}})"));
                        return;
                    };
                    req["data"]["picked"] = json!(folder);
                }
                busy = send.send(req).is_ok();
            }
            _ => (),
        }
    })
}
