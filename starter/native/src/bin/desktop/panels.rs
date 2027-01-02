//! Native windows of the detached panels.
//!
//! The page opens a panel with `window.open("about:blank#bt-panel=<id>&width=<w>&height=<h>")`.
//! The features of `window.open` do not reach WebKitGTK, so the page repeats the window id and size
//! in the fragment of the address. WebKit asks the shell about the new window before the child
//! document exists: the WebView is created right here, the native window in the next turn of the
//! event loop, which is the only owner of windows. Electron and WebView2 make the window
//! themselves and get a plain `about:blank`.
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

/// A panel window that is really on screen, as the smoke test sees it.
pub struct Shown {
    pub title: String,
    pub width: f64,
    pub height: f64,
}

#[cfg(windows)]
#[derive(Clone, Copy)]
pub struct Panels;

#[cfg(windows)]
impl Panels {
    pub fn new(_proxy: EventLoopProxy<Ui>, _smoke: bool) -> Self {
        Panels
    }

    /// WebView2 opens the window of `window.open` and closes it on `window.close()` itself.
    pub fn request(&self, uri: &str, _features: NewWindowFeatures) -> NewWindowResponse {
        if uri == "about:blank" {
            NewWindowResponse::Allow
        } else {
            NewWindowResponse::Deny
        }
    }

    pub fn finish(&self, _target: &EventLoopWindowTarget<Ui>, _id: &str) {}

    pub fn title(&self, _id: &str, _title: &str) {}

    pub fn close(&self, _id: &str) {}

    pub fn close_requested(&self, _window: WindowId) -> Option<String> {
        None
    }

    pub fn close_all(&self) {}

    /// Panel windows that are really on screen.
    pub fn shown(&self) -> Vec<Shown> {
        Vec::new()
    }

    /// Panel windows that are really on screen.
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

/// A script may open a window without a click only in the smoke test: there is no user there.
/// WebKitGTK and WebKit refuse such a window by default, so both are asked for it explicitly.
#[cfg(target_os = "linux")]
pub fn allow_script_windows(web: &wry::WebView) {
    use webkit2gtk::{SettingsExt, WebViewExt};
    use wry::WebViewExtUnix;
    if let Some(settings) = WebViewExt::settings(&web.webview()) {
        settings.set_javascript_can_open_windows_automatically(true);
    }
}

#[cfg(target_os = "macos")]
pub fn allow_script_windows(web: &wry::WebView) {
    use wry::WebViewExtMacOS;
    // SAFETY: the web view and its preferences are used on the main thread that owns them.
    unsafe { web.webview().configuration().preferences().setJavaScriptCanOpenWindowsAutomatically(true) };
}

#[cfg(any(target_os = "macos", target_os = "linux"))]
mod native {
    use super::*;
    use std::{cell::RefCell, collections::VecDeque, rc::Rc, time::{Duration, Instant}};
    use tao::{
        dpi::LogicalSize,
        window::{Window, WindowBuilder},
    };

    const DEFAULT_WIDTH: f64 = 800.0;
    const DEFAULT_HEIGHT: f64 = 600.0;
    const MIN_WIDTH: f64 = 320.0;
    const MIN_HEIGHT: f64 = 200.0;
    const MAX_SIZE: f64 = 4000.0;
    /// A repeated close request within this time waits for the page's answer to the first one.
    const ASK_INTERVAL: Duration = Duration::from_secs(5);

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
        smoke: bool,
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
        /// When the page was asked to return this panel, if it was.
        asked: Option<Instant>,
    }

    // WebKit may queue another detach before the event loop handles the first PanelOpen.
    // An event for a cancelled request must leave the next one in the queue.
    fn take_request<P>(pending: &mut VecDeque<P>, matches: impl Fn(&P) -> bool) -> Option<P> {
        let index = pending.iter().position(matches)?;
        pending.remove(index)
    }

    // A return can reach the shell before the native window exists.
    fn take_returned<W, P>(
        open: &mut Vec<W>, pending: &mut VecDeque<P>,
        matches_window: impl Fn(&W) -> bool, matches_request: impl Fn(&P) -> bool,
    ) -> Option<W> {
        if let Some(index) = open.iter().position(matches_window) {
            return Some(open.remove(index));
        }
        take_request(pending, matches_request);
        None
    }

