//! Native windows of the detached panels.
//!
//! The page opens a panel with `window.open("about:blank#bt-panel=<id>&width=<w>&height=<h>")`.
//! The features of `window.open` do not reach WebKitGTK, so the page repeats the id and the size
//! in the fragment of the address. WebKit asks the shell about the new window before the child
//! document exists: the WebView is created right here, the native window in the next turn of the
//! event loop, which is the only owner of windows.
//!
//! The window belongs to the shell. The page reports the panel back (`panelClosed`) and only
//! then is the window destroyed. The close button of the window asks the page first
//! (`panelWindowClose`), so the panel keeps its nodes while its window is still on screen.
use super::Ui;
use tao::{
    event_loop::{EventLoopProxy, EventLoopWindowTarget},
    window::WindowId,
};
use wry::{NewWindowFeatures, NewWindowResponse};

/// The shell creates and closes the window of a panel itself. WebView2 keeps its own window.
pub const NATIVE: bool = cfg!(any(target_os = "macos", target_os = "linux"));

/// Why the window of a panel has to be closed.
pub enum Asked {
    /// The page must return the panel into the IDE: `window.btDesktop.panelWindowClose(id)`.
    Page(String),
    /// The page has not answered the first request: the window is closed without it.
    Now(String),
}

#[cfg(windows)]
#[derive(Clone, Copy)]
pub struct Panels;

#[cfg(windows)]
impl Panels {
    pub fn new(_proxy: EventLoopProxy<Ui>) -> Self {
        Panels
    }

    /// WebView2 opens the window of `window.open` and closes it on `window.close()` itself.
    /// The fragment carries the panel and its size for the shell of macOS and Linux only.
    pub fn request(&self, uri: &str, _features: NewWindowFeatures) -> NewWindowResponse {
        if uri == "about:blank" || uri.starts_with("about:blank#") {
            NewWindowResponse::Allow
        } else {
            NewWindowResponse::Deny
        }
    }

    pub fn finish(&self, _target: &EventLoopWindowTarget<Ui>) {}

    pub fn title(&self, _id: &str, _title: &str) {}

    pub fn close(&self, _id: &str) {}

    pub fn close_requested(&self, _window: WindowId) -> Option<Asked> {
        None
    }

    pub fn close_all(&self) {}

    /// Panel windows that are still on screen.
    pub fn windows(&self) -> usize {
        0
    }

    /// Panel windows ever created by the shell.
    pub fn opened(&self) -> u32 {
        0
    }
}

#[cfg(any(target_os = "macos", target_os = "linux"))]
pub use native::Panels;

/// WebKitGTK refuses a window that a script opens without a click. The smoke test has no user.
#[cfg(target_os = "linux")]
pub fn allow_script_windows(web: &wry::WebView) {
    use webkit2gtk::{SettingsExt, WebViewExt};
    use wry::WebViewExtUnix;
    if let Some(settings) = WebViewExt::settings(&web.webview()) {
        settings.set_javascript_can_open_windows_automatically(true);
    }
}

#[cfg(any(target_os = "macos", target_os = "linux"))]
mod native {
    use super::*;
    use std::{cell::RefCell, collections::VecDeque, rc::Rc};
    use tao::{
        dpi::LogicalSize,
        window::{Window, WindowBuilder},
    };

    const DEFAULT_WIDTH: f64 = 800.0;
    const DEFAULT_HEIGHT: f64 = 600.0;
    const MIN_WIDTH: f64 = 320.0;
    const MIN_HEIGHT: f64 = 200.0;
    const MAX_SIZE: f64 = 4000.0;

    /// The WebView of the child document. It must live in the process of the opener, or the page
    /// cannot move its nodes into it.
    #[cfg(target_os = "macos")]
    type View = objc2::rc::Retained<objc2_web_kit::WKWebView>;
    #[cfg(target_os = "linux")]
    type View = webkit2gtk::WebView;

