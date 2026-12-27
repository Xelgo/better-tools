//! Events delivered to the starter window on the main thread.
use serde_json::Value;
use tao::{event_loop::ControlFlow, window::Window};

pub enum Ui {
    Request(Value),
    Reply(u64, Value),
    Focus,
    #[cfg(target_os = "macos")]
    Quit,
    // The worker has finished launching the IDE and can exit even if still marked busy.
    Exit,
}

/// Both the window button and the application menu must leave a running command alone.
pub fn request_close(window: &Window, busy: bool) -> ControlFlow {
    if !busy {
        return ControlFlow::Exit;
    }
    #[cfg(target_os = "macos")]
    {
        window.set_minimized(false);
        window.set_focus();
    }
    #[cfg(not(target_os = "macos"))]
    let _ = window;
    ControlFlow::Wait
}