    #[test]
    fn panel_open_leaves_later_requests_queued() {
        // WebKit has already called request twice. The first title and probe precede
        // the second PanelOpen, even when both requests are for the navigator.
        for next in ["inspector", "navigator"] {
            let mut pending = VecDeque::from([("navigator", 1), (next, 2)]);
            let mut open = Vec::new();
            let first = |item: &(&str, u32)| item.1 == 1;
            let second = |item: &(&str, u32)| item.1 == 2;
            open.extend(take_request(&mut pending, first));
            assert_eq!(open, [("navigator", 1)]);
            assert_eq!(pending, [(next, 2)]);

            // Even if creation failed, a late return and a stale open are harmless.
            open.clear();
            assert_eq!(take_returned(&mut open, &mut pending, first, first), None);
            open.extend(take_request(&mut pending, first));
            assert!(open.is_empty());
            open.extend(take_request(&mut pending, second));
            assert_eq!(open, [(next, 2)]);
        }
    }

    #[test]
    fn returning_a_panel_keeps_its_next_detach() {
        let mut open = vec![("inspector", 1), ("navigator", 2)];
        let mut pending = VecDeque::from([("navigator", 3), ("inspector", 4), ("navigator", 5)]);
        let navigator = |item: &(&str, u32)| item.0 == "navigator";
        assert_eq!(take_returned(&mut open, &mut pending, navigator, navigator), Some(("navigator", 2)));
        assert_eq!(open, [("inspector", 1)]);
        assert_eq!(pending, [("navigator", 3), ("inspector", 4), ("navigator", 5)]);

        // A return before the window was created cancels just that request.
        assert_eq!(take_returned(&mut open, &mut pending, navigator, navigator), None);
        assert_eq!(pending, [("inspector", 4), ("navigator", 5)]);
    }

    impl Panels {
        pub fn new(proxy: EventLoopProxy<Ui>, smoke: bool) -> Self {
            Panels(Rc::new(RefCell::new(State {
                proxy,
                smoke,
                pending: VecDeque::new(),
                open: Vec::new(),
                opened: 0,
            })))
        }

        /// Answers `window.open` before the child document exists. Only panels of this shell open.
        pub fn request(&self, uri: &str, features: NewWindowFeatures) -> NewWindowResponse {
            let Some((id, size)) = parse(uri, &features) else {
                self.refuse(uri, "адрес или размер не подходят для панели");
                return NewWindowResponse::Deny;
            };
            let Some(view) = create(&features, size) else {
                self.refuse(uri, "не удалось создать WebView панели");
                return NewWindowResponse::Deny;
            };
            {
                let mut state = self.0.borrow_mut();
                state.pending.push_back(Pending {
                    id: id.clone(),
                    title: "Better Tools".to_string(),
                    size,
                    view: view.clone(),
                });
                if state.proxy.send_event(Ui::PanelOpen(id)).is_ok() {
                    return NewWindowResponse::Create { webview: view };
                }
                state.pending.pop_back();
            }
            self.refuse(uri, "цикл событий окна недоступен");
            NewWindowResponse::Deny
        }

        /// The smoke test has no user, so it must see why a window was refused.
        fn refuse(&self, uri: &str, reason: &str) {
            if self.0.borrow().smoke {
                eprintln!("Better Tools IDE: окно панели отклонено: {reason}: {uri}");
            }
        }