    #[derive(Clone)]
    pub struct Panels(Rc<RefCell<State>>);

    struct State {
        proxy: EventLoopProxy<Ui>,
        pending: VecDeque<Pending>,
        open: Vec<Panel>,
        opened: u32,
    }

    /// A window asked for by WebKit and not created yet.
    struct Pending {
        id: String,
        title: String,
        size: (f64, f64),
        view: View,
    }

    struct Panel {
        id: String,
        window: Window,
        /// Keeps the WebView alive while the window is on screen.
        _view: View,
        /// The page was already asked to return this panel.
        asked: bool,
    }

    impl Panels {
        pub fn new(proxy: EventLoopProxy<Ui>) -> Self {
            Panels(Rc::new(RefCell::new(State {
                proxy,
                pending: VecDeque::new(),
                open: Vec::new(),
                opened: 0,
            })))
        }

        /// Answers `window.open` before the child document exists. Only panels of this shell open.
        pub fn request(&self, uri: &str, features: NewWindowFeatures) -> NewWindowResponse {
            let Some((id, size)) = parse(uri, &features) else { return NewWindowResponse::Deny };
            let Some(view) = create(&features, size) else { return NewWindowResponse::Deny };
            let mut state = self.0.borrow_mut();
            state.pending.push_back(Pending {
                id,
                title: "Better Tools".to_string(),
                size,
                view: view.clone(),
            });
            if state.proxy.send_event(Ui::PanelOpen).is_err() {
                state.pending.pop_back();
                return NewWindowResponse::Deny;
            }
            NewWindowResponse::Create { webview: view }
        }

        /// Creates the windows of the requests received since the last call.
        pub fn finish(&self, target: &EventLoopWindowTarget<Ui>) {
            let pending: Vec<Pending> = self.0.borrow_mut().pending.drain(..).collect();
            for item in pending {
                let window = WindowBuilder::new()
                    .with_title(item.title.as_str())
                    .with_inner_size(LogicalSize::new(item.size.0, item.size.1))
                    .with_min_inner_size(LogicalSize::new(MIN_WIDTH, MIN_HEIGHT))
                    .with_visible(false)
                    .build(target);
                let window = match window {
                    Ok(window) => window,
                    Err(error) => {
                        eprintln!("Better Tools IDE: окно панели не создано: {error}");
                        continue;
                    }
                };
                attach(&window, &item.view);
                window.set_visible(true);
                let mut state = self.0.borrow_mut();
                state.opened += 1;
                state.open.push(Panel { id: item.id, window, _view: item.view, asked: false });
            }
        }

        /// The title of the child document, as the page sees it.
        pub fn title(&self, id: &str, title: &str) {
            let mut state = self.0.borrow_mut();
            if let Some(panel) = state.open.iter().find(|panel| panel.id == id) {
                panel.window.set_title(title);
            } else if let Some(item) = state.pending.iter_mut().find(|item| item.id == id) {
                item.title = title.to_string();
            }
        }

        /// Destroys the window of a panel that the page returned into the IDE.
        pub fn close(&self, id: &str) {
            let panel = {
                let mut state = self.0.borrow_mut();
                let Some(index) = state.open.iter().position(|panel| panel.id == id) else { return };
                state.open.remove(index)
            };
            panel.window.set_visible(false);
            // Dropping the window closes it on both platforms.
            drop(panel);
        }

        /// The window of a panel asks to be closed: the first request asks the page, a repeated
        /// one closes the window without it.
        pub fn close_requested(&self, window: WindowId) -> Option<Asked> {
            let mut state = self.0.borrow_mut();
            let panel = state.open.iter_mut().find(|panel| panel.window.id() == window)?;
            let asked = std::mem::replace(&mut panel.asked, true);
            Some(if asked { Asked::Now(panel.id.clone()) } else { Asked::Page(panel.id.clone()) })
        }