        /// Create just this window. Release the state borrow before calling the window system.
        pub fn finish(&self, target: &EventLoopWindowTarget<Ui>, id: &str) {
            let pending = take_request(&mut self.0.borrow_mut().pending, |item| item.id == id);
            if let Some(item) = pending {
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
                        // The page already moved the panel into the child document: it must
                        // bring the panel back, or the panel stays in a window that is not there.
                        let _ = self.0.borrow().proxy.send_event(Ui::PanelReturn(item.id.clone()));
                        return;
                    }
                };
                attach(&window, &item.view);
                window.set_visible(true);
                focus(&window, &item.view);
                let mut state = self.0.borrow_mut();
                state.opened += 1;
                state.open.push(Panel { id: item.id, window, _view: item.view, asked: None });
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
                let State { open, pending, .. } = &mut *state;
                take_returned(open, pending, |panel| panel.id == id, |item| item.id == id)
            };
            let Some(panel) = panel else { return };
            panel.window.set_visible(false);
            // Dropping the window closes it on both platforms.
            drop(panel);
        }

        /// The window of a panel asks to be closed. The page is asked to return the panel, so the
        /// panel keeps its nodes while the window is still on screen. A repeated request within
        /// five seconds is ignored: the answer to the first one is still on its way. A later one
        /// asks the page again. The shell never destroys the window on its own here.
        pub fn close_requested(&self, window: WindowId) -> Option<String> {
            let mut state = self.0.borrow_mut();
            let panel = state.open.iter_mut().find(|panel| panel.window.id() == window)?;
            let now = Instant::now();
            if panel.asked.is_some_and(|asked| now < asked + ASK_INTERVAL) { return None; }
            panel.asked = Some(now);
            Some(panel.id.clone())
        }

        pub fn close_all(&self) {
            let open: Vec<Panel> = self.0.borrow_mut().open.drain(..).collect();
            let pending: Vec<Pending> = self.0.borrow_mut().pending.drain(..).collect();
            for panel in &open { panel.window.set_visible(false); }
            drop(open);
            drop(pending);
        }

        /// Panel windows that are really on screen, not just the entries of the list.
        pub fn shown(&self) -> Vec<Shown> {
            let state = self.0.borrow();
            let mut shown = Vec::new();
            #[cfg(target_os = "macos")]
            let native = objc2::MainThreadMarker::new().map(|mtm| {
                let mut visible = Vec::new();
                for window in objc2_app_kit::NSApplication::sharedApplication(mtm).windows() {
                    if window.isVisible() { visible.push(&*window as *const objc2_app_kit::NSWindow as usize); }
                }
                visible
            });
            for panel in &state.open {
                #[cfg(target_os = "macos")]
                {
                    use tao::platform::macos::WindowExtMacOS;
                    let window = panel.window.ns_window() as usize;
                    if !native.as_ref().is_some_and(|visible| visible.contains(&window)) { continue; }
                }
                #[cfg(target_os = "linux")]
                {
                    use gtk::prelude::*;
                    use tao::platform::unix::WindowExtUnix;
                    // The window of a panel is a toplevel of its own: mapped means it is on screen.
                    let window = panel.window.gtk_window();
                    if !window.is_visible() || !window.is_mapped() { continue; }
                }
                let scale = panel.window.scale_factor();
                let size = panel.window.inner_size();
                shown.push(Shown {
                    title: panel.window.title(),
                    width: f64::from(size.width) / scale,
                    height: f64::from(size.height) / scale,
                });
            }
            shown
        }

        /// Panel windows that are really on screen.
        pub fn windows(&self) -> usize {
            self.shown().len()
        }

        /// Panel windows ever created by the shell.
        pub fn opened(&self) -> u32 {
            self.0.borrow().opened
        }

        /// Whether the window of this panel has the keyboard. The page hands a key of the menu to
        /// the shell after the key itself, so by then the user may have gone to another window.
        #[cfg(target_os = "macos")]
        pub fn is_key(&self, id: &str) -> bool {
            use objc2_app_kit::NSWindow;
            use tao::platform::macos::WindowExtMacOS;
            let state = self.0.borrow();
            let Some(panel) = state.open.iter().find(|panel| panel.id == id) else { return false };
            // SAFETY: tao owns the window, and the panel keeps it alive during this call.
            let window = unsafe { &*(panel.window.ns_window() as *const NSWindow) };
            window.isKeyWindow()
        }
    }

    /// Reads the window id and size that the page put into the fragment of the address.
    fn parse(uri: &str, features: &NewWindowFeatures) -> Option<(String, (f64, f64))> {
        let mut id = None;
        let mut width = None;
        let mut height = None;
        // macOS gives the address of an about page with the fragment sign encoded.
        let options = uri.strip_prefix("about:blank")?;
        let options = options.strip_prefix('#').or_else(|| options.strip_prefix("%23"))?;
        for pair in options.split('&') {
            let Some((name, value)) = pair.split_once('=') else { continue };
            match name {
                "bt-panel" => id = Some(value.to_string()),
                "width" | "height" => {
                    let Ok(number) = value.parse::<f64>() else { continue };
                    // AppKit and tao must not receive a size that is not a number.
                    if !number.is_finite() { return None; }
                    if name == "width" { width = Some(number); } else { height = Some(number); }
                }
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
        if !size.0.is_finite() || !size.1.is_finite() { return None; }
        let size = (size.0.clamp(MIN_WIDTH, MAX_SIZE), size.1.clamp(MIN_HEIGHT, MAX_SIZE));
        Some((id, size))
    }

    /// WebKit hands the configuration of the opener to the new window: only with it does the child
    /// share the web process, and only then can the page move its nodes into the child document.
    /// The configuration also carries the scripts of the opener and its IPC handler, so the child
    /// gets an empty user content controller of its own: neither the bridge script nor the message
    /// handler is there, and a navigation to the address of the IDE cannot install the bridge.
    #[cfg(target_os = "macos")]
    fn create(features: &NewWindowFeatures, size: (f64, f64)) -> Option<View> {
        use objc2::{ClassType, MainThreadMarker};
        use objc2_foundation::{NSPoint, NSRect, NSSize};
        use objc2_web_kit::{WKUserContentController, WKWebView};
        let mtm = MainThreadMarker::new()?;
        let controller: objc2::rc::Retained<WKUserContentController> =
            unsafe { objc2::msg_send![WKUserContentController::class(), new] };
        // SAFETY: WebKit passes this configuration for the new view only, on the main thread.
        unsafe { features.opener.target_configuration.setUserContentController(&controller) };
        let frame = NSRect::new(NSPoint::new(0.0, 0.0), NSSize::new(size.0, size.1));
        Some(unsafe {
            WKWebView::initWithFrame_configuration(
                mtm.alloc::<WKWebView>(),
                frame,
                &features.opener.target_configuration,
            )
        })
    }

    /// A related view shares the web process of the opener. WebKitGTK may still give the child
    /// the scripts of the opener: the bridge refuses any address but the IDE, and the shell
    /// accepts a message only from that address and with the key of the window.
    #[cfg(target_os = "linux")]
    fn create(features: &NewWindowFeatures, _size: (f64, f64)) -> Option<View> {
        let manager = webkit2gtk::UserContentManager::new();
        Some(webkit2gtk::WebView::builder()
            .related_view(&features.opener.webview)
            .user_content_manager(&manager)
            .build())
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
    }

    /// Keyboard events go to the panel, not to the window of the IDE. The view is first responder
    /// only after its window is on screen, so this runs after `set_visible`.
    #[cfg(target_os = "macos")]
    fn focus(window: &Window, view: &View) {
        use objc2_app_kit::NSView;
        use tao::platform::macos::WindowExtMacOS;
        let parent = unsafe { &*(window.ns_view() as *const NSView) };
        if let Some(ns_window) = parent.window() {
            if !ns_window.makeFirstResponder(Some(view)) {
                eprintln!("Better Tools IDE: панель не получила фокус клавиатуры.");
            }
        }
    }

    #[cfg(target_os = "linux")]
    fn attach(window: &Window, view: &View) {
        use gtk::prelude::*;
        use tao::platform::unix::WindowExtUnix;
        let Some(container) = window.default_vbox() else { return };
        container.pack_start(view, true, true, 0);
        // The event loop shows the window with a request of its own: the view can take the focus
        // only when it is on screen.
        view.connect_map(|view| { view.grab_focus(); });
        view.show_all();
    }

    /// The focus is taken by the `map` handler of the view: the window is shown through a request
    /// of the event loop. A `ready-to-show` of a view built for `window.open` may be emitted before
    /// the handler could be connected, so the window is shown right away and about:blank is ready.
    #[cfg(target_os = "linux")]
    fn focus(_window: &Window, _view: &View) {}
}