        pub fn close_all(&self) {
            let open: Vec<Panel> = self.0.borrow_mut().open.drain(..).collect();
            let pending: Vec<Pending> = self.0.borrow_mut().pending.drain(..).collect();
            for panel in &open { panel.window.set_visible(false); }
            drop(open);
            drop(pending);
        }

        /// Panel windows that are still on screen.
        pub fn windows(&self) -> usize {
            self.0.borrow().open.len()
        }

        /// Panel windows ever created by the shell.
        pub fn opened(&self) -> u32 {
            self.0.borrow().opened
        }
    }

    /// Reads the panel id and size that the page put into the fragment of the address.
    fn parse(uri: &str, features: &NewWindowFeatures) -> Option<(String, (f64, f64))> {
        let mut id = None;
        let mut width = None;
        let mut height = None;
        for pair in uri.strip_prefix("about:blank#")?.split('&') {
            let Some((name, value)) = pair.split_once('=') else { continue };
            match name {
                "bt-panel" => id = Some(value.to_string()),
                "width" => width = value.parse::<f64>().ok(),
                "height" => height = value.parse::<f64>().ok(),
                _ => {}
            }
        }
        let id = id?;
        if id.len() > 48 || !id.starts_with(|c: char| c.is_ascii_alphabetic())
            || !id.chars().all(|c| c.is_ascii_alphanumeric())
        {
            return None;
        }
        let size = match (width, height) {
            (Some(width), Some(height)) => (width, height),
            _ => features.size.map_or((DEFAULT_WIDTH, DEFAULT_HEIGHT), |size| (size.width, size.height)),
        };
        let size = (size.0.clamp(MIN_WIDTH, MAX_SIZE), size.1.clamp(MIN_HEIGHT, MAX_SIZE));
        Some((id, size))
    }

    /// WebKit hands the configuration of the opener to the new window: only with it does the child
    /// share the web process, and only then can the page move its nodes into the child document.
    /// The scripts of the opener come with the configuration; they leave the child document alone,
    /// because it is neither the top of the IDE nor its origin.
    #[cfg(target_os = "macos")]
    fn create(features: &NewWindowFeatures, size: (f64, f64)) -> Option<View> {
        use objc2::MainThreadMarker;
        use objc2_foundation::{NSPoint, NSRect, NSSize};
        let mtm = MainThreadMarker::new()?;
        let frame = NSRect::new(NSPoint::new(0.0, 0.0), NSSize::new(size.0, size.1));
        Some(unsafe {
            objc2_web_kit::WKWebView::initWithFrame_configuration(
                mtm.alloc::<objc2_web_kit::WKWebView>(),
                frame,
                &features.opener.target_configuration,
            )
        })
    }

    /// A related view shares the web process of the opener.
    #[cfg(target_os = "linux")]
    fn create(features: &NewWindowFeatures, _size: (f64, f64)) -> Option<View> {
        Some(webkit2gtk::WebView::builder().related_view(&features.opener.webview).build())
    }

    #[cfg(target_os = "macos")]
    fn attach(window: &Window, view: &View) {
        use objc2_app_kit::{NSAutoresizingMaskOptions, NSView};
        use tao::platform::macos::WindowExtMacOS;
        let parent = unsafe { &*(window.ns_view() as *const NSView) };
        view.setFrame(parent.bounds());
        view.setAutoresizingMask(
            NSAutoresizingMaskOptions::ViewWidthSizable | NSAutoresizingMaskOptions::ViewHeightSizable,
        );
        parent.addSubview(view);
        // Keyboard events go to the panel, not to the window of the IDE.
        if let Some(ns_window) = parent.window() {
            ns_window.makeFirstResponder(Some(view));
        }
    }

    #[cfg(target_os = "linux")]
    fn attach(window: &Window, view: &View) {
        use gtk::prelude::*;
        use tao::platform::unix::WindowExtUnix;
        let Some(container) = window.default_vbox() else { return };
        container.pack_start(view, true, true, 0);
        view.show_all();
    }
}
